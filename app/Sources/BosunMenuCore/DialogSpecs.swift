import Foundation

// The dialogs as values: their texts, buttons and checkboxes, and what each answer means to a flow. The
// AppKit shell turns a `DialogSpec` into an `NSAlert` and an answer back into a `DialogAnswer`; nothing
// here knows AppKit, so every word is tested. A spec says which button, if any, is the default (the one
// Return presses) and which is the one Escape presses: the shell sets each button's key explicitly and leaves
// the rest to nothing, so no title's heuristic decides it.

public struct DialogBox: Equatable, Sendable {
  public let id: String
  public let title: String
  public let on: Bool

  public init(id: String, title: String, on: Bool) {
    self.id = id
    self.title = title
    self.on = on
  }
}

public enum DialogStyle: Equatable, Sendable {
  case informational, warning
}

public struct DialogSpec: Equatable, Sendable {
  public let title: String
  public let message: String
  /// Text in a scrolling, read-only text view (update notes, the commits, the problems).
  public let scroll: String?
  public let boxes: [DialogBox]
  public let buttons: [String]
  /// The index of the button Escape presses.
  public let cancel: Int?
  /// The index of the button Return presses; nil for none (a destructive action has no default button).
  public let defaultButton: Int?
  public let style: DialogStyle

  public init(
    title: String, message: String, scroll: String?, boxes: [DialogBox], buttons: [String], cancel: Int?,
    defaultButton: Int? = 0, style: DialogStyle = .informational
  ) {
    self.title = title
    self.message = message
    self.scroll = scroll
    self.boxes = boxes
    self.buttons = buttons
    self.cancel = cancel
    self.defaultButton = defaultButton
    self.style = style
  }

  /// What closing the dialog without a choice answers: its cancel button, else its last, and its boxes as
  /// they were.
  public var defaultAnswer: DialogAnswer {
    DialogAnswer(
      button: cancel ?? max(buttons.count - 1, 0),
      boxes: Dictionary(uniqueKeysWithValues: boxes.map { ($0.id, $0.on) }))
  }
}

/// A button (by its index in the spec) and the state of each box (by its id).
public struct DialogAnswer: Equatable, Sendable {
  public let button: Int
  public let boxes: [String: Bool]

  public init(button: Int, boxes: [String: Bool]) {
    self.button = button
    self.boxes = boxes
  }
}

// MARK: Quit

private enum QuitBox {
  static let pause = "pauseMorning"
  static let sleep = "sleep"
}

private func quitBoxes(sleep: Bool) -> [DialogBox] {
  let defaults = QuitChoices()
  var boxes = [
    DialogBox(
      id: QuitBox.pause, title: "Pause the morning start until I open bosun again", on: defaults.pauseMorning)
  ]
  if sleep {
    boxes.append(DialogBox(id: QuitBox.sleep, title: "Let this Mac sleep now", on: defaults.sleep))
  }
  return boxes
}

/// The first dialog of Stop: what stopping would meet, and the person's choices. The sleep box is only there
/// while the Mac is being kept awake: with no keep-awake there is nothing for it to end.
public func quitFirstSpec(_ plan: QuitPlan) -> DialogSpec {
  DialogSpec(
    title: "Stop bosun?", message: (plan.lines + [plan.note].compactMap { $0 }).joined(separator: "\n"),
    scroll: nil, boxes: quitBoxes(sleep: plan.keepAwakeUntil != nil), buttons: ["Stop bosun", "Cancel"],
    cancel: 1)
}

/// Shown when `quit --plan` could not look (or did not answer): the reason, a Stop Now, which needs no look,
/// and, when the app is quitting anyway (`quitsApp`), Quit bosun.app, which leaves bosun as it is. Stop Now
/// ends every window, and bosun cannot tell whether agents are busy: so no button is the default (Return does
/// nothing), and Escape cancels, as Apple's guidelines allow for a destructive action. It speaks of quitting
/// only when the app quits too.
public func quitUnavailableSpec(_ why: String, quitsApp: Bool) -> DialogSpec {
  let stopNow = "\n\nStop Now ends every window without waiting for any agent."
  return DialogSpec(
    title: quitsApp
      ? "bosun cannot say what quitting would stop" : "bosun cannot say what stopping would end",
    message: why + stopNow + (quitsApp ? " Quit bosun.app leaves bosun as it is." : ""),
    scroll: nil, boxes: quitBoxes(sleep: true),
    buttons: ["Cancel", "Stop Now"] + (quitsApp ? ["Quit bosun.app"] : []), cancel: 0,
    defaultButton: nil, style: .warning)
}

