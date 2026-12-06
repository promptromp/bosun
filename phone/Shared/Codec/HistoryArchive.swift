// History's own store (docs/design/projects.md, D3): what History shows, a year and 5,000 entries with their text,
// apart from the small lifecycle file (`HistoryFile`) that Waiting and the extensions read, so that neither the
// card's seconds nor Waiting ever pays for it. Only the app writes it. On a URL it is given (Foundation only, so the
// tests can use a temp folder), with `HistoryFile`'s rules: only an absent file is created, an unreadable one is
// never written over, one that does not decode is moved aside, and one entry this build cannot read is left out.
import Foundation

/// How much History keeps: a year and 5,000 entries (the projects plan's decision 12).
enum HistoryKeep {
  static let maxAge: TimeInterval = 365 * 86_400
  static let maxEntries = 5_000

  /// `incoming` into `kept`, newest first, within the bounds. A request once: an outcome this phone saw beats one
  /// found later with none (`.ended`), else the first stays; the text, project and agent a copy lacks come from the
  /// other.
  static func merged(_ kept: [HistoryEntry], _ incoming: [HistoryEntry], now: Date) -> [HistoryEntry] {
    var byId: [String: HistoryEntry] = [:]
    var order: [String] = []
    for entry in kept + incoming {
      guard let earlier = byId[entry.askId] else {
        byId[entry.askId] = entry
        order.append(entry.askId)
        continue
      }
      byId[entry.askId] = joined(earlier, entry)
    }
    let all = order.compactMap { byId[$0] }
      .filter { now.timeIntervalSince($0.at) <= maxAge }
      .sorted { $0.at > $1.at }
    return Array(all.prefix(maxEntries))
  }

  private static func joined(_ earlier: HistoryEntry, _ later: HistoryEntry) -> HistoryEntry {
    var entry = earlier
    if earlier.outcome == .ended, later.outcome != .ended {
      entry.outcome = later.outcome
      entry.at = later.at
    }
    if entry.title.isEmpty { entry.title = later.title }
    if entry.window.isEmpty { entry.window = later.window }
    entry.body = entry.body ?? later.body
    entry.project = entry.project ?? later.project
    entry.agent = entry.agent ?? later.agent
    return entry
  }

  /// The lifecycle file's entries as History keeps them: with the request's text while the request is at hand.
  static func withText(_ entries: [HistoryEntry], asks: [Ask]) -> [HistoryEntry] {
    let byId = Dictionary(asks.map { ($0.askId, $0) }, uniquingKeysWith: { first, _ in first })
    return entries.map { entry in
      var kept = entry
      if kept.body == nil, let ask = byId[entry.askId], !ask.body.isEmpty { kept.body = ask.body }
      return kept
    }
  }
}

enum HistoryArchive {
  struct Stored: Codable, Equatable, Sendable {
    static let currentVersion = 1

    var version = Stored.currentVersion
    var entries: [HistoryEntry] = []
    /// What of the Ask records has been read (`HistoryCoverage`).
    var coverage = HistoryCoverage()
  }

  enum ReadResult: Equatable, Sendable {
    case absent
    case unreadable
    case corrupt
    case ok(Stored)
  }

  static func load(at url: URL) -> ReadResult {
    guard FileManager.default.fileExists(atPath: url.path) else { return .absent }
    guard let data = try? Data(contentsOf: url) else { return .unreadable }
    guard let stored = try? JSONLines.decoder().decode(Stored.self, from: data) else { return .corrupt }
    return .ok(stored)
  }

  /// Where a file that fails to decode is kept (replacing an earlier one).
  static func corruptURL(for url: URL) -> URL {
    url.deletingLastPathComponent().appendingPathComponent("history-archive.corrupt.json")
  }

  /// The stored History, empty when absent and starting over (the old file kept aside) when corrupt. nil when it is
  /// unreadable: nothing is written then.
  static func resolve(at url: URL) -> Stored? {
    switch load(at: url) {
    case .ok(let stored): return stored
    case .unreadable: return nil
    case .absent: return Stored()
    case .corrupt:
      let aside = corruptURL(for: url)
      try? FileManager.default.removeItem(at: aside)
      try? FileManager.default.moveItem(at: url, to: aside)
      return Stored()
    }
  }

  /// `entries` merged in (`HistoryKeep.merged`) and, when given, the coverage set.
  static func merging(
    _ stored: Stored, adding entries: [HistoryEntry], coverage: HistoryCoverage? = nil, now: Date
  ) -> Stored {
    var next = stored
    next.entries = HistoryKeep.merged(stored.entries, entries, now: now)
    if let coverage { next.coverage = coverage }
    return next
  }

  static func write(_ stored: Stored, to url: URL) {
    if let data = try? JSONLines.encoder().encode(stored) {
      try? data.write(to: url, options: [.atomic])
    }
  }
}

extension HistoryArchive.Stored {
  private enum CodingKeys: String, CodingKey { case version, entries, coverage }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    version = try container.decodeIfPresent(Int.self, forKey: .version) ?? 1
    entries = try container.decodeIfPresent(LenientList<HistoryEntry>.self, forKey: .entries)?.elements ?? []
    coverage = (try? container.decodeIfPresent(HistoryCoverage.self, forKey: .coverage)) ?? HistoryCoverage()
  }
}
