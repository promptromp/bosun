import XCTest

@testable import BosunCodec

final class WorkingTests: XCTestCase {
  private let now = Date(timeIntervalSince1970: 1_800_000_000)

  private func ask(_ id: String, window: String, deployment: String, ago: TimeInterval) -> Ask {
    Ask(
      askId: id, title: "t", body: "b", variant: .active, window: window,
      category: AskCategory.decide, sentAt: now.addingTimeInterval(-ago), deployment: deployment)
  }

  private func mac(_ name: String, _ activity: [WindowActivity], ago: TimeInterval = 60) -> MacRecord {
    var status = MacStatus()
    status.activity = activity
    return MacRecord(deployment: name, reportedAt: now.addingTimeInterval(-ago), status: status)
  }

  private func entry(
    _ window: String, _ state: WindowActivity.State, _ ago: TimeInterval, doing: String? = nil
  ) -> WindowActivity {
    WindowActivity(window: window, state: state, doing: doing, since: now.addingTimeInterval(-ago))
  }

  func testDemoMacsGiveTheExpectedRows() {
    let macs = DemoData.macs(now: now)
    let list = WorkingRule.list(macs: macs, shown: DemoData.asks(now: now), snoozed: [], now: now)
    let lab = macs.first { $0.deployment == "Lab" }
    XCTAssertEqual(
      list.rows.map { "\($0.deployment)/\($0.window)" },
      ["Work/api", "Home/orchestrator", "Home/api", "Lab/orchestrator", "Work/web", "Work/docs"])
    XCTAssertEqual(
      list.rows.map(\.reading),
      [
        .working(doing: "running the tests"), .working(doing: "planning the release"),
        .waitsOnYou(askId: "ask-demo-approve"), .waitsAtMac, .waitsOnYou(askId: "ask-demo-choice-plain"),
        .exited(words: "agent exited 10:21 (status 0)"),
      ])
    XCTAssertEqual(list.rows.map(\.asOf), [nil, nil, nil, lab?.reportedAt, nil, nil])
    XCTAssertEqual(list.idle, 1)
    XCTAssertEqual(list.working, 2)
    XCTAssertTrue(list.reported)
  }

  func testWaitingRowsAreNewestFirstAfterTheWorkingOnes() {
    let macs = [
      mac(
        "Home",
        [entry("a", .waiting, 500), entry("b", .waiting, 100), entry("c", .working, 900, doing: "x")])
    ]
    let list = WorkingRule.list(macs: macs, shown: [], snoozed: [], now: now)
    XCTAssertEqual(list.rows.map(\.window), ["c", "b", "a"])
  }

  func testAWindowWhoseAgentExitedIsARowAfterTheOthersAndNeverIdle() {
    let macs = [
      mac(
        "Home",
        [
          entry("a", .exited, 10, doing: "agent exited 10:21 (status 0)"), entry("b", .waiting, 100),
          entry("c", .working, 900, doing: "x"), entry("d", .exited, 5),
        ])
    ]
    let list = WorkingRule.list(macs: macs, shown: [], snoozed: [], now: now)
    XCTAssertEqual(list.rows.map(\.window), ["c", "b", "d", "a"])
    XCTAssertEqual(
      list.rows.suffix(2).map(\.reading),
      [.exited(words: nil), .exited(words: "agent exited 10:21 (status 0)")])
    XCTAssertEqual(list.idle, 0)
    XCTAssertEqual(list.working, 1)
  }

  func testSnoozedRequestReadsWaitsSnoozed() {
    let list = WorkingRule.list(
      macs: [mac("Home", [entry("a", .waiting, 10)])], shown: [],
      snoozed: [ask("s", window: "a", deployment: "Home", ago: 20)], now: now)
    XCTAssertEqual(list.rows.map(\.reading), [.waitsSnoozed])
  }

  func testSeveralRequestsFromOneWindowPointAtTheNewest() {
    let shown = [
      ask("old", window: "a", deployment: "Home", ago: 500),
      ask("new", window: "a", deployment: "Home", ago: 50),
      ask("other", window: "a", deployment: "Work", ago: 5),
    ]
    let list = WorkingRule.list(
      macs: [mac("Home", [entry("a", .waiting, 10)])], shown: shown, snoozed: [], now: now)
    XCTAssertEqual(list.rows.map(\.reading), [.waitsOnYou(askId: "new")])
  }

