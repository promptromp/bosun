// A phone answer that never reached its window, as the phone says it: the relay's word (its Mac record's
// `missed`, `RelayAsks.missed`) as a reason and where to answer instead. Words only, never bosun's text.
import Foundation

enum AnswerMiss {
  /// Why it missed, for History. A word a later relay adds reads as "unknown".
  static func reason(_ word: String) -> String {
    switch word {
    case "gone": "Didn't reach the window: bosun couldn't see this request on screen, so it stopped."
    case "refused": "Didn't reach the window: bosun refused the answer."
    case "nothingTyped": "Didn't reach the window: bosun was busy and typed nothing."
    case CardHandled.lateWord: "Not used: it was already handled at the Mac when your answer came."
    default: "bosun couldn't tell whether the answer reached the window."
    }
  }

  /// The card's line: the reason, then where to go. "Check it" where bosun may have pressed a key (it stopped on
  /// a changed screen) or can't tell; "Answer it" where it typed nothing.
  static func line(_ word: String) -> String {
    // A late answer's request is closed, so it never waits again: nothing is left to do at the Mac.
    if word == CardHandled.lateWord { return reason(word) }
    let typedNothing = word == "refused" || word == "nothingTyped"
    return reason(word) + (typedNothing ? " Answer it at the Mac." : " Check it at the Mac.")
  }

  /// The line under an answer in History while its Mac lists it as missed (for a day, as `closed`); nil otherwise.
  static func historyLine(_ entry: HistoryEntry, missed: [String: String]) -> String? {
    guard entry.outcome.isAnswered,
      let word = missed[ClosedKey.key(deployment: entry.deployment, askId: entry.askId)]
    else { return nil }
    return reason(word)
  }
}

/// The Macs' reports read again after an answer in the app, since the Mac record has no push: until the request's
/// Mac closed it or lists the answer as missed, or these waits run out (the app reads them again whenever it comes
/// to the front).
enum AnswerWatch {
  /// Seconds before each read. The relay polls answers every 5 s and reports at the next tick after one.
  static let delays: [TimeInterval] = [5, 10, 15, 25, 35]

  static func settled(askId: String, deployment: String, macs: [MacRecord]) -> Bool {
    let key = ClosedKey.key(deployment: deployment, askId: askId)
    return MacRows.closedMap(macs)[key] != nil || MacRows.missedMap(macs)[key] != nil
  }
}
