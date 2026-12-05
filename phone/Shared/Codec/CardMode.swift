import Foundation

/// A sighting of the Live Activity card: the app saw it on screen at `seenAt`.
struct CardSighting: Codable, Equatable, Sendable {
  var activityId: String
  var startedAt: Date
  var seenAt: Date

  /// The sighting after the app saw the card `activityId` at `now`: a new card (or an
  /// untrustworthy start dated in the future) begins at `now`; the same one only updates `seenAt`.
  static func after(saw activityId: String, now: Date, previous: CardSighting?) -> CardSighting {
    if let sighting = previous, sighting.activityId == activityId, sighting.startedAt <= now {
      return CardSighting(activityId: activityId, startedAt: sighting.startedAt, seenAt: now)
    }
    return CardSighting(activityId: activityId, startedAt: now, seenAt: now)
  }
}

/// Card mode: while the card shows, ordinary asks are presented quietly.
enum CardMode {
  static let cardLifetime: TimeInterval = 8 * 3600
  static let trustWindow: TimeInterval = 3600

  static func showing(_ sighting: CardSighting?, now: Date) -> Bool {
    guard let sighting else { return false }
    // A sighting dated in the future is never trusted: when in doubt, alert.
    let age = now.timeIntervalSince(sighting.startedAt)
    let unseen = now.timeIntervalSince(sighting.seenAt)
    return (0...cardLifetime).contains(age) && (0...trustWindow).contains(unseen)
  }

  /// What the NSE does with a request (see `nseDecision`).
  /// Only a request read explicitly as ordinary (`.active`) is ever quietened, never `.unknown`, and only
  /// with card mode and the background path both on: with the path off the card could never alert.
  static func nseDecision(
    variant: Variant, switches: CardSwitches, sighting: CardSighting?, now: Date,
    claimant: Claimant?
  ) -> NSEDecision {
    guard variant == .active, switches.quietWhileCard, switches.bg else { return .alert }
    guard showing(sighting, now: now) else { return .alertAndClaim }
    switch claimant {
    case .cardAlerted: return .passive
    case .notification: return .alert
    case .cardPending, nil: return .awaitCard
    }
  }

  /// How long the NSE waits for the card's alert, and how often it looks.
  static let claimWait: TimeInterval = 3
  static let claimPoll: TimeInterval = 0.1

  /// After the wait (or when the card is still pending), the NSE claims the alert; this maps what came of it.
  /// Passive only when the claim was lost to a card that has already alerted: a card still pending, a claim
  /// error or a win all alert, so the worst case is two alerts, never none.
  static func nseAfterClaim(result: ClaimResult, claimant: Claimant?) -> NSEDecision {
    result == .lost && claimant == .cardAlerted ? .passive : .alert
  }

  /// Whether the card may record that its alert went out (`cardAlerted`, after which the NSE delivers the
  /// notification quietly): only for a claim it won, an alerting update that ran to its end (not cancelled
  /// by its timeout, which may cut it short), and the card still live afterwards (an update to a card that
  /// ended returns without alerting). Otherwise the claim stays `cardPending` and the NSE alerts too: the
  /// worst case is two alerts, never none.
  static func cardMayMarkAlerted(claim: ClaimResult?, cancelled: Bool, cardStillLive: Bool) -> Bool {
    claim == .won && !cancelled && cardStillLive
  }

  /// Whether the app's background update claims the one alert for the card: card mode and the path
  /// on, an ordinary request, a live card that will show it, and the request still Waiting.
  /// Not for a request already answered, nor one the card already shows answered, nor one that came late
  /// (`Lateness`: the card shows it without alerting).
  static func cardShouldClaim(variant: Variant, switches: CardSwitches, card: CardClaimFacts) -> Bool {
    variant == .active && switches.quietWhileCard && switches.bg && card.cardLive && card.willShow
      && card.stillWaiting && !card.askAnswered && !card.sameAsAnsweredCard && !card.late
  }
}

/// What the app knows of the card and the request when it decides whether to claim the alert
/// (`CardMode.cardShouldClaim`).
struct CardClaimFacts: Sendable {
  var cardLive: Bool
  var willShow: Bool
  var stillWaiting: Bool
  var askAnswered: Bool
  var sameAsAnsweredCard: Bool
  var late: Bool
}

/// The NSE's choice for a request in card mode.
enum NSEDecision: Equatable, Sendable {
  /// Deliver as the request's own variant; no claim.
  case alert
  /// Deliver as usual and record that the notification alerted, so the card stays silent.
  case alertAndClaim
  /// A fresh sighting says the card shows: poll for the card's alert (up to `claimWait`); passive once it
  /// has alerted, else claim the alert and map the outcome with `nseAfterClaim`.
  case awaitCard
  /// The card claimed the alert: deliver quietly.
  case passive
}

/// Which delivered notifications belong to an ask.
enum NotificationMatch {
  static func ids(_ delivered: [(id: String, askId: String?)], askId: String) -> [String] {
    delivered.filter { $0.askId == askId }.map(\.id)
  }

  /// The notifications of any of `askIds`, in the order delivered.
  static func ids(_ delivered: [(id: String, askId: String?)], askIds: Set<String>) -> [String] {
    delivered.filter { $0.askId.map(askIds.contains) ?? false }.map(\.id)
  }
}

/// Whether a Mac's report is recent enough to call it live.
enum MacFreshness {
  static let window: TimeInterval = 900

  static func fresh(reportedAt: Date, now: Date) -> Bool {
    now.timeIntervalSince(reportedAt) <= window
  }
}
