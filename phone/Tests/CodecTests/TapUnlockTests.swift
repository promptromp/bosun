import XCTest

@testable import BosunCodec

final class TapUnlockTests: XCTestCase {
    private let t0 = Date(timeIntervalSince1970: 1_000_000)

    private func run(_ u: inout TapUnlock, from start: Date, count: Int = 7, step: TimeInterval = 0.2) -> [Bool] {
        (0..<count).map { u.tap(at: start.addingTimeInterval(Double($0) * step)) }
    }

    func testSevenQuickTapsToggleOnTheLast() {
        var u = TapUnlock()
        XCTAssertEqual(run(&u, from: t0), [false, false, false, false, false, false, true])
    }

    func testPauseRestartsTheCount() {
        var u = TapUnlock()
        for i in 0..<5 { XCTAssertFalse(u.tap(at: t0.addingTimeInterval(Double(i) * 0.2))) }
        // 3.1 s after the first tap: a new count starts, so six more taps are not enough.
        let later = t0.addingTimeInterval(3.1)
        XCTAssertEqual(run(&u, from: later, count: 6), [Bool](repeating: false, count: 6))
        XCTAssertTrue(u.tap(at: later.addingTimeInterval(1.5)))
    }

    func testSecondRunToggles() {
        var u = TapUnlock()
        XCTAssertTrue(run(&u, from: t0).last!)
        XCTAssertTrue(run(&u, from: t0.addingTimeInterval(10)).last!)
    }

    func testSlowTapsNeverToggle() {
        var u = TapUnlock()
        XCTAssertFalse(run(&u, from: t0, count: 20, step: 3.5).contains(true))
    }
}
