import XCTest

@testable import BosunCodec

final class ComposerRulesTests: XCTestCase {
  func testSendNeedsWordsOrAPhotoAndNothingInTheWay() {
    XCTAssertFalse(ComposerRules.canSend(text: "  \n", attachments: 0, refusal: nil, busy: false))
    XCTAssertTrue(ComposerRules.canSend(text: "Fix it", attachments: 0, refusal: nil, busy: false))
    XCTAssertTrue(ComposerRules.canSend(text: "", attachments: 1, refusal: nil, busy: false), "a photo alone")
    XCTAssertFalse(
      ComposerRules.canSend(text: "/clear", attachments: 0, refusal: "it can't start with /", busy: false))
    XCTAssertFalse(ComposerRules.canSend(text: "Fix it", attachments: 0, refusal: nil, busy: true))
  }

  func testTheCountShowsOnlyNearTheLimit() {
    XCTAssertNil(ComposerRules.count(1_599, limit: 2_000))
    XCTAssertEqual(ComposerRules.count(1_600, limit: 2_000), "1,600 / 2,000")
    XCTAssertEqual(ComposerRules.count(2_100, limit: 2_000), "2,100 / 2,000")
    XCTAssertNil(ComposerRules.count(5, limit: 0))
  }
}
