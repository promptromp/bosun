import XCTest

@testable import BosunCodec

final class LifecycleTests: XCTestCase {
    let now = Date(timeIntervalSince1970: 1_790_000_000)
    var started: Date { now.addingTimeInterval(-10 * 86_400) }

    func ask(_ id: String, at: Date, deployment: String = "home") -> Ask {
        Ask(askId: id, title: "T \(id)", body: "b", variant: .active, window: "orchestrator",
            category: AskCategory.decideAuth, sentAt: at, deployment: deployment)
    }

    func entry(_ id: String, at: Date, _ outcome: Outcome = .dismissed) -> HistoryEntry {
        HistoryEntry(askId: id, deployment: "home", window: "orchestrator", title: "T", at: at, outcome: outcome)
    }

    func split(_ asks: [Ask], history: [HistoryEntry] = [], answered: Set<String> = [], closed: [String: String] = [:])
        -> (waiting: [Ask], add: [HistoryEntry])
    {
        WaitingRule.split(asks: asks, history: history, answered: answered, closed: closed, historyStartedAt: started,
                          now: now)
    }

    func testAnsweredOnThisPhoneLeavesWaitingEvenWithoutHistory() {
        // In AnsweredAsks but not in History: answered with a build from before History (item 3).
        let a = ask("ask-1", at: now.addingTimeInterval(-60))
        let r = split([a, ask("ask-2", at: now.addingTimeInterval(-30))], answered: ["ask-1"])
        XCTAssertEqual(r.waiting.map(\.askId), ["ask-2"])
        XCTAssertTrue(r.add.isEmpty, "no History entry is made up for it")
        XCTAssertTrue(WaitingRule.isGone(askId: "ask-1", deployment: "home", sentAt: a.sentAt, history: [],
                                         answered: ["ask-1"], closed: [:], now: now))
        XCTAssertFalse(WaitingRule.isGone(askId: "ask-2", deployment: "home", sentAt: a.sentAt, history: [],
                                          answered: ["ask-1"], closed: [:], now: now))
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
        let a = ask("ask-1", at: now.addingTimeInterval(-60))
        let r = split([a], history: [entry("ask-1", at: now, .answered(text: "yes", via: "in-app"))])
        XCTAssertTrue(r.waiting.isEmpty)
        XCTAssertTrue(r.add.isEmpty)
    }

    func testClosedByMacMovesToHistory() {
        let a = ask("ask-1", at: now.addingTimeInterval(-60))
        let r = split([a], closed: [ClosedKey.key(deployment: a.deployment, askId: "ask-1"): "home"])
        XCTAssertTrue(r.waiting.isEmpty)
        XCTAssertEqual(r.add, [entry("ask-1", at: now, .closedOnMac(deployment: "home"))].map {
            var e = $0; e.title = a.title; return e
        })
    }

    func testExpiresAfter24Hours() {
        let old = ask("old", at: now.addingTimeInterval(-86_401))
        let fresh = ask("fresh", at: now.addingTimeInterval(-86_399))
        let r = split([old, fresh])
        XCTAssertEqual(r.waiting.map(\.askId), ["fresh"])
        XCTAssertEqual(r.add.count, 1)
        XCTAssertEqual(r.add[0].askId, "old")
        XCTAssertEqual(r.add[0].outcome, .expired)
        XCTAssertEqual(r.add[0].at, old.sentAt.addingTimeInterval(86_400))
    }

    func testOldTestRequestsDroppedSilently() {
        let r = split([ask("ancient", at: now.addingTimeInterval(-40 * 86_400))])
        XCTAssertTrue(r.waiting.isEmpty)
        XCTAssertTrue(r.add.isEmpty)
    }

    func testWaitingIsNewestFirst() {
        let r = split([ask("a", at: now.addingTimeInterval(-300)), ask("b", at: now.addingTimeInterval(-100))])
        XCTAssertEqual(r.waiting.map(\.askId), ["b", "a"])
    }

