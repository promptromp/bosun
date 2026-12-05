import AppKit
import BosunMenuCore

// `DialogSpec`s as `NSAlert`s: the buttons in the spec's order, Return on the one the spec makes the default
// (none for a destructive action), Escape on its cancel button, nothing on the rest, an accessory view with a
// scrolling read-only text view (the notes, the plan, the problems) and a Copy button under it that puts its text
// on the pasteboard and leaves the dialog open (an alert's own buttons close it), and the check boxes.
// `build` makes the alert without showing it, so it is tested as built; `AlertPresenter` shows it, with the app
// briefly a regular app so the alert comes to the front.

/// An alert that is built and not yet shown, with what is needed to read the answer back.
@MainActor
struct BuiltAlert {
  let spec: DialogSpec
  let alert: NSAlert
  let boxes: [(id: String, button: NSButton)]
  let scroll: NSScrollView?
  /// The Copy button under the text, and its target, which the button holds only weakly.
  let copy: (button: NSButton, target: CopyText)?

  var scrollText: NSTextView? { scroll?.documentView as? NSTextView }
}

/// Copy's action: the text, on the pasteboard it was given.
@MainActor
final class CopyText: NSObject {
  let text: String
  let pasteboard: NSPasteboard

  init(_ text: String, pasteboard: NSPasteboard) {
    self.text = text
    self.pasteboard = pasteboard
  }

  @objc func copyText(_ sender: Any?) {
    pasteboard.clearContents()
    pasteboard.setString(text, forType: .string)
  }
}

@MainActor
enum Dialogs {
  private static let accessoryWidth: CGFloat = 440
  private static let scrollHeight: CGFloat = 150

  static func build(_ spec: DialogSpec, pasteboard: NSPasteboard = .general) -> BuiltAlert {
    let alert = NSAlert()
    alert.messageText = spec.title
    alert.informativeText = spec.message
    alert.alertStyle = spec.style == .warning ? .warning : .informational
    for (index, title) in spec.buttons.enumerated() {
      alert.addButton(withTitle: title).keyEquivalent = keyEquivalent(of: index, in: spec)
    }
    let scroll = spec.scroll.map(scrollView(showing:))
    let copy = spec.scroll.map { copyButton($0, pasteboard: pasteboard) }
    let boxes = spec.boxes.map { (id: $0.id, button: checkbox($0)) }
    var views: [NSView] = []
    if let scroll { views.append(scroll) }
    if let copy { views.append(copy.button) }
    views += boxes.map(\.button)
    if !views.isEmpty { alert.accessoryView = stack(views) }
    return BuiltAlert(spec: spec, alert: alert, boxes: boxes, scroll: scroll, copy: copy)
  }

  /// Return for the spec's default button, Escape for its cancel button, nothing for the rest. Set for every
  /// button: NSAlert would make the first one the default, and a button titled "Cancel" Escape's, by itself.
  static func keyEquivalent(of index: Int, in spec: DialogSpec) -> String {
    if index == spec.defaultButton { return "\r" }
    return index == spec.cancel ? "\u{1b}" : ""
  }

  /// The answer to a response of `runModal`: the button's index and each box as it stands. A response that
  /// is no button's (the dialog was closed some other way) is the spec's default answer.
  static func answer(_ built: BuiltAlert, response: NSApplication.ModalResponse) -> DialogAnswer {
    let index = response.rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
    var boxes: [String: Bool] = [:]
    for (id, button) in built.boxes { boxes[id] = button.state == .on }
    let button = built.spec.buttons.indices.contains(index) ? index : built.spec.defaultAnswer.button
    return DialogAnswer(button: button, boxes: boxes)
  }

  /// A test hook's answer given to a dialog: sets the boxes, and returns the response that presses the button
  /// it names. Nil, changing nothing, when the dialog has no such button or box.
  static func apply(_ hook: HookAnswer, to built: BuiltAlert) -> NSApplication.ModalResponse? {
    guard let answer = hook.resolve(for: built.spec) else { return nil }
    for (id, button) in built.boxes { button.state = answer.boxes[id] == true ? .on : .off }
    return NSApplication.ModalResponse(
      rawValue: NSApplication.ModalResponse.alertFirstButtonReturn.rawValue + answer.button)
  }

