// The item page's reply box: a compose with `item`, behind Face ID. bosun adds it to the item's thread as your note
// and tells the orchestrator; it is never an approval, whatever it says.
import SwiftUI

struct ComposeReplyBox: View {
  @EnvironmentObject var model: PhoneModel
  @EnvironmentObject var compose: ComposeModel
  let deployment: String
  let itemId: String
  @State private var text = ComposerMock.look == nil ? "" : ComposerMock.text
  @State private var photos = ComposerMock.look == nil ? [] : ComposerMock.photos
  @State private var busy = false
  @State private var error: String?

  private var command: Command {
    Command.draft(deployment: deployment, action: .compose, args: ["item": itemId, "text": text])
  }
  private var blank: Bool { text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
  private var refusal: String? { blank ? nil : CommandText.problem(command) }

  var body: some View {
    Group {
      if let look = ComposerMock.look { mock(look) } else { box }
    }
    .padding(.horizontal, 16).padding(.top, 8).padding(.bottom, 6)
    .background(Palette.ground)
  }

  /// The composer's mock in place of the box (task:2026-12-08/kpgg7q): `-bosunComposer card|row`, demo only.
  private func mock(_ look: ComposerLook) -> some View {
    ChatComposer(
      look: look, placeholder: "Reply to bosun", text: $text, attachments: photos,
      listening: ComposerMock.listening,
      sendEnabled: ComposerRules.canSend(text: text, attachments: photos.count, refusal: refusal, busy: busy),
      sendLabel: "Send the reply",
      count: ComposerRules.count(ComposeRules.length(text), limit: ComposeRules.textLimit),
      note: refusal ?? error ?? "A reply is a note, never an approval.",
      noteIsProblem: refusal != nil || error != nil,
      identifier: "reply",
      actions: ComposerActions(
        remove: { id in photos.removeAll { $0.id == id } }, send: { Task { await send() } }))
  }

  private var box: some View {
    VStack(alignment: .leading, spacing: 6) {
      HStack(alignment: .bottom, spacing: 8) {
        // A rounded rectangle, the composer's field (docs/design/phone-composer.md), never a capsule: a capsule's
        // round ends cut into a second line, and a reply runs to five.
        TextField("Reply to bosun", text: $text, axis: .vertical)
          .lineLimit(1...5)
          .padding(.horizontal, 16).padding(.vertical, 12)
          .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Palette.section))
          .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).stroke(Palette.line))
          .disabled(busy)
          .accessibilityIdentifier("reply-text")
        Button {
          Task { await send() }
        } label: {
          Image(systemName: "arrow.up").font(.body.weight(.bold)).foregroundStyle(Palette.onAction)
            .frame(width: 44, height: 44)
            .background(Circle().fill(Palette.action.opacity(blank || refusal != nil ? 0.3 : 1)))
        }
        .buttonStyle(.plain)
        .disabled(busy || blank || refusal != nil)
        .accessibilityLabel("Send the reply")
        .accessibilityIdentifier("reply-send")
      }
      Text(refusal ?? error ?? "A reply is a note, never an approval.")
        .font(.caption).foregroundStyle(refusal != nil || error != nil ? Palette.problem : Palette.muted)
        .accessibilityIdentifier("reply-note")
    }
  }

  private func send() async {
    busy = true
    defer { busy = false }
    error = nil
    let command = command
    if let problem = CommandText.problem(command) {
      error = problem
      return
    }
    let name = MacName.text(deployment, macs: model.macs)
    let reason = CommandText.sentence(command, mac: name, updateVersion: nil)
    if !AppMode.demo, let refused = await FaceID.confirm(reason: reason) {
      error = refused.isEmpty ? nil : refused
      return
    }
    text = ""
    await compose.send(command, macName: name, model: model)
  }
}
