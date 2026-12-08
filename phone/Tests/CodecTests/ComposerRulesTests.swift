import XCTest

@testable import BosunCodec

final class ComposerRulesTests: XCTestCase {
  func testSendNeedsWordsAndNothingInTheWay() {
    XCTAssertFalse(ComposerRules.canSend(text: "  \n", refusal: nil, busy: false))
    XCTAssertTrue(ComposerRules.canSend(text: "Fix it", refusal: nil, busy: false))
    XCTAssertFalse(ComposerRules.canSend(text: "/clear", refusal: "it can't start with /", busy: false))
    XCTAssertFalse(ComposerRules.canSend(text: "Fix it", refusal: nil, busy: true))
  }

  func testTheCountShowsOnlyNearTheLimit() {
    XCTAssertNil(ComposerRules.count(1_599, limit: 2_000))
    XCTAssertEqual(ComposerRules.count(1_600, limit: 2_000), "1,600 / 2,000")
    XCTAssertEqual(ComposerRules.count(2_100, limit: 2_000), "2,100 / 2,000")
    XCTAssertNil(ComposerRules.count(5, limit: 0))
  }

  func testTheFieldGrowsLessAsTheTextGrowsLarger() {
    XCTAssertEqual(ComposerRules.lines(accessibility: false, largest: false), 8)
    XCTAssertEqual(ComposerRules.lines(accessibility: true, largest: false), 4)
    XCTAssertEqual(ComposerRules.lines(accessibility: true, largest: true), 2)
  }
}
