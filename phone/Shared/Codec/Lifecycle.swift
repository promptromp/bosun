import Foundation

/// How a request ended. Encodes as `{"kind": ..., fields}`.
enum Outcome: Codable, Equatable, Sendable {
  case answered(text: String, via: String)
  case dismissed
  case closedOnMac(deployment: String)
  case expired

  private enum Key: String, CodingKey { case kind, text, via, deployment }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: Key.self)
    switch try container.decode(String.self, forKey: .kind) {
    case "answered":
      self = .answered(
        text: try container.decode(String.self, forKey: .text),
        via: try container.decode(String.self, forKey: .via))
    case "dismissed": self = .dismissed
    case "closedOnMac":
      self = .closedOnMac(deployment: try container.decode(String.self, forKey: .deployment))
    case "expired": self = .expired
    case let other:
      throw DecodingError.dataCorruptedError(
        forKey: .kind, in: container, debugDescription: "unknown outcome \(other)")
    }
  }

  func encode(to encoder: Encoder) throws {
    var container = encoder.container(keyedBy: Key.self)
    switch self {
    case .answered(let text, let via):
      try container.encode("answered", forKey: .kind)
      try container.encode(text, forKey: .text)
      try container.encode(via, forKey: .via)
    case .dismissed: try container.encode("dismissed", forKey: .kind)
    case .closedOnMac(let deployment):
      try container.encode("closedOnMac", forKey: .kind)
      try container.encode(deployment, forKey: .deployment)
    case .expired: try container.encode("expired", forKey: .kind)
    }
  }
}

extension Outcome {
  var isAnswered: Bool {
    if case .answered = self { return true }
    return false
  }
}

struct HistoryEntry: Codable, Equatable, Sendable {
  var askId: String
  var deployment: String
  var window: String
  var title: String
  var at: Date
  var outcome: Outcome
}

/// Which Mac closed which request, as `ClosedAsksStore` keeps it: key "<Mac>|<askId>", value the Mac. A Mac
/// closes only its own requests, so the key names both. (An older file, keyed by the request id alone,
/// matches no key and reads as empty.)
enum ClosedKey {
  static func key(deployment: String, askId: String) -> String { "\(Deployment.clean(deployment))|\(askId)" }
}

/// The line at the top of Waiting: how many requests, and across how many Macs when there is more than one.
enum WaitingCount {
  /// "1 request", "3 requests", "12 requests · 2 Macs"; nil when nothing is waiting.
  static func text(requests: Int, macs: Int) -> String? {
    guard requests > 0 else { return nil }
    let requestsText = "\(requests) request\(requests == 1 ? "" : "s")"
    return macs >= 2 ? "\(requestsText) \u{00B7} \(macs) Macs" : requestsText
  }

  /// The Waiting screen's headline: "4 need you · 3 working", "Nothing needs you · 1 snoozed · 2 working".
  /// "working" is left out when nil or 0; "snoozed" shows only when nothing needs you.
  static func headline(needYou: Int, working: Int?, snoozed: Int) -> String {
    var parts: [String] = []
    if needYou > 0 {
      parts.append(needYou == 1 ? "1 needs you" : "\(needYou) need you")
    } else {
      parts.append("Nothing needs you")
      if snoozed > 0 { parts.append("\(snoozed) snoozed") }
    }
    if let working, working > 0 { parts.append("\(working) working") }
    return parts.joined(separator: " \u{00B7} ")
  }
}

/// What says a request has left Waiting, besides its age: the phone's History, the ids answered on this
/// phone (AnsweredAsks, which may predate History) and the Macs' closed lists (ClosedKey -> the Mac).
struct WaitingRecords: Sendable {
  var history: [HistoryEntry]
  var answered: Set<String>
  var closed: [String: String]
}

enum WaitingRule {
  static let maxAge: TimeInterval = 86_400

  /// How far back every reader of Waiting fetches requests (the app, the card, Siri): an hour past
  /// `maxAge`, so a request just past 24 hours is still fetched once and filed in History as expired.
  static let fetchWindow: TimeInterval = maxAge + 3600

  /// Requests sent after this are fetched.
  static func fetchCutoff(now: Date) -> Date { now.addingTimeInterval(-fetchWindow) }

