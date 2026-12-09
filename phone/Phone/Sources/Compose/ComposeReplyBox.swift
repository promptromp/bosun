// The item page's reply box: the chat composer (docs/design/phone-composer.md) at the foot of the thread, a compose
// with `item`, behind Face ID. bosun adds it to the item's thread as your note and tells the orchestrator; it is never
// an approval, whatever it says.
import SwiftUI

struct ComposeReplyBox: View {
  @EnvironmentObject var model: PhoneModel
  @EnvironmentObject var compose: ComposeModel
  @StateObject private var dictation = ComposeDictation()
  let deployment: String
  let itemId: String
  @State private var text = ComposerDemo.text
  @State private var busy = false
  @State private var error: String?
  @StateObject private var photos = ComposerPhotos(jpegs: ComposerDemo.photos)
  @State private var photoSource: ComposerSource?

  private var command: Command {
    var args = ["item": itemId, "text": text]
    if let count = ComposerRules.photosArg(photos.photos.count) { args["photos"] = count }
    return Command.draft(deployment: deployment, action: .compose, args: args)
  }
  private var takesPhotos: Bool {
    let mac = model.macs.first { Deployment.clean($0.deployment) == Deployment.clean(deployment) }
    return mac?.status.takesPhotos ?? false
  }
  private var blank: Bool { text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
  private var refusal: String? {
    ComposerRules.photosRefusal(count: photos.photos.count, takesPhotos: takesPhotos)
      ?? (blank ? nil : CommandText.problem(command))
  }
  private var problem: String? {
    [refusal, photos.problem, dictation.problem, error].compactMap { $0 }.first { !$0.isEmpty }
  }

  var body: some View {
    ChatComposer(
      placeholder: "Reply to bosun", text: $text,
      listening: ComposerDemo.listening || dictation.listening,
      sendEnabled: ComposerRules.canSend(text: text, refusal: refusal, busy: busy || photos.adding),
      busy: busy,
      sendLabel: "Send the reply",
      count: ComposerRules.count(ComposeRules.length(text), limit: ComposeRules.textLimit),
      note: problem ?? "A reply is a note, never an approval.", noteIsProblem: problem != nil,
      photos: photos.photos, canAttach: takesPhotos || !photos.photos.isEmpty, attachRoom: photos.room > 0,
      identifier: "reply",
      mic: { Task { await toggleDictation() } },
      send: { Task { await send() } },
      attach: { photoSource = $0 },
      removePhoto: { photos.remove($0) }
    )
    .padding(.horizontal, 16).padding(.top, 8).padding(.bottom, 6)
    .background(Palette.ground)
    .modifier(ComposerPhotoPickers(photos: photos, source: $photoSource))
    .onDisappear { Task { await dictation.stop() } }
  }

  private func toggleDictation() async {
    if dictation.listening {
      await dictation.stop()
    } else {
      await dictation.start(before: text) { text = $0 }
    }
  }

  private func send() async {
    busy = true
    defer { busy = false }
    error = nil
    await dictation.stop()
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
    if let refused = compose.hold(photos.jpegs, for: command.commandId) {
      error = refused
      return
    }
    text = ""
    photos.removeAll()
    await compose.send(command, macName: name, model: model)
  }
}
