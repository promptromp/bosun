import XCTest

@testable import BosunCodec

final class RelayScheduleTests: XCTestCase {
  let t0 = Date(timeIntervalSince1970: 1_790_000_000)

  func at(_ secs: TimeInterval) -> Date { t0.addingTimeInterval(secs) }

  /// A schedule where everything ran at t0 and the engine ticked then.
  func fresh() -> RelaySchedule {
    var sched = RelaySchedule()
    for work in RelayWork.allCases { sched.ran(work, at: t0) }
    sched.ticked(at: t0)
    return sched
  }

  /// What is due `secs` after t0, as if the engine had ticked a second before (so the gap rule stays out).
  func due(
    _ sched: RelaySchedule, _ secs: TimeInterval, open: Bool = true, held: Bool = false, watch: Bool = false
  ) -> Set<RelayWork> {
    var sched = sched
    sched.ticked(at: at(secs - 1))
    return dueAfterGap(sched, secs, open: open, held: held, watch: watch)
  }

  /// The same, keeping the schedule'sched own lastTick.
  func dueAfterGap(
    _ sched: RelaySchedule, _ secs: TimeInterval, open: Bool = true, held: Bool = false, watch: Bool = false
  ) -> Set<RelayWork> {
    sched.due(now: at(secs), openAsks: open, holdEnds: held ? at(1_000) : nil, watchFired: watch)
  }

  func testNeverRunWorkIsDueAtOnce() {
    XCTAssertEqual(due(RelaySchedule(), 0), Set(RelayWork.allCases))
    XCTAssertEqual(due(RelaySchedule(), 0, open: false), [.report, .commands, .sweep])
  }

  func testReportEvery30SecondsOr10WhileHeld() {
    let sched = fresh()
    XCTAssertFalse(due(sched, 29).contains(.report))
    XCTAssertTrue(due(sched, 29.5).contains(.report))
    XCTAssertFalse(due(sched, 9, held: true).contains(.report))
    XCTAssertTrue(due(sched, 9.5, held: true).contains(.report))
  }

  func testAHoldWithNoCapKeepsThe30SecondReport() {
    // No held ask with a heldUntil (an at-the-Mac ask held while the Mac is in use): no 10 s reports.
    let sched = fresh()
    XCTAssertFalse(
      sched.due(now: at(9.5), openAsks: true, holdEnds: nil, watchFired: false).contains(.report))
  }

  func testReportRightWhenACappedHoldEnds() {
    var sched = fresh()
    sched.ran(.report, at: at(3))
    sched.ticked(at: at(6))
    XCTAssertFalse(
      sched.due(now: at(7), openAsks: true, holdEnds: at(8), watchFired: false).contains(.report))
    XCTAssertFalse(
      sched.due(now: at(7.8), openAsks: true, holdEnds: at(8), watchFired: false).contains(.report),
      "not a moment before the hold ends, when bosun would still hold the ask")
    XCTAssertTrue(sched.due(now: at(8), openAsks: true, holdEnds: at(8), watchFired: false).contains(.report))
    // Once a report ran at or after the end, the 10 s cadence takes over again.
    sched.ran(.report, at: at(8))
    XCTAssertFalse(
      sched.due(now: at(9), openAsks: true, holdEnds: at(8), watchFired: false).contains(.report))
  }

  func testReportOnWatch() {
    let sched = fresh()
    XCTAssertFalse(due(sched, 1).contains(.report))
    XCTAssertTrue(due(sched, 1, watch: true).contains(.report))
  }

  func testAnswersOnlyWhileOpen() {
    let sched = fresh()
    XCTAssertFalse(due(sched, 4).contains(.answers))
    XCTAssertTrue(due(sched, 5).contains(.answers))
    XCTAssertFalse(due(sched, 5, open: false).contains(.answers))
  }

  func testCommandsEvery10Seconds() {
    let sched = fresh()
    XCTAssertFalse(due(sched, 9).contains(.commands))
    XCTAssertTrue(due(sched, 10).contains(.commands))
  }

