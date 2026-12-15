// The card when its request was handled somewhere else (task:2026-12-14/yfcxr4): a button pressed on a card whose
// request has left Waiting (answered at the Mac, dismissed, expired) answered nothing and left the card as it was, so
// the tap seemed stuck. Apple's guidance for a widget's or Live Activity's button is to update it with the result of
// the intent, so the card now says where the request went, in the answered layout (no Approve under the finger, Next
// when others wait). The same state replaces "Answered: <answer>" when the relay reports that this phone's answer came
// after the Mac had closed the request (`lateWord`), since that answer was never used.
import Foundation

enum CardHandled {
  /// Where a request that has left Waiting went.
  enum Place: Equatable, Sendable {
    /// Its Mac closed it: answered there, or gone from its window some other way.
    case mac
    /// Answered on this phone (another way than this button: the app, a notification, Siri).
    case answered
    /// Dismissed on this phone.
    case dismissed
    /// Past its day.
    case expired
  }

  /// The relay's word in its Mac's `missed` for an answer that came after the Mac closed the request
  /// (`AnswerOutcome.late`): the answer was not used.
  static let lateWord = "late"

  /// Where the request went, or nil while it still waits (`WaitingRule.isGone`). The Mac's word comes first: History
  /// files a request its Mac closed as `closedOnMac` too.
  static func place(
    askId: String, deployment: String, sentAt: Date, records: WaitingRecords, now: Date
  ) -> Place? {
    guard WaitingRule.isGone(askId: askId, deployment: deployment, sentAt: sentAt, records: records, now: now)
    else {
      return nil
    }
    if records.closed[ClosedKey.key(deployment: deployment, askId: askId)] != nil { return .mac }
    switch records.history.first(where: { $0.askId == askId })?.outcome {
    case .closedOnMac: return .mac
    case .answered: return .answered
    case .dismissed: return .dismissed
    case .expired, .ended: return .expired
    case nil: return records.answered.contains(askId) ? .answered : .expired
    }
  }

  /// The card's line, one line on the Lock Screen.
  static func line(_ place: Place) -> String {
    switch place {
    case .mac: "Already handled at the Mac"
    case .answered: "Already answered on this phone"
    case .dismissed: "Already dismissed on this phone"
    case .expired: "Expired: no longer waiting"
    }
  }

  /// The card's line with what settled it, when its Mac says (`SettledText`, for a request handled at the Mac):
  /// "Approved at the Mac, 09:24"; else `line(place)`.
  static func line(_ place: Place, settled: SettledAsk?, now: Date) -> String {
    guard place == .mac, let settled else { return line(place) }
    return SettledText.line(settled, now: now)
  }

  /// The answered card's line: where the request went when it was handled elsewhere, else "Answered: <answer>" or
  /// "Not sent yet: <answer>" (`AnswerUnsent.cardLine`).
  static func answerLine(_ card: CardState) -> String {
    card.elsewhere ? card.answer : AnswerUnsent.cardLine(card.answer, unsent: card.unsent)
  }

  /// An answered card whose answer its Mac lists as late (`missed`: `ClosedKey` -> the relay's word): the card says
  /// it was handled at the Mac, and how when the Mac says (`settled`); nil for any other card, or one that says so
  /// already.
  static func late(
    _ card: CardState, missed: [String: String], settled: [String: SettledAsk] = [:], more: Int, by: String,
    at: Date
  ) -> CardState? {
    let key = ClosedKey.key(deployment: card.deployment, askId: card.askId)
    guard card.state == .answered, !card.elsewhere, missed[key] == lateWord else { return nil }
    return card.handled(line(.mac, settled: settled[key], now: at), by: by, at: at, more: more)
  }
}

extension CardState {
  /// The request was handled elsewhere (`CardHandled`): the answered layout, with `line` where the answer goes and
  /// `more` for its Next. Never "Not sent yet": this phone sends nothing for it.
  func handled(_ line: String, by: String, at: Date, more: Int) -> CardState {
    var updated = answered(line, by: by, at: at, more: more)
    updated.elsewhere = true
    return updated
  }
}
