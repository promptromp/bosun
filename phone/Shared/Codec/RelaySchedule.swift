import Foundation

/// The relay's four kinds of recurring work.
enum RelayWork: CaseIterable, Sendable {
  case report, answers, commands, sweep
}

/// What the relay's once-a-second tick should do now. Pure: every date is passed in, none is read.
///
/// The engine calls `due`, runs what it names, calls `ran` for each (and `succeeded`, `networkFailed` or
/// `throttled` by how it went), then `ticked` once at the end of the tick.
struct RelaySchedule: Equatable, Sendable {
  var last: [RelayWork: Date] = [:]
  /// A throttle's retry-after: nothing is due before it.
  var pausedUntil: Date?
  /// Network failures in a row.
  var failures = 0
  /// When the last of them happened: nothing is due before the backoff from it, work never run included.
  var failedAt: Date?
  /// When the engine last finished a tick; set by `ticked`, never by `due`.
  var lastTick: Date?
  /// Set by `woke`, cleared by the next `ticked`.
  var wakePending = false

  /// The dispatch timer's leeway (used by the engine). `due` also forgives this much of an interval, so a
  /// 1 s tick with jitter never pushes a 5 s poll to 6 s.
  static let leeway: TimeInterval = 0.5

  static let reportInterval: TimeInterval = 30
  static let reportIntervalWhileHeld: TimeInterval = 10
  static let answersInterval: TimeInterval = 5
  static let commandsInterval: TimeInterval = 10
  static let sweepInterval: TimeInterval = 86_400
  /// A gap since the last tick longer than twice the shortest interval (answers, 5 s) means the process was
  /// suspended: everything is due.
  static let gapLimit: TimeInterval = 2 * answersInterval

  private static let backoffs: [TimeInterval] = [5, 10, 20, 40, 60]

  /// How long each kind of work waits after its own last run while failing: 5, 10, 20, 40, 60, 60... after
  /// 1, 2, 3, 4, 5, 6... failures in a row; 0 with none.
  var backoff: TimeInterval {
    guard failures > 0 else { return 0 }
    return Self.backoffs[min(failures, Self.backoffs.count) - 1]
  }

  /// What is due now. Nothing while paused. Work never run is due at once, but not before the backoff. Everything
  /// but the sweep is due after a wake or a gap since the last tick of more than twice the shortest interval
  /// (answers still only while asks are open); that also skips the backoff, since a wake is when the network may
  /// be back. The sweep follows its own day. A watch event makes the report due, but not before the backoff.
  /// `holdEnds`: when the first held ask's hold ends on its cap (bosun's `heldUntil`), nil when no held ask has
  /// one. Only then does the report run every 10 s, and once more right at that time; an ask held with no cap (one
  /// at the Mac while the Mac is in use) can end only when the Mac goes idle, which the 30 s report notices.
  func due(now: Date, openAsks: Bool, holdEnds: Date?, watchFired: Bool) -> Set<RelayWork> {
    if let pausedUntil, now < pausedUntil { return [] }
    let everything = wakePending || lastTick.map { now.timeIntervalSince($0) > Self.gapLimit } == true
    return Set(
      RelayWork.allCases.filter { work in
        if work == .answers && !openAsks { return false }
        if everything && work != .sweep { return true }
        return isDue(work, now: now, holdEnds: holdEnds, watchFired: watchFired)
      })
  }

  private func isDue(_ work: RelayWork, now: Date, holdEnds: Date?, watchFired: Bool) -> Bool {
    if failures > 0, let failedAt, now.timeIntervalSince(failedAt) < backoff - Self.leeway { return false }
    guard let last = last[work] else { return true }
    // No leeway here: a report a moment early would still find the ask held, and its stamp would pass the end.
    if work == .report, let holdEnds, last < holdEnds, now >= holdEnds {
      return true
    }
    let elapsed = now.timeIntervalSince(last)
    let watched = work == .report && watchFired
    let wait = watched ? backoff : max(Self.interval(work, capped: holdEnds != nil), backoff)
    return elapsed >= wait - Self.leeway
  }

  private static func interval(_ work: RelayWork, capped: Bool) -> TimeInterval {
    switch work {
    case .report: return capped ? reportIntervalWhileHeld : reportInterval
    case .answers: return answersInterval
    case .commands: return commandsInterval
    case .sweep: return sweepInterval
    }
  }

  mutating func ran(_ work: RelayWork, at: Date) {
    last[work] = at
  }

  /// A throttle error: nothing is due until `retryAfter` seconds from now. After that the normal rules apply.
  mutating func throttled(retryAfter: TimeInterval, now: Date) {
    pausedUntil = now.addingTimeInterval(retryAfter)
  }

  mutating func networkFailed(at now: Date) {
    failures += 1
    failedAt = now
  }

  mutating func succeeded() {
    failures = 0
  }

  /// The Mac woke: everything is due on the next `due` call, until the next `ticked`.
  mutating func woke() {
    wakePending = true
  }

  /// The engine calls this once after each tick: it records the tick for the gap rule and ends a wake.
  mutating func ticked(at: Date) {
    lastTick = at
    wakePending = false
  }
}
