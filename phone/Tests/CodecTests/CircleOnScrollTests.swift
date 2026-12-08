import XCTest

@testable import BosunCodec

final class CircleOnScrollTests: XCTestCase {
  func testItGoesWhileTheListMovesTowardItsEnd() {
    XCTAssertFalse(CircleOnScroll.shown(true, moving: true, delta: 12))
    XCTAssertFalse(CircleOnScroll.shown(false, moving: true, delta: 3), "still going down: stays away")
  }

  func testItComesBackWhenTheScrollingStopsOrTurnsBack() {
    XCTAssertTrue(CircleOnScroll.shown(false, moving: false, delta: 0), "stopped")
    XCTAssertTrue(
      CircleOnScroll.shown(false, moving: false, delta: 40), "a jump with no scrolling, a row added")
    XCTAssertTrue(CircleOnScroll.shown(false, moving: true, delta: -8), "turned back toward the top")
  }

  func testATinyMovementChangesNothing() {
    XCTAssertFalse(CircleOnScroll.shown(false, moving: true, delta: 0.5))
    XCTAssertTrue(CircleOnScroll.shown(true, moving: true, delta: -0.5))
  }

  func testAPullPastEitherEndMovesNothing() {
    XCTAssertEqual(CircleOnScroll.offset(-140, top: -100, bottom: 900), -100, "pulled past the top")
    XCTAssertEqual(CircleOnScroll.offset(960, top: -100, bottom: 900), 900, "pulled past the end")
    XCTAssertEqual(CircleOnScroll.offset(300, top: -100, bottom: 900), 300)
    XCTAssertEqual(
      CircleOnScroll.offset(-120, top: -100, bottom: -300), -100, "content shorter than its view")
  }
}
