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
}
