// History's own source (D3): the Ask records read newest first, a page at a time, beyond the day Waiting needs.
// Pure over `HistoryPages` (the app's reads iCloud, the demo's its own list, the tests' a fake).
import Foundation

/// What of the Ask records History has read, by `sentAt`: every record from `oldest` to `newest`, with no gap, and
/// `atEnd` once nothing older is left to read (none, or older than `HistoryKeep.maxAge`). Empty: nothing read yet.
struct HistoryCoverage: Codable, Equatable, Sendable {
  var newest: Date?
  var oldest: Date?
  var atEnd = false
}

/// One page of both zones' records: `asks` newest first, and `through`, the `sentAt` down to which every zone has
/// been read (a zone that read further is not yet complete above it; nil: nothing). `more`: a zone has more.
struct HistoryPage: Sendable {
  var asks: [Ask]
  var through: Date?
  var more: Bool
}

/// The pages of one read from the newest record down. Each read starts at the top.
protocol HistoryPages: Sendable {
  func next() async throws -> HistoryPage
}

/// One read from the top, as its pages come: the newest record it filed (past a day) and how far down it has read.
struct HistoryScan: Equatable, Sendable {
  private(set) var top: Date?
  private(set) var bottom: Date?
  private(set) var ended = false
  private(set) var pages = 0

  mutating func add(_ page: HistoryPage, now: Date) {
    pages += 1
    if let newest = page.asks.filter({ HistoryRead.isPastWaiting($0, now: now) }).map(\.sentAt).max() {
      top = max(top ?? newest, newest)
    }
    if let through = page.through { bottom = min(bottom ?? through, through) }
    if !page.more { ended = true }
  }

  /// The coverage once this read joins what was read before (it reached it, or nothing was read before), else as it
  /// was: a read that has not yet come down to the covered stretch leaves a gap, so it adds nothing yet.
  func covering(_ before: HistoryCoverage, now: Date) -> HistoryCoverage {
    let floor = now.addingTimeInterval(-HistoryKeep.maxAge)
    guard let bottom = ended ? Date.distantPast : bottom else { return before }
    guard let newest = before.newest, let oldest = before.oldest else {
      return HistoryCoverage(
        newest: top, oldest: ended ? floor : bottom, atEnd: ended || bottom <= floor)
    }
    guard bottom <= newest else { return before }
    return HistoryCoverage(
      newest: max(top ?? newest, newest), oldest: min(ended ? floor : bottom, oldest),
      atEnd: before.atEnd || ended || bottom <= floor)
  }

  /// A refresh has read enough: down to what was covered, a page when nothing was, or to the end.
  func caughtUp(_ coverage: HistoryCoverage) -> Bool {
    if ended { return true }
    guard let bottom else { return false }
    guard let newest = coverage.newest else { return true }
    return bottom <= newest
  }

  /// Older has read one stretch it had not: below the covered oldest, or to the end.
  func reachedOlder(_ coverage: HistoryCoverage) -> Bool {
    if ended { return true }
    guard let bottom else { return false }
    guard let oldest = coverage.oldest else { return true }
    return bottom < oldest
  }
}

enum HistoryRead {
  enum Goal: Sendable {
    /// Down to what was read before: what is new since.
    case catchUp
    /// One stretch below what was read.
    case older
  }

  struct Result: Sendable {
    var coverage: HistoryCoverage
    var add: [HistoryEntry]
    /// Why it stopped short (a read failed), for the log; nil when it read what it set out to.
    var failure: String?
  }

  /// At most this many pages in one call (200 records each, per zone).
  static let maxPages = 10

  /// True once the request has left Waiting by its age: only those are filed, so History never holds one that
  /// Waiting still counts (it reads only the lifecycle file in any case).
  static func isPastWaiting(_ ask: Ask, now: Date) -> Bool {
    now.timeIntervalSince(ask.sentAt) > WaitingRule.maxAge
  }

  /// The entries a page gives History: each request past its day and within the year, with its text and, since the
  /// phone saw no outcome, `.ended` (an outcome the phone saw replaces it in `HistoryKeep.merged`).
  static func entries(_ asks: [Ask], now: Date) -> [HistoryEntry] {
    asks.filter { isPastWaiting($0, now: now) && now.timeIntervalSince($0.sentAt) <= HistoryKeep.maxAge }
      .map { ask in
        HistoryEntry(
          askId: ask.askId, deployment: ask.deployment, window: ask.window, title: ask.title, at: ask.sentAt,
          outcome: .ended, body: ask.body.isEmpty ? nil : ask.body)
      }
  }

  /// Reads pages of `scan` until `goal` is met, the pages run out or `maxPages`, the coverage following each page.
  static func read(
    _ pages: some HistoryPages, scan: inout HistoryScan, coverage: HistoryCoverage, goal: Goal, now: Date
  ) async -> Result {
    var result = Result(coverage: coverage, add: [])
    for _ in 0..<maxPages {
      if met(goal, scan: scan, coverage: coverage) { break }
      do {
        let page = try await pages.next()
        scan.add(page, now: now)
        result.add += entries(page.asks, now: now)
        result.coverage = scan.covering(result.coverage, now: now)
      } catch {
        result.failure = String(describing: error)
        break
      }
    }
    return result
  }

  private static func met(_ goal: Goal, scan: HistoryScan, coverage: HistoryCoverage) -> Bool {
    switch goal {
    case .catchUp: return scan.caughtUp(coverage)
    case .older: return scan.reachedOlder(coverage)
    }
  }
}
