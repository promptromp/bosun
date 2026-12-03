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
      ["Work/api", "Home/orchestrator", "Home/api", "Lab/orchestrator", "Work/web"])
    XCTAssertEqual(
      list.rows.map(\.reading),
      [
        .working(doing: "running the tests"), .working(doing: "planning the release"),
        .waitsOnYou(askId: "ask-demo-approve"), .waitsAtMac, .waitsOnYou(askId: "ask-demo-choice-plain"),
      ])
    XCTAssertEqual(list.rows.map(\.asOf), [nil, nil, nil, lab?.reportedAt, nil])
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

  func testWindowNamesAreMatchedCleaned() {
    let list = WorkingRule.list(
      macs: [mac("Home", [entry("a|b", .waiting, 10)])],
      shown: [ask("x", window: "a|b", deployment: "Home", ago: 5)], snoozed: [], now: now)
    XCTAssertEqual(list.rows.map(\.reading), [.waitsOnYou(askId: "x")])
  }

  func testNoActivityAnywhere() {
    let list = WorkingRule.list(macs: [mac("Home", [])], shown: [], snoozed: [], now: now)
    XCTAssertEqual(list.rows, [])
    XCTAssertFalse(list.reported)
    XCTAssertEqual(list.idle, 0)
    XCTAssertEqual(list.working, 0)
  }
}
