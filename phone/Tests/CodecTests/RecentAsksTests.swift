import XCTest

@testable import BosunCodec

/// The one fetch of recent requests that Waiting, the card and Siri share (item 4): its paging, cap and merge.
final class RecentAsksTests: XCTestCase {
    let now = Date(timeIntervalSince1970: 1_790_000_000)
    var cutoff: Date { WaitingRule.fetchCutoff(now: now) }

    func ask(_ id: String, ago: TimeInterval) -> Ask {
        Ask(askId: id, title: "t", body: "", variant: .active, window: "w", category: AskCategory.decide,
            sentAt: now.addingTimeInterval(-ago))
    }

    func testFilteredPagesAreReadToTheEnd() {
        var p = RecentPages(cutoff: cutoff, cap: 500)
        p.add([ask("a", ago: 10), ask("b", ago: 20)], more: true)
        XCTAssertFalse(p.done, "a cursor means more to read")
        p.add([ask("c", ago: 30)], more: false)
        XCTAssertTrue(p.done)
        XCTAssertFalse(p.capped)
        XCTAssertEqual(p.asks.map(\.askId), ["a", "b", "c"])
    }

    func testTheUnfilteredFallbackStopsAtTheFirstRequestPastTheWindow() {
        // Newest first and unfiltered: a request older than the cutoff ends the reading, and is not kept.
        var p = RecentPages(cutoff: cutoff, cap: 500)
        p.add([ask("a", ago: 10), ask("old", ago: WaitingRule.fetchWindow + 1), ask("older", ago: 40 * 86_400)], more: true)
        XCTAssertTrue(p.done, "nothing newer can follow on a later page")
        XCTAssertEqual(p.asks.map(\.askId), ["a"])
    }

    func testTheCapStopsAndSaysSo() {
        var p = RecentPages(cutoff: cutoff, cap: 3)
        p.add((0..<5).map { ask("a\($0)", ago: Double($0 + 1)) }, more: true)
        XCTAssertTrue(p.done)
        XCTAssertTrue(p.capped)
        XCTAssertEqual(p.asks.map(\.askId), ["a0", "a1", "a2"], "the newest are kept")

        var full = RecentPages(cutoff: cutoff, cap: 3)
        full.add((0..<3).map { ask("a\($0)", ago: Double($0 + 1)) }, more: false)
        XCTAssertFalse(full.capped, "exactly the cap, and nothing more, is not capped")

        var more = RecentPages(cutoff: cutoff, cap: 3)
        more.add((0..<3).map { ask("a\($0)", ago: Double($0 + 1)) }, more: true)
        XCTAssertTrue(more.done)
        XCTAssertTrue(more.capped, "at the cap with a cursor left: maybe more")
    }

    func testMergeDedupesSortsAndCaps() {
        let r = RecentPages.merged([[ask("a", ago: 30), ask("b", ago: 10)], [ask("a", ago: 5), ask("c", ago: 20)]], cap: 500)
        XCTAssertEqual(r.asks.map(\.askId), ["a", "b", "c"])
        XCTAssertEqual(r.asks.first?.sentAt, now.addingTimeInterval(-5), "the newer copy of a request is kept")
        XCTAssertFalse(r.capped)
        let capped = RecentPages.merged([[ask("a", ago: 1), ask("b", ago: 2)], [ask("c", ago: 3)]], cap: 2)
        XCTAssertEqual(capped.asks.map(\.askId), ["a", "b"])
        XCTAssertTrue(capped.capped)
    }

    func testTheCapIsGenerous() {
        XCTAssertGreaterThanOrEqual(CloudAsks.recentCap, 500)
    }
}
