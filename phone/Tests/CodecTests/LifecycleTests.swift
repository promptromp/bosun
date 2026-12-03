import XCTest

@testable import BosunCodec

final class LifecycleTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)
  var started: Date { now.addingTimeInterval(-10 * 86_400) }

  func ask(_ id: String, at: Date, deployment: String = "home") -> Ask {
    Ask(
      askId: id, title: "T \(id)", body: "b", variant: .active, window: "orchestrator",
      category: AskCategory.decideAuth, sentAt: at, deployment: deployment)
  }

  func entry(_ id: String, at: Date, _ outcome: Outcome = .dismissed) -> HistoryEntry {
    HistoryEntry(askId: id, deployment: "home", window: "orchestrator", title: "T", at: at, outcome: outcome)
  }

  func split(
    _ asks: [Ask], history: [HistoryEntry] = [], answered: Set<String> = [], closed: [String: String] = [:]
  ) -> (waiting: [Ask], add: [HistoryEntry]) {
    WaitingRule.split(
      asks: asks, records: WaitingRecords(history: history, answered: answered, closed: closed),
      historyStartedAt: started, now: now)
  }

  func testAnsweredOnThisPhoneLeavesWaitingEvenWithoutHistory() {
    // In AnsweredAsks but not in History: answered with a build from before History (item 3).
    let answeredAsk = ask("ask-1", at: now.addingTimeInterval(-60))
    let result = split([answeredAsk, ask("ask-2", at: now.addingTimeInterval(-30))], answered: ["ask-1"])
    XCTAssertEqual(result.waiting.map(\.askId), ["ask-2"])
    XCTAssertTrue(result.add.isEmpty, "no History entry is made up for it")
    XCTAssertTrue(
      WaitingRule.isGone(
        askId: "ask-1", deployment: "home", sentAt: answeredAsk.sentAt,
        records: WaitingRecords(history: [], answered: ["ask-1"], closed: [:]), now: now))
    XCTAssertFalse(
      WaitingRule.isGone(
        askId: "ask-2", deployment: "home", sentAt: answeredAsk.sentAt,
        records: WaitingRecords(history: [], answered: ["ask-1"], closed: [:]), now: now))
    // Answered, then past a day: never filed as expired.
    XCTAssertTrue(split([ask("ask-1", at: now.addingTimeInterval(-90_000))], answered: ["ask-1"]).add.isEmpty)
  }

  func testTheFetchWindowReachesJustPastTheExpiry() {
    // Every reader fetches a little more than a day, so a request just past 24 h is still fetched once
    // and lands in History as expired (item 4).
    XCTAssertGreaterThan(WaitingRule.fetchWindow, WaitingRule.maxAge)
    XCTAssertLessThanOrEqual(WaitingRule.fetchWindow, WaitingRule.maxAge + 2 * 3600)
    let justPast = ask("late", at: now.addingTimeInterval(-WaitingRule.maxAge - 600))
    XCTAssertGreaterThan(justPast.sentAt, WaitingRule.fetchCutoff(now: now))
    XCTAssertEqual(split([justPast]).add.map(\.outcome), [.expired])
  }

  func testAnsweredRequestLeavesWaiting() {
    let answeredAsk = ask("ask-1", at: now.addingTimeInterval(-60))
    let result = split(
      [answeredAsk], history: [entry("ask-1", at: now, .answered(text: "yes", via: "in-app"))])
    XCTAssertTrue(result.waiting.isEmpty)
    XCTAssertTrue(result.add.isEmpty)
  }

  func testClosedByMacMovesToHistory() {
    let closedAsk = ask("ask-1", at: now.addingTimeInterval(-60))
    let result = split(
      [closedAsk], closed: [ClosedKey.key(deployment: closedAsk.deployment, askId: "ask-1"): "home"])
    XCTAssertTrue(result.waiting.isEmpty)
    XCTAssertEqual(
      result.add,
      [entry("ask-1", at: now, .closedOnMac(deployment: "home"))].map {
        var edited = $0
        edited.title = closedAsk.title
        return edited
      })
  }

  func testExpiresAfter24Hours() {
    let old = ask("old", at: now.addingTimeInterval(-86_401))
    let fresh = ask("fresh", at: now.addingTimeInterval(-86_399))
    let result = split([old, fresh])
    XCTAssertEqual(result.waiting.map(\.askId), ["fresh"])
    XCTAssertEqual(result.add.count, 1)
    XCTAssertEqual(result.add[0].askId, "old")
    XCTAssertEqual(result.add[0].outcome, .expired)
    XCTAssertEqual(result.add[0].at, old.sentAt.addingTimeInterval(86_400))
  }

  func testOldTestRequestsDroppedSilently() {
    let result = split([ask("ancient", at: now.addingTimeInterval(-40 * 86_400))])
    XCTAssertTrue(result.waiting.isEmpty)
    XCTAssertTrue(result.add.isEmpty)
  }

  func testWaitingIsNewestFirst() {
    let result = split([
      ask("a", at: now.addingTimeInterval(-300)), ask("b", at: now.addingTimeInterval(-100)),
    ])
    XCTAssertEqual(result.waiting.map(\.askId), ["b", "a"])
  }

  func testGroupsOrderMacsByNewestRequest() {
    let start = now.addingTimeInterval(-3600)
    let h1 = ask("h1", at: start, deployment: "home")
    let workAsk = ask("w", at: start.addingTimeInterval(300), deployment: "work")
    let h2 = ask("h2", at: start.addingTimeInterval(600), deployment: "home")
    let groups = WaitingRule.groups([h1, workAsk, h2])
    XCTAssertEqual(groups.map(\.deployment), ["home", "work"])
    XCTAssertEqual(groups[0].asks.map(\.askId), ["h2", "h1"])
    XCTAssertEqual(groups[1].asks.map(\.askId), ["w"])
  }

  func testFirstOutcomeWins() {
    let first = entry("x", at: now, .answered(text: "yes", via: "in-app"))
    var list = HistoryRule.adding(first, to: [], now: now)
    list = HistoryRule.adding(entry("x", at: now, .dismissed), to: list, now: now)
    XCTAssertEqual(list, [first])
  }

  func testTrimsTo500AndThirtyDays() {
    let list = (0..<510).map { entry("e\($0)", at: now.addingTimeInterval(-Double($0))) }
    let trimmed = HistoryRule.trimmed(list, now: now)
    XCTAssertEqual(trimmed.count, 500)
    XCTAssertEqual(trimmed.first?.askId, "e0")
    let old = entry("old", at: now.addingTimeInterval(-31 * 86_400))
    XCTAssertTrue(HistoryRule.trimmed([old], now: now).isEmpty)
  }

  func testByDayGroupsNewestFirst() {
    var cal = Calendar(identifier: .gregorian)
    cal.timeZone = TimeZone(secondsFromGMT: 0)!
    let day = cal.startOfDay(for: now)
    let firstEntry = entry("a", at: day.addingTimeInterval(3600))
    let secondEntry = entry("b", at: day.addingTimeInterval(7200))
    let thirdEntry = entry("c", at: day.addingTimeInterval(-3600))
    let groups = HistoryRule.byDay([firstEntry, thirdEntry, secondEntry], calendar: cal)
    XCTAssertEqual(groups.map(\.day), [day, day.addingTimeInterval(-86_400)])
    XCTAssertEqual(groups[0].entries.map(\.askId), ["b", "a"])
    XCTAssertEqual(groups[1].entries.map(\.askId), ["c"])
  }

  func testOutcomeCodableRoundTrip() throws {
    let all: [Outcome] = [
      .answered(text: "t", via: "in-app"), .dismissed, .closedOnMac(deployment: "home"), .expired,
    ]
    for outcome in all {
      let data = try JSONEncoder().encode(outcome)
      XCTAssertEqual(try JSONDecoder().decode(Outcome.self, from: data), outcome)
    }
    let json = String(data: try JSONEncoder().encode(Outcome.dismissed), encoding: .utf8)
    XCTAssertEqual(json, #"{"kind":"dismissed"}"#)
  }

  func testViaLabels() {
    XCTAssertEqual(ViaLabel.text("action-approve"), "notification")
    XCTAssertEqual(ViaLabel.text("action-text"), "notification")
    XCTAssertEqual(ViaLabel.text("live-approve"), "card")
    XCTAssertEqual(ViaLabel.text("in-app-voice"), "voice")
    XCTAssertEqual(ViaLabel.text("in-app"), "the app")
    XCTAssertEqual(ViaLabel.text("shortcut-approve"), "Siri")
    XCTAssertEqual(ViaLabel.text("siri-reply"), "Siri")
    XCTAssertEqual(ViaLabel.text("mystery"), "the app")
  }

  func testIsGone() {
    let sent = now.addingTimeInterval(-3600)
    XCTAssertFalse(
      WaitingRule.isGone(
        askId: "a", deployment: "home", sentAt: sent,
        records: WaitingRecords(history: [], answered: [], closed: [:]), now: now))
    XCTAssertTrue(
      WaitingRule.isGone(
        askId: "a", deployment: "home", sentAt: sent,
        records: WaitingRecords(history: [], answered: [], closed: ["home|a": "home"]),
        now: now))
    XCTAssertTrue(
      WaitingRule.isGone(
        askId: "a", deployment: "home", sentAt: now.addingTimeInterval(-WaitingRule.maxAge - 1),
        records: WaitingRecords(history: [], answered: [], closed: [:]), now: now))
    XCTAssertFalse(
      WaitingRule.isGone(
        askId: "a", deployment: "home", sentAt: sent,
        records: WaitingRecords(history: [], answered: [], closed: ["home|b": "home"]),
        now: now))
    XCTAssertFalse(
      WaitingRule.isGone(
        askId: "a", deployment: "home", sentAt: sent,
        records: WaitingRecords(history: [], answered: [], closed: ["work|a": "work"]),
        now: now))
    XCTAssertTrue(
      WaitingRule.isGone(
        askId: "a", deployment: "home", sentAt: sent,
        records: WaitingRecords(history: [entry("a", at: now)], answered: [], closed: [:]), now: now))
  }

  func testWaitingCountText() {
    XCTAssertNil(WaitingCount.text(requests: 0, macs: 0))
    XCTAssertEqual(WaitingCount.text(requests: 1, macs: 1), "1 request")
    XCTAssertEqual(WaitingCount.text(requests: 3, macs: 1), "3 requests")
    XCTAssertEqual(WaitingCount.text(requests: 12, macs: 2), "12 requests \u{00B7} 2 Macs")
    XCTAssertEqual(WaitingCount.text(requests: 2, macs: 2), "2 requests \u{00B7} 2 Macs")
  }

  func testWaitingHeadline() {
    XCTAssertEqual(WaitingCount.headline(needYou: 4, working: 3, snoozed: 0), "4 need you \u{00B7} 3 working")
    XCTAssertEqual(WaitingCount.headline(needYou: 1, working: nil, snoozed: 2), "1 needs you")
    XCTAssertEqual(
      WaitingCount.headline(needYou: 0, working: 3, snoozed: 0), "Nothing needs you \u{00B7} 3 working")
    XCTAssertEqual(
      WaitingCount.headline(needYou: 0, working: 0, snoozed: 2), "Nothing needs you \u{00B7} 2 snoozed")
    XCTAssertEqual(
      WaitingCount.headline(needYou: 0, working: 2, snoozed: 1),
      "Nothing needs you \u{00B7} 1 snoozed \u{00B7} 2 working")
    XCTAssertEqual(WaitingCount.headline(needYou: 0, working: nil, snoozed: 0), "Nothing needs you")
  }
}
