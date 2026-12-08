// The compose sheet (docs/phone-app.md, "Compose"): new work for bosun in your own words. To (the Mac that reported
// last, or one you pick), the text with Dictate, an optional hint of what it is (bosun decides by default), optional
// project and window, then Send behind Face ID. The sheet closes at once; the toast and From you say the rest.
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
  @State private var photos = ComposerMock.look == nil ? [] : ComposerMock.photos
  @State private var busy = false
  @State private var error: String?

  init(draft: ComposeDraft) {
    self.draft = draft
    _deployment = State(initialValue: draft.deployment ?? "")
    _text = State(initialValue: draft.args["text"] ?? (ComposerMock.look == nil ? "" : ComposerMock.text))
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
    return Command.draft(deployment: mac.deployment, action: .compose, args: args)
  }

  /// The codec's refusal, once there is something to refuse (an empty box only leaves Send off).
  private var refusal: String? { blank ? nil : mac.flatMap { CommandText.problem(command(to: $0)) } }

  var body: some View {
    NavigationStack {
      ScrollView {
        VStack(alignment: .leading, spacing: 18) {
          if let mac { ComposeToRow(mac: mac, targets: targets, macs: model.macs, deployment: $deployment) }
          if ComposerMock.look == nil { editor }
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
      .safeAreaInset(edge: .bottom) {
        if let look = ComposerMock.look { mockComposer(look) } else { sendBar }
      }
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

  // MARK: The text

  private var editor: some View {
    VStack(alignment: .leading, spacing: 10) {
      TextField("What should bosun do?", text: $text, axis: .vertical)
        .font(.title3).foregroundStyle(Palette.ink)
        .lineLimit(4...12)
        .accessibilityIdentifier("compose-text")
      HStack(alignment: .center) {
        let length = ComposeRules.length(text)
        Text(verbatim: "\(length.formatted()) / \(ComposeRules.textLimit.formatted())")
          .font(.caption).monospacedDigit()
          .foregroundStyle(length > ComposeRules.textLimit ? Palette.problem : Palette.muted)
          .accessibilityIdentifier("compose-count")
        Spacer()
        dictateButton
      }
      if let note = refusal ?? dictation.problem {
        Text(note).font(.footnote).foregroundStyle(Palette.problem).accessibilityIdentifier("compose-refusal")
      }
    }
    .padding(16)
    .background(RoundedRectangle(cornerRadius: 18).fill(Palette.section))
  }

  private var dictateButton: some View {
    Button {
      Task {
        if dictation.listening {
          await dictation.stop()
        } else {
          await dictation.start(before: text) { text = $0 }
        }
      }
    } label: {
      let words = dictation.listening ? "Stop" : "Dictate"
      Label {
        Text(words).layoutAudit(
          "compose-dictate", .control, text: words, font: .subheadline.weight(.semibold))
      } icon: {
        Image(systemName: dictation.listening ? "stop.fill" : "mic.fill")
      }
      .font(.subheadline.weight(.semibold)).foregroundStyle(Palette.onAction)
      .padding(.horizontal, 14).frame(minHeight: 38)
      .background(Capsule().fill(Palette.action))
    }
    .buttonStyle(.plain)
    .accessibilityIdentifier("compose-dictate")
  }

  /// The composer's mock at the sheet's foot in place of the editor and the Send bar (task:2026-12-08/kpgg7q):
  /// `-bosunComposer card|row`, demo only.
  private func mockComposer(_ look: ComposerLook) -> some View {
    ChatComposer(
      look: look, placeholder: "What should bosun do?", text: $text, attachments: photos,
      listening: ComposerMock.listening || dictation.listening,
      sendEnabled: sendable || (!busy && !photos.isEmpty && refusal == nil && mac != nil),
      sendLabel: "Send with Face ID",
      count: ComposerRules.count(ComposeRules.length(text), limit: ComposeRules.textLimit),
      note: refusal ?? dictation.problem ?? error, noteIsProblem: true,
      identifier: "compose",
      actions: ComposerActions(
        remove: { id in photos.removeAll { $0.id == id } },
        mic: {
          Task {
            if dictation.listening {
              await dictation.stop()
            } else {
              await dictation.start(before: text) { text = $0 }
            }
          }
        },
        send: { Task { await send() } })
    )
    .padding(.horizontal, 12).padding(.top, 8).padding(.bottom, 6)
    .background(Palette.ground)
  }

  // MARK: Send

  private var sendBar: some View {
    VStack(spacing: 6) {
      Button {
        Task { await send() }
      } label: {
        HStack(spacing: 8) {
          Image(systemName: "faceid").accessibilityHidden(true)
          Text("Send")
        }
        .font(.body.weight(.semibold)).foregroundStyle(Palette.onAction)
        .frame(maxWidth: .infinity, minHeight: 54)
        .background(Capsule().fill(Palette.action.opacity(sendable ? 1 : 0.3)))
      }
      .buttonStyle(.plain)
      .disabled(!sendable)
      .accessibilityIdentifier("compose-send")
      if let error, !error.isEmpty {
        Text(error).font(.footnote).foregroundStyle(Palette.problem).accessibilityIdentifier("compose-error")
      }
    }
    .padding(.horizontal, 20).padding(.top, 10).padding(.bottom, 6)
    .background(Palette.ground)
  }

  private var sendable: Bool { !busy && !blank && refusal == nil && mac != nil }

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
    dismiss()
    Task { await compose.send(command, macName: name, model: model) }
  }
}
