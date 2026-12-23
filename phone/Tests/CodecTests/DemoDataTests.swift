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
      case .ended: kinds.insert("ended")
      }
    }
    XCTAssertEqual(kinds, ["answered", "dismissed", "closedOnMac", "expired"])
    XCTAssertTrue(history.allSatisfy { now.timeIntervalSince($0.at) <= HistoryRule.maxAge && $0.at <= now })
    let cal = Calendar.current
    XCTAssertGreaterThanOrEqual(HistoryRule.byDay(history, calendar: cal).count, 3)
    let waitingIds = Set(asks.map(\.askId))
    XCTAssertTrue(history.allSatisfy { !waitingIds.contains($0.askId) })
  }

  func testDemoHasAnAtMacRequest() {
    let asks = DemoData.asks(now: now)
    let atMac = asks.filter { $0.category == AskCategory.atMac }
    XCTAssertEqual(atMac.map(\.askId), ["ask-demo-at-mac"])
    XCTAssertEqual(atMac.first?.needsMac, true)
    XCTAssertEqual(atMac.first?.effect, "")
    XCTAssertEqual(atMac.first?.options, [])
    // It is the oldest, so the first screen still shows the approval and the recommended choice.
    XCTAssertEqual(asks.min { $0.sentAt < $1.sentAt }?.askId, "ask-demo-at-mac")
    // No window of a demo Mac is waiting at it, so the Working rows stay as they were.
    let macs = DemoData.macs(now: now)
    let list = WorkingRule.list(macs: macs, shown: asks, snoozed: [], now: now)
    XCTAssertFalse(list.rows.contains { $0.reading == .waitsOnYou(askId: "ask-demo-at-mac") })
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

  func testWorkingScenarioActivity() throws {
    let now = Date(timeIntervalSince1970: 1_790_000_000)
    let status = try XCTUnwrap(DemoData.macStatus(scenario: "working", now: now))
    XCTAssertEqual(status.windows, ["orchestrator", "api", "web", "docs"])
    XCTAssertTrue(status.activity.contains { $0.state == .working })
    XCTAssertEqual(status.activity.filter { $0.state == .waiting }.count, 1)
    XCTAssertEqual(status.activity.filter { $0.state == .idle }.count, 1)
    XCTAssertTrue(status.activity.allSatisfy { $0.since < now })
  }

  func testMacsActivity() {
    let now = Date(timeIntervalSince1970: 1_790_000_000)
    let macs = DemoData.macs(now: now)
    func activity(_ name: String) -> [WindowActivity] {
      macs.first { $0.deployment == name }?.status.activity ?? []
    }
    XCTAssertEqual(activity("Home").map(\.window), ["api", "orchestrator", "web"])
    XCTAssertEqual(activity("Home").map(\.state), [.waiting, .working, .idle])
    XCTAssertEqual(activity("Home")[1].doing, "planning the release")
    XCTAssertEqual(activity("Work").map(\.state), [.waiting, .working, .exited])
    XCTAssertEqual(activity("Work")[1].doing, "running the tests")
    XCTAssertEqual(activity("Lab").map(\.window), ["orchestrator"])
    for name in ["Cabin", "Studio", "Attic"] { XCTAssertEqual(activity(name), [], name) }
  }

  /// `-bosunDemoCompose`: Home is the default To; From you shows the queued compose, then Home's items newest first;
  /// the item that waits on you has its Needs-you card.
  func testTheComposeDemo() {
    let macs = DemoData.withCompose(DemoData.macs(now: now), now: now)
    XCTAssertEqual(FromYou.targets(macs).map(\.deployment), ["Home", "Work", "Lab"])
    let pending = DemoData.pendingCompose(now: now)
    let lab = FromYou.mac("Lab", in: macs)
    XCTAssertEqual(
      pending.words(mac: lab, macName: "Lab", now: now), "queued \u{00B7} Lab last reported 20 min ago")
    // The closed question's answer counts as unread until its page is seen.
    let rows = FromYou.rows(pending: [pending], macs: macs, now: now).map(\.id)
    XCTAssertEqual(
      rows,
      [
        "pending-1789998500-9f8e7d", "item-Home-task:2026-12-07/kyg4gd", "item-Home-task:2026-12-07/m3pq7r",
        "item-Home-task:2026-12-07/w8xz2b",
      ])
    let items = DemoData.composedItems(now: now)
    XCTAssertEqual(items.map { ItemReading.of($0, seen: nil).words }, ["1 reply", "waits on you", "1 reply"])
    XCTAssertEqual(DemoData.composeProposal(now: now).deployment, "Home")
    XCTAssertTrue(DemoData.composeProposal(now: now).subtitle.contains(items[1].id))
  }

  /// The UI tests' long names: Home alone takes them, and its first item reads as working in the long window.
  func testRenamedGivesHomeTheLongNames() {
    let macs = DemoData.withCompose(DemoData.macs(now: now), now: now)
    let renamed = DemoData.renamed(macs, macName: "Sam's MacBook Pro", window: "bosun-phone-asks")
    let home = FromYou.mac("Home", in: renamed)
    XCTAssertEqual(home?.status.name, "Sam's MacBook Pro")
    XCTAssertEqual(
      home.map { ItemReading.of($0.status.items[0], seen: nil) }, .working(window: "bosun-phone-asks"))
    XCTAssertEqual(FromYou.mac("Work", in: renamed)?.status.name, FromYou.mac("Work", in: macs)?.status.name)
    XCTAssertEqual(DemoData.renamed(macs, macName: nil, window: nil), macs, "nothing asked, nothing changed")
  }
}
