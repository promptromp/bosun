// History's own source (D3): which requests it files, how far each read goes, and what it has covered, over pages
// of a fake list of records.
import XCTest

@testable import BosunCodec

/// Pages of a list, newest first, `size` at a time, as one zone would give them.
actor FakePages: HistoryPages {
  private let asks: [Ask]
  private let size: Int
  private let failAt: Int?
  private var index = 0
  private(set) var reads = 0

  init(_ asks: [Ask], size: Int = 2, failAt: Int? = nil) {
    self.asks = asks.sorted { $0.sentAt > $1.sentAt }
    self.size = size
    self.failAt = failAt
  }

  struct Failed: Error {}

  func next() async throws -> HistoryPage {
    reads += 1
    if reads == failAt { throw Failed() }
    let page = Array(asks.dropFirst(index).prefix(size))
    index += page.count
    let more = index < asks.count
    return HistoryPage(asks: page, through: more ? page.last?.sentAt : .distantPast, more: more)
  }
}

final class HistoryReadTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)
  let day: TimeInterval = 86_400

  func ask(_ id: String, daysAgo: Double, body: String = "") -> Ask {
    Ask(
      askId: id, title: "t-\(id)", body: body, variant: .active, window: "api", category: AskCategory.decide,
      sentAt: now.addingTimeInterval(-daysAgo * day))
  }

  func testOnlyRequestsPastTheirDayAndWithinTheYearAreFiled() {
    let asks = [
      ask("waiting", daysAgo: 0.5), ask("edge", daysAgo: 1), ask("past", daysAgo: 1.01, body: "words"),
      ask("year", daysAgo: 364), ask("older", daysAgo: 366),
    ]
    let entries = HistoryRead.entries(asks, now: now)
    XCTAssertEqual(entries.map(\.askId), ["past", "year"], "never one Waiting still counts")
    XCTAssertEqual(entries[0].outcome, .ended, "the phone saw no outcome: never called expired")
    XCTAssertEqual(entries[0].body, "words")
    XCTAssertEqual(entries[0].at, asks[2].sentAt)
    XCTAssertNil(entries[1].body, "no empty text kept")
  }

  func testTheFirstReadTakesOnePage() async {
    let pages = FakePages([ask("a", daysAgo: 2), ask("b", daysAgo: 3), ask("c", daysAgo: 4)])
    var scan = HistoryScan()
    let result = await HistoryRead.read(
      pages, scan: &scan, coverage: HistoryCoverage(), goal: .catchUp, now: now)
    XCTAssertEqual(result.add.map(\.askId), ["a", "b"])
    XCTAssertEqual(result.coverage.newest, ask("a", daysAgo: 2).sentAt)
    XCTAssertEqual(result.coverage.oldest, ask("b", daysAgo: 3).sentAt)
    XCTAssertFalse(result.coverage.atEnd)
    XCTAssertNil(result.failure)
  }

  func testARefreshReadsDownToWhatWasReadBefore() async {
    let before = HistoryCoverage(
      newest: now.addingTimeInterval(-3 * day), oldest: now.addingTimeInterval(-9 * day))
    let asks = [
      ask("new1", daysAgo: 0.2), ask("new2", daysAgo: 1.5), ask("new3", daysAgo: 2), ask("seen", daysAgo: 3),
      ask("seen2", daysAgo: 5), ask("seen3", daysAgo: 8),
    ]
    let pages = FakePages(asks)
    var scan = HistoryScan()
    let result = await HistoryRead.read(pages, scan: &scan, coverage: before, goal: .catchUp, now: now)
    XCTAssertEqual(scan.pages, 2, "stops once a page comes down to what was read")
    XCTAssertEqual(
      result.add.map(\.askId), ["new2", "new3", "seen"], "the one still waiting is left for later")
    XCTAssertEqual(result.coverage.newest, asks[1].sentAt, "the newest past its day")
    XCTAssertEqual(result.coverage.oldest, before.oldest)
  }

  func testOlderReadsOneStretchBelowWhatWasRead() async {
    let asks = (1...8).map { ask("a\($0)", daysAgo: Double($0) + 1) }
    let pages = FakePages(asks)
    var scan = HistoryScan()
    var coverage = await HistoryRead.read(
      pages, scan: &scan, coverage: HistoryCoverage(), goal: .catchUp, now: now
    )
    .coverage
    XCTAssertEqual(coverage.oldest, asks[1].sentAt)
    let older = await HistoryRead.read(pages, scan: &scan, coverage: coverage, goal: .older, now: now)
    coverage = older.coverage
    XCTAssertEqual(older.add.map(\.askId), ["a3", "a4"])
    XCTAssertEqual(coverage.oldest, asks[3].sentAt)
    XCTAssertFalse(coverage.atEnd)
    // A new read from the top (the app started again) passes over what was read and goes on below it.
    var fresh = HistoryScan()
    let again = await HistoryRead.read(
      FakePages(asks), scan: &fresh, coverage: coverage, goal: .older, now: now)
    XCTAssertEqual(fresh.pages, 3)
    XCTAssertEqual(again.coverage.oldest, asks[5].sentAt)
  }

  func testTheEndOfTheRecordsOrTheYearEndsIt() async {
    let pages = FakePages([ask("a", daysAgo: 2), ask("b", daysAgo: 3), ask("c", daysAgo: 4)])
    var scan = HistoryScan()
    let first = await HistoryRead.read(
      pages, scan: &scan, coverage: HistoryCoverage(), goal: .catchUp, now: now)
    let last = await HistoryRead.read(pages, scan: &scan, coverage: first.coverage, goal: .older, now: now)
    XCTAssertTrue(last.coverage.atEnd)
    XCTAssertEqual(last.add.map(\.askId), ["c"])
    // Records past a year: nothing older is worth reading.
    var yearScan = HistoryScan()
    let year = await HistoryRead.read(
      FakePages([ask("x", daysAgo: 300), ask("y", daysAgo: 370), ask("z", daysAgo: 400)]), scan: &yearScan,
      coverage: HistoryCoverage(), goal: .catchUp, now: now)
    XCTAssertTrue(year.coverage.atEnd)
    XCTAssertEqual(year.add.map(\.askId), ["x"])
  }

  func testAReadThatHasNotComeDownToWhatWasReadLeavesTheCoverage() {
    let before = HistoryCoverage(
      newest: now.addingTimeInterval(-10 * day), oldest: now.addingTimeInterval(-20 * day))
    var scan = HistoryScan()
    let page = [ask("a", daysAgo: 2), ask("b", daysAgo: 4)]
    scan.add(HistoryPage(asks: page, through: page.last?.sentAt, more: true), now: now)
    XCTAssertEqual(scan.covering(before, now: now), before, "a gap from 4 to 10 days: nothing joined yet")
    XCTAssertFalse(scan.caughtUp(before))
  }

  func testOneZoneReadingFarDeeperCoversOnlyDownToTheOther() {
    // The plain zone's first page reached a record from long ago; the Asks zone's only three days back.
    var scan = HistoryScan()
    let through = now.addingTimeInterval(-3 * day)
    scan.add(
      HistoryPage(asks: [ask("a", daysAgo: 2), ask("ancient", daysAgo: 400)], through: through, more: true),
      now: now)
    let coverage = scan.covering(HistoryCoverage(), now: now)
    XCTAssertEqual(
      coverage.oldest, through, "not down to the ancient one: the other zone may hold more above it")
    XCTAssertFalse(coverage.atEnd, "an old record in one zone never ends History")
    XCTAssertFalse(scan.reachedOlder(HistoryCoverage(newest: now, oldest: through)))
  }

  func testAPageWithAZoneThatReadNothingYetCoversNothing() {
    var scan = HistoryScan()
    scan.add(HistoryPage(asks: [ask("a", daysAgo: 2)], through: nil, more: true), now: now)
    XCTAssertEqual(scan.covering(HistoryCoverage(), now: now), HistoryCoverage(), "nothing joined: read on")
    XCTAssertFalse(scan.caughtUp(HistoryCoverage()))
  }

  func testAFailedReadKeepsWhatItReadAndSaysWhy() async {
    let asks = (1...6).map { ask("a\($0)", daysAgo: Double($0) + 1) }
    let before = HistoryCoverage(newest: asks[5].sentAt, oldest: asks[5].sentAt)
    var scan = HistoryScan()
    let result = await HistoryRead.read(
      FakePages(asks, failAt: 2), scan: &scan, coverage: before, goal: .catchUp, now: now)
    XCTAssertEqual(result.add.map(\.askId), ["a1", "a2"])
    XCTAssertEqual(result.coverage, before, "not joined: the gap below stays to read")
    XCTAssertNotNil(result.failure)
  }

  func testAReadStopsAtItsPageLimit() async {
    let asks = (1...40).map { ask("a\($0)", daysAgo: 2 + Double($0) / 10) }
    let before = HistoryCoverage(
      newest: now.addingTimeInterval(-300 * day), oldest: now.addingTimeInterval(-301 * day))
    var scan = HistoryScan()
    _ = await HistoryRead.read(FakePages(asks), scan: &scan, coverage: before, goal: .catchUp, now: now)
    XCTAssertEqual(scan.pages, HistoryRead.maxPages)
  }
}