  /// True when the request has left Waiting: in History (answered, dismissed, ...), answered on this
  /// phone (`records.answered`, the ids AnsweredAsks keeps, which may predate History), closed by its Mac, or
  /// older than a day. The pure counterpart of one `split` step, for a single request.
  static func isGone(
    askId: String, deployment: String, sentAt: Date, records: WaitingRecords, now: Date
  ) -> Bool {
    records.history.contains { $0.askId == askId } || records.answered.contains(askId)
      || records.closed[ClosedKey.key(deployment: deployment, askId: askId)] != nil
      || now.timeIntervalSince(sentAt) > maxAge
  }

  /// Requests still waiting (newest first), and the History entries to add for
  /// requests that just expired or were closed by their Mac. One answered on this phone (`records.answered`)
  /// is done whether or not History has it, and gets no entry here.
  static func split(
    asks: [Ask], records: WaitingRecords, historyStartedAt: Date, now: Date
  ) -> (waiting: [Ask], add: [HistoryEntry]) {
    let done = Set(records.history.map(\.askId)).union(records.answered)
    var waiting: [Ask] = []
    var add: [HistoryEntry] = []
    for ask in asks.sorted(by: { $0.sentAt > $1.sentAt }) where !done.contains(ask.askId) {
      if let deployment = records.closed[ClosedKey.key(deployment: ask.deployment, askId: ask.askId)] {
        add.append(entry(ask, at: now, .closedOnMac(deployment: deployment)))
      } else if now.timeIntervalSince(ask.sentAt) > maxAge {
        // Before History began these are leftovers (test requests): drop without a trace.
        if ask.sentAt >= historyStartedAt {
          add.append(entry(ask, at: ask.sentAt.addingTimeInterval(maxAge), .expired))
        }
      } else {
        waiting.append(ask)
      }
    }
    return (waiting, add)
  }

  /// Waiting grouped by Mac name: Macs ordered by their newest request, newest first inside.
  static func groups(_ waiting: [Ask]) -> [(deployment: String, asks: [Ask])] {
    let sorted = waiting.sorted { $0.sentAt > $1.sentAt }
    var order: [String] = []
    var byMac: [String: [Ask]] = [:]
    for ask in sorted {
      if byMac[ask.deployment] == nil { order.append(ask.deployment) }
      byMac[ask.deployment, default: []].append(ask)
    }
    return order.map { (deployment: $0, asks: byMac[$0] ?? []) }
  }

  private static func entry(_ ask: Ask, at: Date, _ outcome: Outcome) -> HistoryEntry {
    HistoryEntry(
      askId: ask.askId, deployment: ask.deployment, window: ask.window, title: ask.title,
      at: at, outcome: outcome)
  }
}

enum HistoryRule {
  static let maxAge: TimeInterval = 30 * 86_400
  static let maxEntries = 500

  /// Adds an entry unless the request already has one (the first outcome wins), then trims.
  static func adding(_ entry: HistoryEntry, to list: [HistoryEntry], now: Date) -> [HistoryEntry] {
    guard !list.contains(where: { $0.askId == entry.askId }) else { return trimmed(list, now: now) }
    return trimmed(list + [entry], now: now)
  }

  static func trimmed(_ list: [HistoryEntry], now: Date) -> [HistoryEntry] {  // newest first
    let kept = list.filter { now.timeIntervalSince($0.at) <= maxAge }.sorted { $0.at > $1.at }
    return Array(kept.prefix(maxEntries))
  }

  static func byDay(_ list: [HistoryEntry], calendar: Calendar) -> [(day: Date, entries: [HistoryEntry])] {
    let grouped = Dictionary(grouping: list) { calendar.startOfDay(for: $0.at) }
    return grouped.keys.sorted(by: >).map { day in
      (day: day, entries: (grouped[day] ?? []).sorted { $0.at > $1.at })
    }
  }
}

enum ViaLabel {
  static func text(_ via: String) -> String {
    if via.hasPrefix("action-") { return "notification" }
    if via.hasPrefix("live-") { return "card" }
    if via == "in-app-voice" { return "voice" }
    if via.hasPrefix("shortcut-") || via == "siri-reply" { return "Siri" }
    return "the app"
  }
}