/// Quit bosun.app while the session runs: leaving it running is the default (Return), stopping it first is the
/// Stop flow, and Escape cancels.
public func quitAppSpec() -> DialogSpec {
  DialogSpec(
    title: "Quit bosun.app?",
    message: "bosun keeps running without its menu bar icon. Open bosun.app to see it again.",
    scroll: nil, boxes: [], buttons: ["Leave bosun Running", "Stop bosun and Quit…", "Cancel"], cancel: 2,
    defaultButton: 0)
}

public enum QuitAppChoice: Equatable, Sendable {
  case leaveRunning, stopAndQuit, cancel
}

/// The answer to `quitAppSpec`.
public func quitAppChoice(_ answer: DialogAnswer) -> QuitAppChoice {
  switch answer.button {
  case 0: return .leaveRunning
  case 1: return .stopAndQuit
  default: return .cancel
  }
}

public func quitBusySpec(_ names: [String]) -> DialogSpec {
  DialogSpec(
    title: "Some agents are in the middle of a task",
    message: "These are busy: \(names.joined(separator: ", ")).\n\n"
      + "bosun can wait for them to finish, and ask again if they take long, or stop them now.",
    scroll: nil, boxes: [], buttons: ["Let Them Finish", "Stop Them Now", "Cancel"], cancel: 2)
}

/// The wait ran out with agents still busy. Its cancel names the quit only when the app quits too.
public func quitStillBusySpec(_ names: [String], quitsApp: Bool) -> DialogSpec {
  DialogSpec(
    title: "Still busy",
    message: "These are still working after the wait: \(names.joined(separator: ", ")).",
    scroll: nil, boxes: [], buttons: ["Keep Waiting", "Stop It Now", quitsApp ? "Cancel Quit" : "Cancel"],
    cancel: 2)
}

/// The failure of the quit flow (refused, or cut short), with bosun's reason: it speaks of quitting only when the
/// app quits too, as the flow's other words do.
public func quitFailedSpec(_ why: String, quitsApp: Bool) -> DialogSpec {
  failureSpec(quitsApp ? "Quit did not finish" : "Stopping bosun did not finish", why)
}

public func quitNoteSpec(_ note: String) -> DialogSpec {
  DialogSpec(
    title: "bosun is stopped", message: note, scroll: nil, boxes: [], buttons: ["OK"], cancel: nil)
}

extension QuitChoices {
  /// The choices the boxes were answered with; a box the dialog did not have keeps its default. `quitsApp` is
  /// the entry point's, never a box's.
  public init(answer: DialogAnswer, quitsApp: Bool = false) {
    let defaults = QuitChoices()
    self.init(
      pauseMorning: answer.boxes[QuitBox.pause] ?? defaults.pauseMorning,
      sleep: answer.boxes[QuitBox.sleep] ?? defaults.sleep,
      quitsApp: quitsApp)
  }
}

/// An answer to the dialog of a quit step, as the event of the flow; `quitsApp` is whether the flow was started
/// to quit the app too.
public func quitEvent(for step: QuitStep, answer: DialogAnswer, quitsApp: Bool = false) -> QuitEvent {
  switch step {
  case .first:
    return answer.button == 0 ? .confirmed(QuitChoices(answer: answer, quitsApp: quitsApp)) : .cancelled
  case .unavailable:
    switch answer.button {
    case 1: return .confirmed(QuitChoices(answer: answer, quitsApp: quitsApp))
    case 2: return .leaveApp
    default: return .cancelled
    }
  case .busy, .stillBusy:
    switch answer.button {
    case 0: return .busyChosen(.letFinish)
    case 1: return .busyChosen(.stopNow)
    default: return .cancelled
    }
  default:
    return .cancelled
  }
}

// MARK: Update

private func versionLabel(_ installed: InstalledVersion) -> String {
  installed.version ?? installed.commit.map { String($0.prefix(7)) } ?? "a version bosun could not read"
}

