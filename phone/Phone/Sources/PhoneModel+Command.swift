// A long command's answer from its page (docs/design/phone-relay.md, "Long commands"): Approve or Reject, after Face
// ID, marked with `CommandAsk.via`, the one answer the relay runs for a request otherwise only the Mac answers.
import UIKit

extension PhoneModel {
  /// A long command's Approve or Reject from its page, after Face ID (`CommandAsk`): "approve" or "deny", which the
  /// relay turns into the report's yes and no, and `via` the one mark the relay runs for it.
  func answerCommand(_ ask: Ask, approve: Bool) async {
    guard ask.isCommand, !refuseSecond(ask) else { return }
    let text = approve ? "approve" : "deny"
    let outgoing = Recorder.answer(
      askId: ask.askId, text: text, via: CommandAsk.via, source: Source.app,
      locked: !UIApplication.shared.isProtectedDataAvailable, deployment: ask.deployment,
      title: ask.title, window: ask.window)
    recompute()
    _ = await CardControl.markAnswered(askId: ask.askId, text: text, by: "app")
    if !demo { await Recorder.upload([outgoing], source: Source.app) }
    lastAction = "answered \(ask.askId): \(text)"
    watchAnswer(ask)
  }
}
