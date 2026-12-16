import Foundation

/// How a request ended. Encodes as `{"kind": ..., fields}`.
enum Outcome: Codable, Equatable, Sendable {
  case answered(text: String, via: String)
  case dismissed
  case closedOnMac(deployment: String)
  case expired
  /// History's own source found the request past its day with no outcome on this phone: answered at its Mac,
  /// closed or expired there, which the phone can no longer tell (the Macs' closed lists keep a day).
  case ended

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
    case "ended": self = .ended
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
    case .ended: try container.encode("ended", forKey: .kind)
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
  /// "" when the entry has none (the field is optional in the file).
  var window: String
  var title: String
  var at: Date
  var outcome: Outcome
  /// The request's text, kept so that its page still shows it once the request is past Waiting's fetch (D3).
  var body: String?
  /// The project the request's window belongs to (D3; none before the Mac sends it: History's "Other").
  var project: String?
  /// The agent the window runs (claude, codex, agy), when the Mac says.
  var agent: String?
}

extension HistoryEntry {
  private enum CodingKeys: String, CodingKey {
    case askId, deployment, window, title, at, outcome, body, project, agent
  }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    askId = try container.decode(String.self, forKey: .askId)
    deployment = try container.decodeIfPresent(String.self, forKey: .deployment) ?? Deployment.fallback
    window = try container.decodeIfPresent(String.self, forKey: .window) ?? ""
    title = try container.decodeIfPresent(String.self, forKey: .title) ?? ""
    at = try container.decode(Date.self, forKey: .at)
    outcome = try container.decode(Outcome.self, forKey: .outcome)
    body = try container.decodeIfPresent(String.self, forKey: .body)
    project = try container.decodeIfPresent(String.self, forKey: .project)
    agent = try container.decodeIfPresent(String.self, forKey: .agent)
  }
}

/// A list decoded one element at a time: an element that does not decode (an outcome this build does not know, a
/// field missing) is left out, never the whole list with it.
struct LenientList<Element: Decodable>: Decodable {
  var elements: [Element]

  init(from decoder: Decoder) throws {
    var container = try decoder.unkeyedContainer()
    var kept: [Element] = []
    while !container.isAtEnd {
      if let element = try? container.decode(Element.self) {
        kept.append(element)
      } else if (try? container.decode(Skipped.self)) == nil {
        break
      }
    }
    elements = kept
  }

  /// Decodes from any value, to step past one that did not decode.
  private struct Skipped: Decodable {
    init(from decoder: Decoder) throws {}
  }
}

/// Which Mac closed which request, as `ClosedAsksStore` keeps it: key "<Mac>|<askId>", value the Mac. A Mac
/// closes only its own requests, so the key names both. (An older file, keyed by the request id alone,
/// matches no key and reads as empty.)
enum ClosedKey {
  static func key(deployment: String, askId: String) -> String { "\(Deployment.clean(deployment))|\(askId)" }
}

/// The line at the top of Waiting.
enum WaitingCount {
  /// The Waiting screen's headline: "4 need you · 3 working", "Nothing needs you · 1 snoozed · 2 working".
  /// "working" is left out when nil or 0; "snoozed" shows only when nothing needs you. With `failed` (the
  /// requests could not be read) and none waiting, "Nothing needs you" is not said, as it may be untrue: the
  /// remaining parts are the headline, or "Not up to date" when nothing remains.
  static func headline(needYou: Int, working: Int?, snoozed: Int, failed: Bool = false) -> String {
    var parts: [String] = []
    if needYou > 0 {
      parts.append(needYou == 1 ? "1 needs you" : "\(needYou) need you")
    } else {
      if !failed { parts.append("Nothing needs you") }
      if snoozed > 0 { parts.append("\(snoozed) snoozed") }
    }
    if let working, working > 0 { parts.append("\(working) working") }
    return parts.isEmpty ? "Not up to date" : parts.joined(separator: " \u{00B7} ")
  }
}

