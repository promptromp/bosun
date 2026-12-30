// When a Lock Screen card starts by itself (docs/design/phone.md, "When a card starts").
import Foundation

/// The card coming back on its own, with the app in the foreground (the only time an app may start one without an
/// App Intent; a background start would need push-to-start, which CloudKit cannot send). iOS doesn't say whether a
/// card ended because it was swiped away or expired, so the phone keeps what every card has shown through (the newest
/// request's time) and a swipe means "not now": a card starts again only for a request sent after that.
enum CardResume {
  /// The request a card starts with on its own: the newest waiting one (`NewestRequest`), when it was sent after
  /// `shownThrough`, the setting is on and no card is live. `known` is the waiting set (`WaitingSet.shown`). nil: no
  /// card.
  static func ask(on: Bool, cardLive: Bool, known: [Ask], shownThrough: Date?) -> Ask? {
    // A request whose answer waits to be sent (`Ask.unsent`) waits on no one: no card starts for it.
    let waiting = known.filter { $0.unsent == nil }
    guard on, !cardLive, let newest = NewestRequest.pick(waiting) else { return nil }
    guard let shownThrough else { return newest }
    return newest.sentAt > shownThrough ? newest : nil
  }

  /// What cards have shown through once one shows `state`: its request's time, never earlier than before. An idle
  /// card shows no request.
  static func through(_ current: Date?, after state: CardState) -> Date? {
    guard state.state != .idle else { return current }
    return max(current ?? .distantPast, state.sentAt)
  }
}
