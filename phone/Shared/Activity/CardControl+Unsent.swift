// The card after an answer's upload: "Answered" once the answer went, "Not sent yet" if it is still in the outbox
// (`CardState.unsent`, task:2026-12-12/mnqp5c). Any later refresh does the same (`CardPlan.next`); this is the one
// right after the upload.
import ActivityKit
import Foundation

extension CardControl {
  /// After an answer's upload: a card answered for `askId` says "Not sent yet" while the answer is still in the
  /// outbox, "Answered" once it has left. While the upload ran the answer was in flight, and the card said
  /// "Answered" (`Outbox.sending`). ok, same (already so), other (the card shows something else) or none.
  @discardableResult
  static func markSent(askId: String, by: String) async -> String {
    let unsent = Outbox.unsentAnswers()[askId] != nil
    return await CardGate.shared.run {
      guard let card = live() else { return "none" }
      let current = state(card)
      guard current.askId == askId, current.state == .answered else { return "other" }
      guard current.unsent != unsent else { return "same" }
      var settled = current.restamped(by: by, at: Date())
      settled.unsent = unsent
      await set(card, settled)
      return "ok"
    }
  }
}
