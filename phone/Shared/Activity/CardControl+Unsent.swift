// The card after an answer's upload: "Not sent yet" turns to "Answered" once the answer went (`CardState.unsent`,
// task:2026-12-12/mnqp5c). Any later refresh does the same (`CardPlan.next`); this is the one right after the upload.
import ActivityKit
import Foundation

extension CardControl {
  /// After an answer's upload: a card that says "Not sent yet" for `askId` says "Answered" once the answer has left
  /// the outbox. ok, unsent (still in the outbox), other (the card shows something else) or none.
  @discardableResult
  static func markSent(askId: String, by: String) async -> String {
    guard Outbox.unsentAnswers()[askId] == nil else { return "unsent" }
    return await CardGate.shared.run {
      guard let card = live() else { return "none" }
      let current = state(card)
      guard current.askId == askId, current.state == .answered, current.unsent else { return "other" }
      var sent = current.restamped(by: by, at: Date())
      sent.unsent = false
      await set(card, sent)
      return "ok"
    }
  }
}
