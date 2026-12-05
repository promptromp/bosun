// Settings' "Show the card" is a setting, on by default, not a mirror of whether a card is up (demo mode, whose App
// Group folder starts empty at each launch, so the default shows; it is saved as the other card switches are).
import XCTest

@MainActor
final class SettingsCardUITests: XCTestCase {
  private let onNote =
    "Shows what's waiting on the Lock Screen. Swipe it away for now: it comes back with the next new request, once "
    + "bosun is open."
  private let offNote = "No card on the Lock Screen, also not from Siri or Shortcuts."

  override func setUp() {
    continueAfterFailure = false
  }

  private func launch() -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "settings"]
    app.launch()
    XCTAssertTrue(app.switches["settings-show-card"].firstMatch.waitForExistence(timeout: 10))
    return app
  }

  private func isOn(_ app: XCUIApplication) -> Bool {
    (app.switches["settings-show-card"].firstMatch.value as? String) == "1"
  }

  /// The switch itself, not its row: a tap on the row's middle can miss the control.
  private func flip(_ app: XCUIApplication) {
    let toggle = app.switches["settings-show-card"].firstMatch
    toggle.coordinate(withNormalizedOffset: CGVector(dx: 0.95, dy: 0.5)).tap()
  }

  func testTheSwitchIsOnByDefaultAndSaysWhatItDoes() {
    let app = launch()
    XCTAssertTrue(isOn(app), "on by default")
    XCTAssertEqual(app.staticTexts["settings-card-note"].label, onNote)
    flip(app)
    XCTAssertFalse(isOn(app))
    XCTAssertEqual(app.staticTexts["settings-card-note"].label, offNote)
    flip(app)
    XCTAssertTrue(isOn(app))
    XCTAssertEqual(app.staticTexts["settings-card-note"].label, onNote)
  }
}
