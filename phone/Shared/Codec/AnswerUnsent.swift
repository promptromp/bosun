// An answer given on this phone that is still in its outbox, not yet saved to iCloud, so its Mac has not had it
// (`Ask.unsent`, task:2026-12-12/mnqp5c): what Waiting, the request's page, the card and History say of it. Before,
// the phone said "Answered" at once, and an answer whose upload never finished left Waiting with nothing reaching the
// Mac (task:2026-12-12/3skyc8).
import Foundation

enum AnswerUnsent {
  /// The note in place of the answer buttons, and the card's word in place of "Answered".
  static let label = "Not sent yet"
  /// The button that tries the outbox again.
  static let sendNow = "Send now"
  /// Send now while it runs (the button waits, disabled, for its outcome: at most one save's timeout).
  static let sending = "Sending…"

  /// The line under the request's title in Waiting and on its page: while Send now runs, that it does; after a failed
  /// save, why (`SendFailure.reason`); else that the phone sends it when it gets through.
  static func line(_ text: String, attempt: UnsentTry? = nil) -> String {
    let words = "\u{201C}\(CardState.truncate(text, CardState.answerLimit))\u{201D}"
    switch attempt {
    case .sending:
      return "Sending your answer \(words) to bosun…"
    case .failed(let failure):
      return "You answered \(words), but it hasn't reached bosun: \(failure.reason) Send now tries again."
    case nil:
      return
        "You answered \(words), but bosun hasn't had it yet. The phone sends it when it gets through; Send now "
        + "tries again."
    }
  }

  /// The line under an answer in History while that answer is unsent (ask id -> its words); nil otherwise.
  static func historyLine(_ entry: HistoryEntry, unsent: [String: String]) -> String? {
    guard entry.outcome.isAnswered, unsent[entry.askId] != nil else { return nil }
    return "Not sent yet: bosun hasn't had this answer."
  }

  /// The card's line for a request this phone answered: "Answered: Approve", or "Not sent yet: Approve".
  static func cardLine(_ answer: String, unsent: Bool) -> String {
    "\(unsent ? label : "Answered"): \(answer)"
  }
}
