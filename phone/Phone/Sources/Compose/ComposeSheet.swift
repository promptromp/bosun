// The compose sheet (docs/phone-app.md, "Compose"): new work for bosun in your own words. To (the Mac that reported
// last, or one you pick), an optional hint of what it is (bosun decides by default), optional project and window, and
// at the foot the chat composer (docs/design/phone-composer.md): the text, the mic and Send behind Face ID. The sheet
// closes at once; the toast and From you say the rest.
import SwiftUI

struct ComposeSheet: View {
  @EnvironmentObject var model: PhoneModel
  @EnvironmentObject var compose: ComposeModel
  @Environment(\.dismiss) private var dismiss
  @StateObject private var dictation = ComposeDictation()
  let draft: ComposeDraft
  @State private var deployment: String
  @State private var text: String
  @State private var hint: ComposeHint?
  @State private var project: String?
  @State private var window: String?
  @State private var busy = false
  @State private var error: String?
  @StateObject private var photos: ComposerPhotos
  @State private var photoSource: ComposerSource?

  init(draft: ComposeDraft) {
    self.draft = draft
    let jpegs = draft.photos.isEmpty ? ComposerDemo.photos : draft.photos
    _photos = StateObject(wrappedValue: ComposerPhotos(jpegs: jpegs))
    _deployment = State(initialValue: draft.deployment ?? "")
    _text = State(initialValue: draft.args["text"] ?? ComposerDemo.text)
    _hint = State(initialValue: draft.args["hint"].flatMap(ComposeHint.init(rawValue:)))
    _project = State(initialValue: draft.args["project"])
    _window = State(initialValue: draft.args["window"])
  }

  private var targets: [MacRecord] { FromYou.targets(model.macs) }
  /// The Mac it goes to: the one picked, else the one that reported last.
  private var mac: MacRecord? {
    targets.first { Deployment.clean($0.deployment) == Deployment.clean(deployment) } ?? targets.first
  }
  private var blank: Bool { text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

  private func command(to mac: MacRecord) -> Command {
    var args = ["text": text]
    if let hint { args["hint"] = hint.rawValue }
    if let project { args["project"] = project }
    if let window { args["window"] = window }
    if let count = ComposerRules.photosArg(photos.photos.count) { args["photos"] = count }
    return Command.draft(deployment: mac.deployment, action: .compose, args: args)
  }

  private var takesPhotos: Bool { mac?.status.takesPhotos ?? false }

  /// Photos to a Mac that doesn't take them, then the codec's refusal once there is something to refuse (an empty box
  /// only leaves Send off).
  private var refusal: String? {
    if let refused = ComposerRules.photosRefusal(count: photos.photos.count, takesPhotos: takesPhotos) {
      return refused
    }
    return blank ? nil : mac.flatMap { CommandText.problem(command(to: $0)) }
  }

  var body: some View {
    NavigationStack {
      ScrollView {
        VStack(alignment: .leading, spacing: 18) {
          if let mac { ComposeToRow(mac: mac, targets: targets, macs: model.macs, deployment: $deployment) }
          ComposeHintChips(hint: $hint)
          if let mac { ComposeDetails(status: mac.status, project: $project, window: $window) }
          Text(
            "Face ID, then bosun files it as yours, accepted. Messages to people, merges and pushes still come back "
              + "for your Approve."
          )
          .font(.footnote).foregroundStyle(Palette.muted)
        }
        .padding(.horizontal, 20).padding(.top, 8).padding(.bottom, 24)
        .disabled(busy)
      }
      .background(Palette.ground)
      .safeAreaInset(edge: .bottom) { composer }
      .navigationTitle("New for bosun")
      .navigationBarTitleDisplayMode(.inline)
      .toolbar {
        ToolbarItem(placement: .cancellationAction) {
          Button("Cancel") { dismiss() }.accessibilityIdentifier("compose-cancel")
        }
      }
      .onChange(of: deployment) { _, _ in
        project = nil
        window = nil
      }
      .onDisappear { Task { await dictation.stop() } }
    }
  }

  // MARK: The composer

  /// The chat composer at the sheet's foot, right above the keyboard: To, the hint and the details scroll above it.
  private var composer: some View {
    ChatComposer(
      placeholder: "What should bosun do?", text: $text,
      listening: ComposerDemo.listening || dictation.listening,
      sendEnabled: sendable, busy: busy,
      sendLabel: "Send with Face ID",
      count: ComposerRules.count(ComposeRules.length(text), limit: ComposeRules.textLimit),
      note: [refusal, photos.problem, dictation.problem, error].compactMap { $0 }.first { !$0.isEmpty },
      noteIsProblem: true,
      photos: photos.photos, canAttach: takesPhotos || !photos.photos.isEmpty, attachRoom: photos.room > 0,
      identifier: "compose",
      mic: { Task { await toggleDictation() } },
      send: { Task { await send() } },
      attach: { photoSource = $0 },
      removePhoto: { photos.remove($0) }
    )
    .padding(.horizontal, 12).padding(.top, 8).padding(.bottom, 6)
    .background(Palette.ground)
    .modifier(ComposerPhotoPickers(photos: photos, source: $photoSource))
  }

  private func toggleDictation() async {
    if dictation.listening {
      await dictation.stop()
    } else {
      await dictation.start(before: text) { text = $0 }
    }
  }

  // MARK: Send

  private var sendable: Bool {
    mac != nil && ComposerRules.canSend(text: text, refusal: refusal, busy: busy || photos.adding)
  }

  /// Face ID (demo mode skips it), the compose it replaces taken back (Edit), then the sheet closes and the send goes
  /// on behind it.
  private func send() async {
    guard let mac else { return }
    busy = true
    defer { busy = false }
    error = nil
    await dictation.stop()
    let command = command(to: mac)
    if let problem = CommandText.problem(command) {
      error = problem
      return
    }
    let name = MacName.text(mac.deployment, macs: model.macs)
    let reason = CommandText.sentence(command, mac: name, updateVersion: nil)
    if !AppMode.demo, let refused = await FaceID.confirm(reason: reason) {
      error = refused
      return
    }
    if let old = draft.replacing, let refused = await compose.cancel(old) {
      error = refused
      return
    }
    if let refused = compose.hold(photos.jpegs, for: command.commandId) {
      error = refused
      return
    }
    dismiss()
    Task { await compose.send(command, macName: name, model: model) }
  }
}
