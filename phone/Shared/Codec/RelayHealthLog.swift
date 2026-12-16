// The relay's log of how iCloud and bosun answer it (task:2026-12-14/z2fag9): each error once until a fully good
// poll, each throttle's wait, and each change of health with how long the one before lasted. One line each, in
// `relay.launchd.out` beside the command lines, so that a day of polling (throttles, offline spells, iCloud
// refusing a write) can be read back without macOS's own log. Never a record's contents: the errors are the
// engine's own reasons, as `lastError` holds them.
import Foundation

/// The lines, pure: every date is passed in.
enum HealthLog {
  /// A store or bosun error the engine noted (`lastError`'s reason).
  static func error(_ reason: String, at: Date) -> String {
    "\(ISO.format(at)) error: \(reason)"
  }

  /// iCloud asked the relay to wait: nothing runs before `until`.
  static func throttled(retryAfter: TimeInterval, until: Date, at: Date) -> String {
    let wait = Int(retryAfter.rounded(.up))
    return "\(ISO.format(at)) iCloud asked to wait \(wait) s: nothing runs until \(ISO.format(until))"
  }

  /// The relay's health changed from `old`, which held since `since`; `cause`, the error that changed it (the
  /// only line a throttle, network or account error gets besides a throttle's wait).
  static func changed(
    to new: RelayHealth, from old: RelayHealth, since: Date, cause: String?, at: Date
  ) -> String {
    let lasted = Int(max(0, at.timeIntervalSince(since)).rounded())
    let why = cause.map { ": \($0)" } ?? ""
    let backoff = new == .offline ? "; trying again after \(backoffSteps)" : ""
    return "\(ISO.format(at)) health \(new.rawValue) (was \(old.rawValue) for \(lasted) s)\(why)\(backoff)"
  }

  /// "5, 10, 20, 40, then every 60 s", from the schedule's own backoffs.
  private static var backoffSteps: String {
    let steps = RelaySchedule.backoffs.map { String(Int($0)) }
    return "\(steps.dropLast().joined(separator: ", ")), then every \(steps.last ?? "60") s"
  }

  /// A line of the relay's own shell (its setup, the lock, the status file) with the time, as the engine's lines
  /// have it, after the prefix every line in `relay.launchd.out` starts with.
  static func stamped(_ text: String, at: Date) -> String {
    "bosun relay: \(ISO.format(at)) \(text)"
  }
}
