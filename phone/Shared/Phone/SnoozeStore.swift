// The requests this phone set aside (App Group snoozes.json), and the "Back" notice each has scheduled.
// Snooze is kept on the phone only: a snoozed request leaves the list, the badge, the card and Siri until its
// time, but can still be answered. The rules are `SnoozeRule`; this file is the file, the notices and the
// one place that changes them.
import Foundation
import UserNotifications

enum SnoozeStore {
  private static let queue = DispatchQueue(label: "bosun.snoozes")

  static func load() -> [SnoozeEntry] {
    queue.sync { read() }
  }

  static func save(_ entries: [SnoozeEntry]) {
    queue.sync { write(entries) }
  }

  /// Reads, changes and writes under one hold of the queue, so two changes in this process do not lose each
  /// other's; the file is written only when the change made a difference.
  static func update(_ change: ([SnoozeEntry]) -> [SnoozeEntry]) {
    queue.sync {
      let before = read()
      let after = change(before)
      if after != before { write(after) }
    }
  }

  private static func read() -> [SnoozeEntry] {
    (try? Data(contentsOf: GroupFiles.snoozes)).flatMap {
      try? JSONDecoder().decode([SnoozeEntry].self, from: $0)
    } ?? []
  }

  private static func write(_ entries: [SnoozeEntry]) {
    if let data = try? JSONEncoder().encode(entries) {
      try? data.write(to: GroupFiles.snoozes, options: [.atomic])
    }
  }
}

/// The local notification that says a snoozed request is back: "Back: <title>", the window as its body, passive
/// and silent, with no actions (a tap opens the app). One per request, identified by the request's id.
enum BackNotice {
  static func identifier(askId: String) -> String { "back-\(askId)" }

  static func schedule(_ entry: SnoozeEntry, title: String, window: String) async {
    let content = UNMutableNotificationContent()
    content.title = "Back: \(title)"
    content.body = window
    content.sound = nil
    content.interruptionLevel = .passive
    content.userInfo = [
      "askId": entry.askId, "deployment": entry.deployment, "window": window, "askTitle": title,
    ]
    let seconds = max(entry.until.timeIntervalSinceNow, 1)
    let request = UNNotificationRequest(
      identifier: identifier(askId: entry.askId), content: content,
      trigger: UNTimeIntervalNotificationTrigger(timeInterval: seconds, repeats: false))
    try? await UNUserNotificationCenter.current().add(request)
  }

  /// Withdraws the notices not yet delivered; a delivered one goes with `DeliveredNotifications.remove`.
  static func cancel(_ askIds: [String]) {
    guard !askIds.isEmpty else { return }
    UNUserNotificationCenter.current().removePendingNotificationRequests(
      withIdentifiers: askIds.map { identifier(askId: $0) })
  }
}

enum Snoozes {
  /// The store write of a snooze, synchronous: sets `ask` aside until `until` (a snooze of the same request is
  /// replaced). Nil, and nothing written, when `until` is not after `now` or not before the request expires.
  /// The notices are `announce`, which the caller does after the screen has moved on.
  static func set(_ ask: Ask, until: Date, now: Date = Date()) -> SnoozeEntry? {
    guard SnoozeRule.valid(until: until, now: now, sentAt: ask.sentAt) else { return nil }
    let entry = SnoozeEntry(askId: ask.askId, deployment: ask.deployment, sentAt: ask.sentAt, until: until)
    SnoozeStore.update { entries in
      entries.filter { !($0.askId == entry.askId && $0.deployment == entry.deployment) } + [entry]
    }
    return entry
  }

  /// The notice work of a snooze: the request's delivered notifications go and its Back notice is scheduled.
  static func announce(_ entry: SnoozeEntry, for ask: Ask) async {
    await DeliveredNotifications.remove(askId: ask.askId)
    await BackNotice.schedule(entry, title: ask.title, window: ask.window)
  }

  /// Ends a snooze at once, in the store: the request is shown again. Its Back notice is `withdraw`n after.
  static func clear(askId: String) {
    SnoozeStore.update { $0.filter { $0.askId != askId } }
  }

  /// Withdraws the Back notice of a snooze that ended early.
  static func withdraw(askId: String) {
    BackNotice.cancel([askId])
  }

  /// Whether a snooze is running on the request now.
  static func holds(askId: String, deployment: String, now: Date = Date()) -> Bool {
    SnoozeRule.holds(current(now: now), askId: askId, deployment: deployment, now: now)
  }

  /// The snoozes still running. Ones that ended are dropped, and ones whose request has left Waiting (answered,
  /// dismissed, closed by its Mac, expired) too, with their notices withdrawn.
  static func current(now: Date = Date()) -> [SnoozeEntry] {
    let records = WaitingSet.records()
    var kept: [SnoozeEntry] = []
    var cancel: [String] = []
    SnoozeStore.update { entries in
      let result = SnoozeRule.pruned(entries, records: records, now: now)
      kept = result.kept
      cancel = result.cancel
      return result.kept
    }
    BackNotice.cancel(cancel)
    return kept
  }
}
