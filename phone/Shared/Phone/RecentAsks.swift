// The one fetch of recent requests, and the recent and latest ask caches.
import CloudKit
import Foundation

/// The one fetch of recent requests that Waiting, the card and Siri all read (`CloudAsks.recent`), so the
/// badge, the card and "what does bosun need" count the same set. Logs a fetch that hit its cap or fell
/// back to the unfiltered query, or whose read of the Answers failed, came late or hit its cap. The caller checks
/// there is a container (the widget and demo mode have none).
enum RecentAsks {
  /// `answersGrace`: nil for the app's own Waiting load (the Answers awaited in full), a short wait (0.3 s) for
  /// every time-limited caller (the card, Siri), so the Answers never cost them the asks (`CloudAsks.recent`).
  static func fetch(_ db: CKDatabase, source: String, answersGrace: TimeInterval?) async throws -> [Ask] {
    let recent = try await CloudAsks.recent(db, now: Date(), answersGrace: answersGrace)
    if recent.capped || recent.fallback != nil || recent.answersNote != nil {
      let detail = [
        "kept=\(recent.asks.count)", "capped=\(recent.capped)", "cap=\(CloudAsks.recentCap)",
        "path=\(recent.fallback == nil ? "filtered" : "fallback")", recent.fallback, recent.answersNote,
      ]
      Recorder.note("asks-fetch", detail.compactMap { $0 }.joined(separator: " "), source: source)
    }
    adopt(recent.answers, fetched: recent.asks, source: source)
    RecentAsksCache.save(recent.asks)
    return recent.asks
  }

  /// Answers given on any device signed in to this Apple ID (an older build, another phone) count as answered
  /// here too, for the requests this fetch found that this phone has not finished (neither in AnsweredAsks nor
  /// in History). Each goes into AnsweredAsks (one write), so every reader of the waiting set (the app's list,
  /// the card, Siri) drops its request with no change to `WaitingRule`; into History, with the answer's own time
  /// and via, so it leaves Waiting with a trace; and its delivered notifications are removed, as
  /// `Recorder.answer` does. One `answers-adopted` note when any were adopted.
  private static func adopt(_ cloud: [String: Answer], fetched: [Ask], source: String) {
    let done = AnsweredAsks.ids().union(HistoryStore.load().map(\.askId))
    let adopted = AnswerAdoption.toAdopt(cloud: cloud, fetched: fetched, done: done)
    guard !adopted.isEmpty else { return }
    AnsweredAsks.add(adopted.map { AnsweredAsks.Entry(askId: $0.ask.askId, text: $0.answer.text) })
    for adoption in adopted {
      HistoryStore.add(AnswerAdoption.historyEntry(adoption.ask, adoption.answer))
      let askId = adoption.ask.askId
      Task { await DeliveredNotifications.remove(askId: askId) }
    }
    Recorder.note("answers-adopted", "count=\(adopted.count)", source: source)
  }
}

/// The last successful `RecentAsks.fetch` (every request in the window, before the Waiting rule), so the card's
/// Next and its count have the waiting list at hand without the network (`CardControl.knownAsks`): a card
/// button runs with seconds to spare. Written whole on every success, an empty one too.
enum RecentAsksCache {
  static func save(_ asks: [Ask]) {
    if let data = try? JSONLines.encoder().encode(asks) {
      try? data.write(to: GroupFiles.recentAsks, options: [.atomic])
    }
  }

  static func load() -> [Ask] {
    (try? Data(contentsOf: GroupFiles.recentAsks)).flatMap {
      try? JSONLines.decoder().decode([Ask].self, from: $0)
    }
      ?? []
  }
}

enum LatestAsk {
  /// Keeps whichever ask is newer: a lagging CKQuery must not replace the one the
  /// extension just cached from a push.
  static func save(_ ask: Ask) {
    guard PendingPick.newer(load(), ask) == ask else { return }
    if let data = try? JSONLines.encoder().encode(ask) {
      try? data.write(to: GroupFiles.latestAsk, options: [.atomic])
    }
  }

  static func load() -> Ask? {
    (try? Data(contentsOf: GroupFiles.latestAsk)).flatMap {
      try? JSONLines.decoder().decode(Ask.self, from: $0)
    }
  }
}
