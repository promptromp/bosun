// Every tab's empty screen sits on bosun's ground (`Palette.ground`), as its list does, in light and dark: the
// system's empty-state view brings no background of its own, and the screen behind it is white or black.
import XCTest

@MainActor
final class GroundUITests: XCTestCase {
  override func setUp() {
    continueAfterFailure = false
  }

  /// The demo with nothing at all: no requests, no Macs, no History.
  private func launch(_ tab: String, _ shade: Shade) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunDemoEmpty", "-bosunTab", tab] + shade.arguments
    app.launch()
    return app
  }

  private func emptyScreens(_ expected: [Int], _ shade: Shade) {
    let waiting = launch("waiting", shade)
    XCTAssertTrue(waiting.staticTexts["Nothing waiting"].waitForExistence(timeout: 10))
    assertGround(expected, "Waiting, nothing waiting, \(shade.rawValue)")
    waiting.terminate()
    let history = launch("history", shade)
    XCTAssertTrue(history.staticTexts["No answers yet"].waitForExistence(timeout: 10))
    assertGround(expected, "History, no answers yet, \(shade.rawValue)")
    history.terminate()
    let macs = launch("macs", shade)
    XCTAssertTrue(macs.descendants(matching: .any)["macs-empty"].firstMatch.waitForExistence(timeout: 10))
    assertGround(expected, "Macs, none yet, \(shade.rawValue)")
  }

  func testEmptyScreensAreOnTheGroundInLight() { emptyScreens(Ground.light, .light) }

  func testEmptyScreensAreOnTheGroundInDark() { emptyScreens(Ground.dark, .dark) }
}