/// What says a request has left Waiting, besides its age: the phone's History, the ids answered on this
/// phone (AnsweredAsks, which may predate History) and the Macs' closed lists (ClosedKey -> the Mac); and what
/// brings one back: the Macs' missed answers (ClosedKey -> the relay's word, `MacRows.missedMap`), and this phone's
/// answers still in its outbox (ask id -> the answer's words, `Outbox.unsentAnswers`).
struct WaitingRecords: Sendable {
  var history: [HistoryEntry]
  var answered: Set<String>
  var closed: [String: String]
  var missed: [String: String] = [:]
  var unsent: [String: String] = [:]
  /// What the unsent requests say beside "Not sent yet": a Send now under way, or the last failed save.
  var unsentTry: UnsentTry?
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
  /// older than a day; never while its answer missed (`miss`) or is unsent (`unsent`). The pure counterpart of
  /// one `split` step, for a single request.
  static func isGone(
    askId: String, deployment: String, sentAt: Date, records: WaitingRecords, now: Date
  ) -> Bool {
    let missed = miss(askId: askId, deployment: deployment, sentAt: sentAt, records: records, now: now)
    let notSent = unsent(askId: askId, deployment: deployment, sentAt: sentAt, records: records, now: now)
    if missed != nil || notSent != nil { return false }
    return records.history.contains { $0.askId == askId } || records.answered.contains(askId)
      || records.closed[ClosedKey.key(deployment: deployment, askId: askId)] != nil
      || now.timeIntervalSince(sentAt) > maxAge
  }

  /// Requests still waiting (newest first), and the History entries to add for
  /// requests that just expired or were closed by their Mac. One answered on this phone (`records.answered`)
  /// is done whether or not History has it, and gets no entry here, unless that answer is still unsent (`unsent`):
  /// then it stays, with `Ask.unsent` set.
  static func split(
    asks: [Ask], records: WaitingRecords, historyStartedAt: Date, now: Date
  ) -> (waiting: [Ask], add: [HistoryEntry]) {
    let done = Set(records.history.map(\.askId)).union(records.answered)
    var waiting: [Ask] = []
    var add: [HistoryEntry] = []
    for ask in asks.sorted(by: { $0.sentAt > $1.sentAt }) {
      let missed = miss(
        askId: ask.askId, deployment: ask.deployment, sentAt: ask.sentAt, records: records, now: now)
      if let missed {
        var back = ask
        back.missed = missed
        waiting.append(back)
        continue
      }
      let notSent = unsent(
        askId: ask.askId, deployment: ask.deployment, sentAt: ask.sentAt, records: records, now: now)
      if let text = notSent {
        var kept = ask
        kept.unsent = text
        kept.unsentTry = records.unsentTry
        waiting.append(kept)
        continue
      }
      guard !done.contains(ask.askId) else { continue }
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

  /// The relay's word for a request whose phone answer missed, while it still waits at its Mac: listed in its Mac's
  /// `missed`, not closed there, not past a day, and not dismissed or filed otherwise on this phone (an answer in
  /// History is what missed). Such a request is waiting again, at the Mac, whoever answered it: the relay types no
  /// other answer to it.
  static func miss(
    askId: String, deployment: String, sentAt: Date, records: WaitingRecords, now: Date
  ) -> String? {
    let key = ClosedKey.key(deployment: deployment, askId: askId)
    guard let missed = records.missed[key], records.closed[key] == nil,
      now.timeIntervalSince(sentAt) <= maxAge
    else { return nil }
    let filed = records.history.first { $0.askId == askId }?.outcome
    return filed == nil || filed?.isAnswered == true ? missed : nil
  }

  /// The words of this phone's answer to a request while that answer is still in the outbox, not yet saved to iCloud:
  /// the request stays in Waiting, saying so, until it is sent (task:2026-12-12/mnqp5c). Its Mac closing it, or a day
  /// passing, still takes it out: an answer that can never be sent pins nothing.
  static func unsent(
    askId: String, deployment: String, sentAt: Date, records: WaitingRecords, now: Date
  ) -> String? {
    guard let text = records.unsent[askId],
      records.closed[ClosedKey.key(deployment: deployment, askId: askId)] == nil,
      now.timeIntervalSince(sentAt) <= maxAge
    else { return nil }
    // Filed otherwise first (dismissed, ...): that outcome stands.
    let filed = records.history.first { $0.askId == askId }?.outcome
    return filed == nil || filed?.isAnswered == true ? text : nil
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
