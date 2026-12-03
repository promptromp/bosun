import XCTest

@testable import BosunCodec

final class StandInTests: XCTestCase {
    func testArgsSplitAtFirstEquals() {
        let r = try? StandIn.parseArgs(["BOSUN_DAYS=MTWRF", "k=a=b", "e="]).get()
        XCTAssertEqual(r, ["BOSUN_DAYS": "MTWRF", "k": "a=b", "e": ""])
    }

    func testBadArgsRefused() {
        for bad in [["nope"], ["=v"], ["a=1", "a=2"]] {
            if case .success = StandIn.parseArgs(bad) { XCTFail("accepted \(bad)") }
        }
    }

    func testClosedList() {
        XCTAssertEqual(StandIn.parseClosed("a, b,,c"), ["a", "b", "c"])
        XCTAssertEqual(StandIn.parseClosed(""), [])
    }

    func testOutcomesAndLines() {
        let run = StandIn.outcome(.run(["bosun", "refresh"]))
        XCTAssertEqual(run, StandIn.Outcome(state: .done, result: "would run: bosun refresh"))
        XCTAssertEqual(StandIn.line("refresh", run!), "refresh: done (would run: bosun refresh)")
        XCTAssertEqual(StandIn.outcome(.expire)?.state, .expired)
        let bad = StandIn.outcome(.refuse("nope"))
        XCTAssertEqual(bad, StandIn.Outcome(state: .failed, result: "nope"))
        XCTAssertEqual(StandIn.line("stop", bad!), "stop: failed (nope)")
        XCTAssertNil(StandIn.outcome(.ignore))
        XCTAssertEqual(StandIn.skippedLine("update"), "update: skipped (another poller took it)")
    }

    func testStuckUndecodableAndPositive() {
        XCTAssertEqual(StandIn.stuckLine("stop", id: "cmd-1", "offline"), "stop: stuck running (cmd-1: offline)")
        XCTAssertEqual(StandIn.undecodableLine("cmd-2"), "skipped: undecodable cmd-2")
        XCTAssertEqual(StandIn.positive("2.5"), 2.5)
        for bad in ["0", "-1", "x", "nan", "inf", ""] { XCTAssertNil(StandIn.positive(bad), bad) }
    }
}
