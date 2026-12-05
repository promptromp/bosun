// A request that reaches the phone late (the relay just started, the Mac slept), and how a push is delivered.
import Foundation

/// A request is late when it reaches the phone more than `after` past its sentAt. It arrives quietly, with its own
/// text and buttons: in Notification Center and Waiting, the card updated without alerting, so a backlog never
/// bursts into alerts.
enum Lateness {
  static let after: TimeInterval = 600

  /// False for an unknown sentAt (when in doubt, alert).
  static func isLate(sentAt: Date?, now: Date) -> Bool {
    guard let sentAt else { return false }
    return now.timeIntervalSince(sentAt) > after
  }
}

/// What the extension found behind a push: the request (with its text), nothing new (a coalesced push, or one
/// whose request another push showed), or a fetch that failed or timed out.
enum PushFetch: Sendable {
  case found
  case nothingNew
  case failed
}

/// How the extension delivers a push.
enum Delivery: String, Equatable, Sendable {
  /// Its own text, alerting as its variant says.
  case alert
  /// Its own text, quietly: it came late.
  case late
  /// The generic text, quietly: nothing new was behind the push.
  case nothingNew
  /// The generic text, alerting: the fetch failed, and a real request may be behind it.
  case fetchFailed

  var quiet: Bool { self == .late || self == .nothingNew }
  var generic: Bool { self == .nothingNew || self == .fetchFailed }

  static func of(fetch: PushFetch, sentAt: Date?, now: Date) -> Delivery {
    switch fetch {
    case .found: return Lateness.isLate(sentAt: sentAt, now: now) ? .late : .alert
    case .nothingNew: return .nothingNew
    case .failed: return .fetchFailed
    }
  }
}