    func testGroupsOrderMacsByNewestRequest() {
        let t = now.addingTimeInterval(-3600)
        let h1 = ask("h1", at: t, deployment: "home")
        let w = ask("w", at: t.addingTimeInterval(300), deployment: "work")
        let h2 = ask("h2", at: t.addingTimeInterval(600), deployment: "home")
        let g = WaitingRule.groups([h1, w, h2])
        XCTAssertEqual(g.map(\.deployment), ["home", "work"])
        XCTAssertEqual(g[0].asks.map(\.askId), ["h2", "h1"])
        XCTAssertEqual(g[1].asks.map(\.askId), ["w"])
    }

    func testFirstOutcomeWins() {
        let first = entry("x", at: now, .answered(text: "yes", via: "in-app"))
        var list = HistoryRule.adding(first, to: [], now: now)
        list = HistoryRule.adding(entry("x", at: now, .dismissed), to: list, now: now)
        XCTAssertEqual(list, [first])
    }

    func testTrimsTo500AndThirtyDays() {
        let list = (0..<510).map { entry("e\($0)", at: now.addingTimeInterval(-Double($0))) }
        let t = HistoryRule.trimmed(list, now: now)
        XCTAssertEqual(t.count, 500)
        XCTAssertEqual(t.first?.askId, "e0")
        let old = entry("old", at: now.addingTimeInterval(-31 * 86_400))
        XCTAssertTrue(HistoryRule.trimmed([old], now: now).isEmpty)
    }

    func testByDayGroupsNewestFirst() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(secondsFromGMT: 0)!
        let day = cal.startOfDay(for: now)
        let a = entry("a", at: day.addingTimeInterval(3600))
        let b = entry("b", at: day.addingTimeInterval(7200))
        let c = entry("c", at: day.addingTimeInterval(-3600))
        let g = HistoryRule.byDay([a, c, b], calendar: cal)
        XCTAssertEqual(g.map(\.day), [day, day.addingTimeInterval(-86_400)])
        XCTAssertEqual(g[0].entries.map(\.askId), ["b", "a"])
        XCTAssertEqual(g[1].entries.map(\.askId), ["c"])
    }

    func testOutcomeCodableRoundTrip() throws {
        let all: [Outcome] = [.answered(text: "t", via: "in-app"), .dismissed, .closedOnMac(deployment: "home"), .expired]
        for o in all {
            let data = try JSONEncoder().encode(o)
            XCTAssertEqual(try JSONDecoder().decode(Outcome.self, from: data), o)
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
        XCTAssertFalse(WaitingRule.isGone(askId: "a", deployment: "home", sentAt: sent, history: [], answered: [], closed: [:], now: now))
        XCTAssertTrue(WaitingRule.isGone(askId: "a", deployment: "home", sentAt: sent, history: [], answered: [], closed: ["home|a": "home"], now: now))
        XCTAssertTrue(WaitingRule.isGone(askId: "a", deployment: "home", sentAt: now.addingTimeInterval(-WaitingRule.maxAge - 1), history: [], answered: [], closed: [:], now: now))
        XCTAssertFalse(WaitingRule.isGone(askId: "a", deployment: "home", sentAt: sent, history: [], answered: [], closed: ["home|b": "home"], now: now))
        XCTAssertFalse(WaitingRule.isGone(askId: "a", deployment: "home", sentAt: sent, history: [], answered: [], closed: ["work|a": "work"], now: now))
        XCTAssertTrue(WaitingRule.isGone(askId: "a", deployment: "home", sentAt: sent, history: [entry("a", at: now)], answered: [], closed: [:], now: now))
    }

    func testWaitingCountText() {
        XCTAssertNil(WaitingCount.text(requests: 0, macs: 0))
        XCTAssertEqual(WaitingCount.text(requests: 1, macs: 1), "1 request")
        XCTAssertEqual(WaitingCount.text(requests: 3, macs: 1), "3 requests")
        XCTAssertEqual(WaitingCount.text(requests: 12, macs: 2), "12 requests \u{00B7} 2 Macs")
        XCTAssertEqual(WaitingCount.text(requests: 2, macs: 2), "2 requests \u{00B7} 2 Macs")
    }
}