  func testSweepDaily() {
    let sched = fresh()
    XCTAssertFalse(due(sched, 86_399).contains(.sweep))
    XCTAssertTrue(due(sched, 86_400).contains(.sweep))
  }

  func testLeewayForgivesAJitteredTick() {
    let sched = fresh()
    XCTAssertFalse(due(sched, 4.4).contains(.answers))
    XCTAssertTrue(due(sched, 4.5).contains(.answers))
    XCTAssertEqual(RelaySchedule.leeway, 0.5)
  }

  func testDueDoesNotChangeTheSchedule() {
    let sched = fresh()
    _ = due(sched, 100)
    XCTAssertEqual(sched, fresh())
  }

  func testPausedUntilRetryAfter() {
    var sched = fresh()
    sched.throttled(retryAfter: 60, now: at(100))
    XCTAssertEqual(due(sched, 159), [])
    XCTAssertEqual(due(sched, 159, watch: true), [])
    XCTAssertEqual(due(sched, 160), [.report, .answers, .commands])
    XCTAssertEqual(dueAfterGap(sched, 160), [.report, .answers, .commands], "a gap; the sweep keeps its day")
  }

  func testBackoffDoublesTo60() {
    var sched = RelaySchedule()
    XCTAssertEqual(sched.backoff, 0)
    var seen: [TimeInterval] = []
    for _ in 0..<7 {
      sched.networkFailed(at: t0)
      seen.append(sched.backoff)
    }
    XCTAssertEqual(seen, [5, 10, 20, 40, 60, 60, 60])
    sched.succeeded()
    XCTAssertEqual(sched.backoff, 0)
  }

  func testBackoffDelaysEachKindAfterItsOwnLastRun() {
    var sched = fresh()
    for _ in 0..<3 { sched.networkFailed(at: t0) }  // 20 sched
    XCTAssertEqual(due(sched, 19.4), [])
    XCTAssertEqual(due(sched, 19.4, watch: true), [])
    XCTAssertEqual(due(sched, 20), [.answers, .commands])
    sched.ran(.answers, at: at(20))
    XCTAssertFalse(due(sched, 25).contains(.answers))
    XCTAssertTrue(due(sched, 39.5).contains(.answers))
  }

  func testGapOverTwiceTheIntervalMakesEverythingButTheSweepDue() {
    let sched = fresh()
    XCTAssertEqual(dueAfterGap(sched, 10), [.answers, .commands])
    XCTAssertEqual(dueAfterGap(sched, 10.5), [.report, .answers, .commands])
    XCTAssertEqual(dueAfterGap(sched, 10.5, open: false), [.report, .commands])
  }

  func testWokeMakesEverythingButTheSweepDueUntilTheNextTick() {
    var sched = fresh()
    sched.woke()
    XCTAssertEqual(dueAfterGap(sched, 1), [.report, .answers, .commands])
    XCTAssertEqual(dueAfterGap(sched, 1, open: false), [.report, .commands])
    sched.ticked(at: at(1))
    XCTAssertEqual(dueAfterGap(sched, 2), [])
  }

  func testTheSweepFollowsItsOwnDay() {
    var sched = fresh()
    sched.woke()
    XCTAssertFalse(dueAfterGap(sched, 3_600).contains(.sweep), "a wake an hour later")
    XCTAssertTrue(dueAfterGap(sched, 86_400).contains(.sweep), "a day later")
  }

  func testAnUnstampedSweepWaitsOutTheBackoffFromTheFailure() {
    // The sweep is due (never run), and a network error ended the pass without stamping it.
    var sched = RelaySchedule()
    sched.networkFailed(at: t0)
    sched.ticked(at: t0)
    for second in 1...4 { XCTAssertFalse(due(sched, TimeInterval(second)).contains(.sweep), "+\(second) s") }
    XCTAssertTrue(due(sched, 5).contains(.sweep))
    sched.succeeded()
    XCTAssertTrue(due(sched, 1).contains(.sweep), "no backoff once the network is back")
  }
}
