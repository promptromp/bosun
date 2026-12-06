// History's own source (D3): its store, and the pages of Ask records it reads, from iCloud or the demo's list.
import CloudKit
import Foundation

/// History's store (`HistoryArchive`), read once and kept in memory: only the app writes it, from the main actor.
/// An unreadable file is never written over: History then shows what it gathers in this launch only.
@MainActor
final class HistoryShelf {
  private let url: URL
  private var stored: HistoryArchive.Stored?
  private var writable = true

  init(url: URL) { self.url = url }

  var entries: [HistoryEntry] { current().entries }
  var coverage: HistoryCoverage { current().coverage }

  /// Merges `entries` in and, when given, sets the coverage; writes the file only on a change. The entries after.
  @discardableResult
  func update(adding entries: [HistoryEntry], coverage: HistoryCoverage? = nil) -> [HistoryEntry] {
    let before = current()
    let after = HistoryArchive.merging(before, adding: entries, coverage: coverage, now: Date())
    stored = after
    if after != before, writable { HistoryArchive.write(after, to: url) }
    return after.entries
  }

  private func current() -> HistoryArchive.Stored {
    if let stored { return stored }
    let resolved = HistoryArchive.resolve(at: url)
    writable = resolved != nil
    let loaded = resolved ?? HistoryArchive.Stored()
    stored = loaded
    return loaded
  }
}

/// The Ask records of both zones, newest first, 200 a page per zone, with the query Production already serves for
/// Waiting's fallback (unfiltered, sorted by `sentAt`). A missing Asks zone reads as read to its end.
actor CloudHistoryPages: HistoryPages {
  private enum Zone: CaseIterable { case asks, plain }
  private enum Position {
    case top
    case cursor(CKQueryOperation.Cursor)
    case done
  }

  private let db: CKDatabase
  private var positions: [Zone: Position] = [.asks: .top, .plain: .top]
  /// The oldest `sentAt` read in each zone.
  private var depth: [Zone: Date] = [:]

  init(db: CKDatabase) { self.db = db }

  func next() async throws -> HistoryPage {
    var asks: [Ask] = []
    for zone in Zone.allCases { asks += try await read(zone) }
    let open = Zone.allCases.filter { zone in
      if case .done = positions[zone] { return false }
      return true
    }
    // Every zone is read down to the shallowest depth of those still open (none while one has read nothing);
    // all read: to the beginning.
    let depths = open.compactMap { depth[$0] }
    let through = open.isEmpty ? Date.distantPast : depths.count == open.count ? depths.max() : nil
    return HistoryPage(asks: asks.sorted { $0.sentAt > $1.sentAt }, through: through, more: !open.isEmpty)
  }

  private func read(_ zone: Zone) async throws -> [Ask] {
    let zoneID = zone == .asks ? AsksZone.id : nil
    let found: (matchResults: [(CKRecord.ID, Result<CKRecord, Error>)], queryCursor: CKQueryOperation.Cursor?)
    do {
      switch positions[zone] ?? .done {
      case .done: return []
      case .top:
        found = try await db.records(matching: CloudAsks.newestFirst(), inZoneWith: zoneID, resultsLimit: 200)
      case .cursor(let cursor):
        found = try await db.records(continuingMatchFrom: cursor, resultsLimit: 200)
      }
    } catch let ckError as CKError where ckError.code == .zoneNotFound && zone == .asks {
      positions[zone] = .done
      return []
    }
    let asks = found.matchResults.compactMap { try? $0.1.get() }.compactMap(RecordCodec.ask)
    positions[zone] = found.queryCursor.map(Position.cursor) ?? .done
    if let oldest = asks.map(\.sentAt).min() { depth[zone] = min(depth[zone] ?? oldest, oldest) }
    return asks
  }
}

/// The demo's older requests, in pages of the list it is given (newest first), for the UI tests.
actor DemoHistoryPages: HistoryPages {
  private let pages: [[Ask]]
  private var index = 0

  init(pages: [[Ask]]) { self.pages = pages }

  func next() async throws -> HistoryPage {
    guard index < pages.count else { return HistoryPage(asks: [], through: .distantPast, more: false) }
    let page = pages[index]
    index += 1
    let more = index < pages.count
    return HistoryPage(asks: page, through: more ? page.map(\.sentAt).min() : .distantPast, more: more)
  }
}
