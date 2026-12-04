import Foundation

/// The times Snooze offers on a request.
enum SnoozeChoice: String, CaseIterable, Sendable {
  case hour, evening, morning
}

/// A request the person set aside until `until`. `sentAt` and `deployment` say which request it is and
/// when it expires (`WaitingRule.maxAge` after `sentAt`).
struct SnoozeEntry: Codable, Equatable, Sendable {
  var askId: String
  var deployment: String
  var sentAt: Date
  var until: Date
}

/// Snooze's rules: when each choice ends, which are offered, how snoozes split Waiting, what is pruned.
/// Pure: the clock and the calendar come in as arguments.
enum SnoozeRule {
  static let eveningHour = 18
  static let morningHour = 9

  /// When a choice ends: an hour from `now`, or the next 18:00 / 09:00 strictly after `now` in `calendar`.
  static func until(_ choice: SnoozeChoice, now: Date, calendar: Calendar) -> Date {
    switch choice {
    case .hour: return now.addingTimeInterval(3600)
    case .evening: return next(hour: eveningHour, after: now, calendar: calendar)
    case .morning: return next(hour: morningHour, after: now, calendar: calendar)
    }
  }

  private static func next(hour: Int, after now: Date, calendar: Calendar) -> Date {
    calendar.nextDate(
      after: now, matching: DateComponents(hour: hour, minute: 0, second: 0),
      matchingPolicy: .nextTime) ?? now.addingTimeInterval(86_400)
  }

  /// The choices that end before the request expires, with their times.
  static func offered(
    sentAt: Date, now: Date, calendar: Calendar
  ) -> [(choice: SnoozeChoice, until: Date)] {
    let expiry = sentAt.addingTimeInterval(WaitingRule.maxAge)
    return SnoozeChoice.allCases
      .map { (choice: $0, until: until($0, now: now, calendar: calendar)) }
      .filter { $0.until < expiry }
  }

  /// Whether a snooze may be made to end at `until`: after `now`, and before the request expires.
  static func valid(until: Date, now: Date, sentAt: Date) -> Bool {
    until > now && until < sentAt.addingTimeInterval(WaitingRule.maxAge)
  }

  /// Waiting split into what is still shown and what a running snooze hides; order is kept.
  static func split(
    _ waiting: [Ask], entries: [SnoozeEntry], now: Date
  ) -> (shown: [Ask], snoozed: [Ask]) {
    let running = Set(entries.filter { $0.until > now }.map { key($0.deployment, $0.askId) })
    var shown: [Ask] = []
    var snoozed: [Ask] = []
    for ask in waiting {
      if running.contains(key(ask.deployment, ask.askId)) {
        snoozed.append(ask)
      } else {
        shown.append(ask)
      }
    }
    return (shown, snoozed)
  }

  /// The running snoozes of the given (snoozed) requests: what Siri counts and takes the next return time
  /// from, so that it agrees with the list.
  static func running(for snoozed: [Ask], in entries: [SnoozeEntry], now: Date) -> [SnoozeEntry] {
    let keys = Set(snoozed.map { key($0.deployment, $0.askId) })
    return entries.filter { $0.until > now && keys.contains(key($0.deployment, $0.askId)) }
  }

  /// Whether a snooze is running on the request (a re-delivered push for it is shown quietly or not at all).
  static func holds(_ entries: [SnoozeEntry], askId: String, deployment: String, now: Date) -> Bool {
    entries.contains { $0.until > now && key($0.deployment, $0.askId) == key(deployment, askId) }
  }

  /// Entries still worth keeping. One that ended is dropped; one whose request has left Waiting is dropped and
  /// its id goes in `cancel`, so its scheduled reminder is withdrawn.
  static func pruned(
    _ entries: [SnoozeEntry], records: WaitingRecords, now: Date
  ) -> (kept: [SnoozeEntry], cancel: [String]) {
    var kept: [SnoozeEntry] = []
    var cancel: [String] = []
    for entry in entries where entry.until > now {
      let gone = WaitingRule.isGone(
        askId: entry.askId, deployment: entry.deployment, sentAt: entry.sentAt, records: records,
        now: now)
      if gone {
        cancel.append(entry.askId)
      } else {
        kept.append(entry)
      }
    }
    return (kept, cancel)
  }

  private static func key(_ deployment: String, _ askId: String) -> String {
    ClosedKey.key(deployment: deployment, askId: askId)
  }
}
