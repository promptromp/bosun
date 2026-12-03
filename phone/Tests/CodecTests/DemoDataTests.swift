import XCTest

@testable import BosunCodec

final class DemoDataTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)

  func testDemoDataCoversTheCases() {
    let asks = DemoData.asks(now: now)
    XCTAssertTrue(asks.contains { !$0.isChoice })  // an approval
    let withRec = asks.filter { $0.isChoice && $0.recommended != nil }
    XCTAssertTrue(withRec.contains { ($0.recommendedLabel ?? "").count == 70 })
    XCTAssertTrue(asks.contains { $0.isChoice && $0.recommended == nil })
    XCTAssertTrue(asks.contains { $0.body.count == 200 })
    XCTAssertEqual(Set(asks.map(\.askId)).count, asks.count)
    XCTAssertTrue(
      asks.allSatisfy { $0.sentAt <= now && now.timeIntervalSince($0.sentAt) < WaitingRule.maxAge })

    let macs = DemoData.macs(now: now)
    XCTAssertEqual(macs.map(\.deployment), ["Home", "Work", "Lab", "Cabin", "Studio", "Attic"])
    XCTAssertTrue(Set(asks.map(\.deployment)).isSubset(of: Set(macs.map(\.deployment))))

    let history = DemoData.history(now: now)
    var kinds = Set<String>()
    for entry in history {
      switch entry.outcome {
      case .answered: kinds.insert("answered")
      case .dismissed: kinds.insert("dismissed")
      case .closedOnMac: kinds.insert("closedOnMac")
      case .expired: kinds.insert("expired")
      }
    }
    XCTAssertEqual(kinds, ["answered", "dismissed", "closedOnMac", "expired"])
    XCTAssertTrue(history.allSatisfy { now.timeIntervalSince($0.at) <= HistoryRule.maxAge && $0.at <= now })
    let cal = Calendar.current
    XCTAssertGreaterThanOrEqual(HistoryRule.byDay(history, calendar: cal).count, 3)
    let waitingIds = Set(asks.map(\.askId))
    XCTAssertTrue(history.allSatisfy { !waitingIds.contains($0.askId) })
  }

  func testMacStatusScenarios() {
    XCTAssertNil(DemoData.macStatus(scenario: "bogus"))
    let current = DemoData.macStatus(scenario: "current")
    XCTAssertEqual(current?.running, true)
    XCTAssertNil(current?.updateAvailable)
    XCTAssertEqual(current?.agents.allSatisfy { $0.outdated == 0 }, true)
    XCTAssertEqual(current?.wakeNeedsPassword, false)
    XCTAssertTrue(DemoData.macStatus(scenario: "outdated")?.agents.contains { $0.outdated > 0 } == true)
    XCTAssertNotNil(DemoData.macStatus(scenario: "update")?.updateAvailable)
    XCTAssertEqual(DemoData.macStatus(scenario: "stopped")?.running, false)
    XCTAssertEqual(DemoData.macStatus(scenario: "password")?.wakeNeedsPassword, true)
  }

  func testDemoEffects() {
    let asks = DemoData.asks(now: now)
    XCTAssertTrue(asks.contains { !$0.isChoice && !$0.effect.isEmpty })
    for id in ["ask-demo-choice-rec", "ask-demo-long"] {
      XCTAssertEqual(asks.first { $0.askId == id }?.effect, "", id)
    }
  }
}