  /// An event that does nothing, posted so a modal loop that was told to stop takes one and does.
  static func wakeEvent() -> NSEvent? {
    NSEvent.otherEvent(
      with: .applicationDefined, location: .zero, modifierFlags: [], timestamp: 0, windowNumber: 0,
      context: nil, subtype: 0, data1: 0, data2: 0)
  }

  // MARK: views

  private static func copyButton(_ text: String, pasteboard: NSPasteboard) -> (
    button: NSButton, target: CopyText
  ) {
    let target = CopyText(text, pasteboard: pasteboard)
    let button = NSButton(title: "Copy", target: target, action: #selector(CopyText.copyText(_:)))
    button.controlSize = .small
    button.bezelStyle = .push
    button.toolTip = "Copy this text"
    return (button, target)
  }

  private static func checkbox(_ box: DialogBox) -> NSButton {
    let button = NSButton(checkboxWithTitle: box.title, target: nil, action: nil)
    button.state = box.on ? .on : .off
    return button
  }

  private static func scrollView(showing text: String) -> NSScrollView {
    let scroll = NSTextView.scrollableTextView()
    scroll.hasVerticalScroller = true
    scroll.borderType = .bezelBorder
    scroll.translatesAutoresizingMaskIntoConstraints = false
    scroll.widthAnchor.constraint(equalToConstant: accessoryWidth).isActive = true
    scroll.heightAnchor.constraint(equalToConstant: scrollHeight).isActive = true
    if let view = scroll.documentView as? NSTextView {
      view.isEditable = false
      view.isSelectable = true
      view.font = .systemFont(ofSize: NSFont.smallSystemFontSize)
      view.string = text
    }
    return scroll
  }

  private static func stack(_ views: [NSView]) -> NSStackView {
    let stack = NSStackView(views: views)
    stack.orientation = .vertical
    stack.alignment = .leading
    stack.spacing = 8
    stack.frame.size = stack.fittingSize
    return stack
  }
}

/// Shows dialogs one at a time. The app is a regular app (it has a Dock icon) from the first dialog until the
/// last one of a queue is answered, so the alert comes to the front and the icon does not flicker between
/// dialogs; an accessory again after.
@MainActor
final class AlertPresenter {
  private var showing = false
  private var waiting: [CheckedContinuation<Void, Never>] = []
  /// The dialog that is open and has not been answered (a test sets it to stand in for one).
  var current: BuiltAlert?
  private let stopModal: @MainActor (NSApplication.ModalResponse) -> Void

  /// `stopModal` ends the modal loop with a response; it is given so a test need not have a loop to end.
  init(
    stopModal: @escaping @MainActor (NSApplication.ModalResponse) -> Void = AlertPresenter.stopRunningModal
  ) {
    self.stopModal = stopModal
  }

  var hasOpenDialog: Bool { current != nil }

  func present(_ spec: DialogSpec) async -> DialogAnswer {
    // One at a time: a dialog asked for while one is open waits its turn (and is handed the turn)
    if showing {
      await withCheckedContinuation { waiting.append($0) }
    } else {
      showing = true
      NSApp.setActivationPolicy(.regular)
    }
    let built = Dialogs.build(spec)
    current = built
    NSApp.activate()
    let response = built.alert.runModal()
    current = nil
    if waiting.isEmpty {
      showing = false
      NSApp.setActivationPolicy(.accessory)
    } else {
      waiting.removeFirst().resume()
    }
    return Dialogs.answer(built, response: response)
  }

  /// A test hook's answer for the dialog that is open: false when none is, or it cannot take that answer.
  /// `stopModal` called from a timer only ends the modal loop once the next event has been taken (AppKit's
  /// documentation of `abortModal` says so), and a VM that nobody touches has none: an event is posted to be it.
  /// Once answered the dialog is no longer open as far as the hooks are concerned, though the loop may not have
  /// woken yet: a second answer finds none, waits for the next dialog, and cannot overwrite the first's code.
  func answerOpenDialog(_ hook: HookAnswer) -> Bool {
    guard let built = current, let response = Dialogs.apply(hook, to: built) else { return false }
    current = nil
    stopModal(response)
    return true
  }

  static func stopRunningModal(_ response: NSApplication.ModalResponse) {
    NSApp.stopModal(withCode: response)
    if let wake = Dialogs.wakeEvent() { NSApp.postEvent(wake, atStart: true) }
  }
}
