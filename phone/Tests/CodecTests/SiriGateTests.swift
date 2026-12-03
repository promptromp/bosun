import XCTest

@testable import BosunCodec

final class SiriGateTests: XCTestCase {
    func testSwitchOnAndLockedRefusesWithTheReply() {
        XCTAssertEqual(SiriGate.refusal(for: .approve, approveNeedsFaceID: true, protectedDataAvailable: false),
                       "Approvals need Face ID. Say “Securely approve in bosun”.")
        XCTAssertEqual(SiriGate.refusal(for: .answer, approveNeedsFaceID: true, protectedDataAvailable: false),
                       "Unlock your iPhone to answer bosun.")
    }

    func testSwitchOffAndLockedDoesNotRefuse() {
        for intent in [SiriGate.Intent.approve, .answer] {
            XCTAssertNil(SiriGate.refusal(for: intent, approveNeedsFaceID: false, protectedDataAvailable: false))
        }
    }

    func testUnlockedNeverRefuses() {
        for intent in [SiriGate.Intent.approve, .answer] {
            XCTAssertNil(SiriGate.refusal(for: intent, approveNeedsFaceID: true, protectedDataAvailable: true))
            XCTAssertNil(SiriGate.refusal(for: intent, approveNeedsFaceID: false, protectedDataAvailable: true))
        }
    }
}