  /// `WindowName.clean` turns "|" into "/" and keeps 40 characters: a Mac's raw spelling and the request's
  /// match once both are cleaned, and would not without it.
  func testWindowNamesAreMatchedCleaned() {
    let long = String(repeating: "w", count: 45)
    let list = WorkingRule.list(
      macs: [mac("Home", [entry("a|b", .waiting, 10), entry(long, .waiting, 20)])],
      shown: [
        ask("x", window: "a/b", deployment: "Home", ago: 5),
        ask("y", window: String(long.prefix(WindowName.maxLength)), deployment: "Home", ago: 5),
      ], snoozed: [], now: now)
    XCTAssertEqual(list.rows.map(\.reading), [.waitsOnYou(askId: "x"), .waitsOnYou(askId: "y")])
  }

  func testRequestsThatCouldNotBeReadLeaveAWaitingWindowUnknown() {
    let macs = [
      mac("Home", [entry("a", .waiting, 10), entry("b", .waiting, 20), entry("c", .waiting, 30)])
    ]
    let shown = [ask("x", window: "a", deployment: "Home", ago: 5)]
    let snoozed = [ask("s", window: "b", deployment: "Home", ago: 5)]
    let unread = WorkingRule.list(macs: macs, shown: shown, snoozed: snoozed, now: now, asksRead: false)
    // What the phone does know still counts; only a window it knows nothing about reads "unknown".
    XCTAssertEqual(
      unread.rows.map(\.reading), [.waitsOnYou(askId: "x"), .waitsSnoozed, .waitingUnknown])
    let read = WorkingRule.list(macs: macs, shown: shown, snoozed: snoozed, now: now)
    XCTAssertEqual(read.rows.map(\.reading), [.waitsOnYou(askId: "x"), .waitsSnoozed, .waitsAtMac])
  }

  func testAMacOlderThanADayIsLeftOut() {
    let stale = mac(
      "Attic", [entry("a", .working, 100, doing: "x"), entry("b", .idle, 100)], ago: 25 * 3600)
    let only = WorkingRule.list(macs: [stale], shown: [], snoozed: [], now: now)
    XCTAssertEqual(only.rows, [])
    XCTAssertFalse(only.reported)
    XCTAssertEqual(only.idle, 0)
    XCTAssertEqual(only.working, 0)
    let both = WorkingRule.list(
      macs: [stale, mac("Home", [entry("c", .idle, 10)])], shown: [], snoozed: [], now: now)
    XCTAssertTrue(both.reported)
    XCTAssertEqual(both.idle, 1)
  }

  func testAStaleMacsWorkingWindowShowsButIsNotCounted() {
    let macs = [
      mac("Lab", [entry("a", .working, 100, doing: "x")], ago: 3600),
      mac("Home", [entry("b", .working, 50, doing: "y")]),
    ]
    let list = WorkingRule.list(macs: macs, shown: [], snoozed: [], now: now)
    XCTAssertEqual(list.rows.map(\.window), ["b", "a"])
    XCTAssertEqual(list.rows.map(\.asOf), [nil, now.addingTimeInterval(-3600)])
    XCTAssertEqual(list.working, 1)
    XCTAssertTrue(list.reported)
  }

  func testNoActivityAnywhere() {
    let list = WorkingRule.list(macs: [mac("Home", [])], shown: [], snoozed: [], now: now)
    XCTAssertEqual(list.rows, [])
    XCTAssertFalse(list.reported)
    XCTAssertEqual(list.idle, 0)
    XCTAssertEqual(list.working, 0)
  }

  func testARowCarriesItsMacsDisplayName() {
    var named = mac("acme-laptop", [entry("api", .working, 60, doing: "x")])
    named.status.name = "Acme laptop"
    let plain = mac("acme-lab", [entry("web", .working, 30, doing: "y")])
    let list = WorkingRule.list(macs: [named, plain], shown: [], snoozed: [], now: now)
    let namedRow = list.rows.filter { $0.deployment == "acme-laptop" }
    let plainRow = list.rows.filter { $0.deployment == "acme-lab" }
    XCTAssertEqual(namedRow.map(\.macName), ["Acme laptop"])
    XCTAssertEqual(plainRow.count, 1)
    XCTAssertNil(plainRow.first?.macName, "a Mac without a name has none")
  }
}