public func updateOfferSpec(_ check: UpdateCheck) -> DialogSpec {
  let version = check.latest?.version ?? "a new version"
  let notes = (check.latest?.notes ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
  return DialogSpec(
    title: "Update Available: \(version)",
    message: "bosun \(version) is available. You have \(versionLabel(check.installed)).",
    scroll: notes.isEmpty ? "No notes came with this release." : notes, boxes: [],
    buttons: ["Update Now", "Remind Me Later", "Skip This Version"], cancel: 1)
}

public func updateOfferEvent(answer: DialogAnswer) -> UpdateEvent {
  switch answer.button {
  case 0: return .updateNowChosen
  case 2: return .skipChosen
  default: return .remindLater
  }
}

private func joined(_ label: String, _ names: [String]) -> String? {
  names.isEmpty ? nil : "\(label): " + names.joined(separator: ", ")
}

/// What the update would do (its rehearsal's plan): which windows restart, which ask first, what is left to
/// the person, and why it cannot run.
public func updatePlanSpec(_ plan: UpdatePlan, check: UpdateCheck) -> DialogSpec {
  let version = check.latest?.version ?? "the new version"
  let lines = [
    joined("These windows restart", plan.restarting) ?? "No window restarts.",
    joined("These ask you first", plan.windowsNeedingYou),
    joined("Handed tasks keep their old text", plan.handed),
    joined("Change these of your own files yourself", plan.userChanges),
    joined("Blocked", plan.blockers),
  ].compactMap { $0 }
  return DialogSpec(
    title: plan.isBlocked ? "bosun cannot update now" : "Update bosun to \(version)?",
    message: lines.joined(separator: "\n"),
    scroll: plan.commits.isEmpty
      ? nil : "What changes:\n" + plan.commits.map { "• " + $0 }.joined(separator: "\n"),
    boxes: [], buttons: plan.isBlocked ? ["OK"] : ["Update", "Cancel"], cancel: plan.isBlocked ? nil : 1,
    style: plan.isBlocked ? .warning : .informational)
}

/// Yes or no to the plan. OK on a blocked plan is only a way to close it.
public func updatePlanEvent(plan: UpdatePlan, answer: DialogAnswer) -> UpdateEvent {
  !plan.isBlocked && answer.button == 0 ? .confirmed : .cancelled
}

public func upToDateSpec(_ check: UpdateCheck) -> DialogSpec {
  DialogSpec(
    title: "bosun is up to date", message: "You have \(versionLabel(check.installed)).", scroll: nil,
    boxes: [], buttons: ["OK"], cancel: nil)
}

// MARK: plain ones

public func failureSpec(_ title: String, _ why: String) -> DialogSpec {
  DialogSpec(
    title: title, message: why, scroll: nil, boxes: [], buttons: ["OK"], cancel: nil, style: .warning)
}

/// What's Wrong: the problems, and, when the status names windows that need you, an offer to open the first in
/// Terminal (its second button; OK stays the first, so Return and Escape only close it, and opening is a choice).
/// The others are named, with the command that opens each. A window's own line (one waiting at a prompt, which
/// is no problem of any level) is listed after the problems. Each problem starts with whether it is still going on
/// or over (bosun's own words). With <clearable> problems among them (the warnings, and the errors that are over), a
/// last button clears them (`bosun status --clear`), saying what that does.
public func problemsSpec(
  _ problems: [String], attention: [WindowAttention] = [], clearable: Int = 0
) -> DialogSpec {
  let windows = windowNames(attention)
  let lines = problems + attention.map(\.problem).filter { !problems.contains($0) }
  let clear = clearable > 0 ? [ProblemsButton.clear] : []
  let note = clearable > 0 ? "\n\n" + clearText(clearable) : ""
  guard let first = windows.first else {
    return DialogSpec(
      title: "What's Wrong",
      message: (lines.isEmpty ? "bosun reports nothing wrong right now." : "bosun reports:") + note,
      scroll: lines.isEmpty ? nil : lines.joined(separator: "\n"), boxes: [], buttons: ["OK"] + clear,
      cancel: clear.isEmpty ? nil : 0)
  }
  return DialogSpec(
    title: "What's Wrong", message: needsYouText(first: first, others: Array(windows.dropFirst())) + note,
    scroll: lines.joined(separator: "\n"), boxes: [], buttons: ["OK", "Open \(first)"] + clear, cancel: 0)
}

private enum ProblemsButton {
  static let clear = "Clear"
}

private func clearText(_ count: Int) -> String {
  let these = count == 1 ? "1 problem" : "\(count) problems"
  return "Clear hides \(these) (the warnings, and the errors that are over) until it happens again; an error "
    + "still going on stays until it is fixed."
}

/// Whether the What's Wrong dialog's answer was Clear: its last button, there only with problems to clear.
public func problemsClears(_ spec: DialogSpec, answer: DialogAnswer) -> Bool {
  spec.buttons.last == ProblemsButton.clear && answer.button == spec.buttons.count - 1
}

/// The window the What's Wrong dialog's answer opens: the first that needs you, when its second button (Open) was
/// chosen; nil for OK, or when no window needs you.
public func problemsWindow(_ attention: [WindowAttention], answer: DialogAnswer) -> String? {
  answer.button == 1 ? windowNames(attention).first : nil
}

/// Each window once, in bosun's order.
private func windowNames(_ attention: [WindowAttention]) -> [String] {
  attention.map(\.window).reduce(into: []) { names, name in
    if !names.contains(name) { names.append(name) }
  }
}

private func needsYouText(first: String, others: [String]) -> String {
  let closing = "closing Terminal's window leaves it running."
  if others.isEmpty {
    return "The \(first) window needs you. Open \(first) shows it in Terminal, to answer it there; \(closing)"
  }
  return "These windows need you: \(([first] + others).joined(separator: ", ")). Open \(first) shows the "
    + "first in Terminal, and `bosun attach <window>` any other; \(closing)"
}
