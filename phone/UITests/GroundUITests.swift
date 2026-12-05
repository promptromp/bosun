// Every tab's empty screen sits on bosun's ground (`Palette.ground`), as its list does, in light and dark: the
// system's empty-state view brings no background of its own, and the screen behind it is white or black.
import XCTest

@MainActor
final class GroundUITests: XCTestCase {
  override func setUp() {
    continueAfterFailure = false
    XCUIDevice.shared.appearance = .light
  }

  override func tearDown() {
    XCUIDevice.shared.appearance = .light
  }

  /// The demo with nothing at all: no requests, no Macs, no History.
  private func launch(_ tab: String) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunDemoEmpty", "-bosunTab", tab]
    app.launch()
    return app
  }

  private func emptyScreens(_ expected: [Int], _ mode: String) {
    let waiting = launch("waiting")
    XCTAssertTrue(waiting.staticTexts["Nothing waiting"].waitForExistence(timeout: 10))
    assertGround(expected, "Waiting, nothing waiting, \(mode)")
    waiting.terminate()
    let history = launch("history")
    XCTAssertTrue(history.staticTexts["No answers yet"].waitForExistence(timeout: 10))
    assertGround(expected, "History, no answers yet, \(mode)")
    history.terminate()
    let macs = launch("macs")
    XCTAssertTrue(macs.descendants(matching: .any)["macs-empty"].firstMatch.waitForExistence(timeout: 10))
    assertGround(expected, "Macs, none yet, \(mode)")
  }

  func testEmptyScreensAreOnTheGroundInLight() { emptyScreens(Ground.light, "light") }

  func testEmptyScreensAreOnTheGroundInDark() {
    XCUIDevice.shared.appearance = .dark
    emptyScreens(Ground.dark, "dark")
  }
}
