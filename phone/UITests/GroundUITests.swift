// Every tab's empty screen, and Diagnostics, sits on bosun's ground (`Palette.ground`), as its list does, in light and
// dark: the system's empty-state view brings no background of its own, and the screen behind it is white or black.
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

  /// Diagnostics' two pages that set no background of their own, and the strip of pages above them. The app is told its
  /// appearance (`Shade`), not the phone.
  private func diagnostics(_ expected: [Int], _ shade: Shade) {
    let mode = shade.rawValue
    for page in ["Log", "Card"] {
      let app = XCUIApplication()
      app.launchArguments =
        ["-bosunDemo", "-bosunTab", "diagnostics", "-bosunDiagnosticsPage", page] + shade.arguments
      app.launch()
      let strip = app.segmentedControls.firstMatch
      XCTAssertTrue(strip.waitForExistence(timeout: 10))
      let screen = app.windows.firstMatch.frame
      // In the margin at the leading edge, clear of the strip's control, the list's rows and the cards.
      let down = strip.frame.midY / screen.height
      assertGround(expected, "The strip, \(page), \(mode)", across: 0.015, down: down)
      assertGround(expected, "\(page), \(mode)", across: 0.015, down: 0.6)
      if page == "Card" { assertSampleCardShows(app, screen: screen, on: expected, mode) }
      app.terminate()
    }
  }

  /// A sample card's own colour, beside its last line, is not the page's: its edge can be seen.
  private func assertSampleCardShows(
    _ app: XCUIApplication, screen: CGRect, on ground: [Int], _ mode: String
  ) {
    let line = app.staticTexts["Nothing waiting."].firstMatch
    XCTAssertTrue(line.waitForExistence(timeout: 5))
    let card = Ground.sample(
      across: (line.frame.maxX + 20) / screen.width, down: line.frame.midY / screen.height)
    XCTAssertEqual(card.count, 3)
    XCTAssertFalse(Ground.matches(card, ground), "the sample card is \(card) on \(ground), \(mode)")
  }

  func testDiagnosticsIsOnTheGroundInLight() { diagnostics(Ground.light, .light) }

  func testDiagnosticsIsOnTheGroundInDark() { diagnostics(Ground.dark, .dark) }

  func testEmptyScreensAreOnTheGroundInLight() { emptyScreens(Ground.light, "light") }

  func testEmptyScreensAreOnTheGroundInDark() {
    XCUIDevice.shared.appearance = .dark
    emptyScreens(Ground.dark, "dark")
  }
}
