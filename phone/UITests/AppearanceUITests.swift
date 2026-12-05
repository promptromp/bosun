// Settings' Appearance: System (the phone's), Light or Dark for the app's own screens, its sheets included, from
// the moment it is chosen and at the next launch.
import XCTest

@MainActor
final class AppearanceUITests: XCTestCase {
  override func setUp() {
    continueAfterFailure = false
    XCUIDevice.shared.appearance = .light
  }

  override func tearDown() {
    XCUIDevice.shared.appearance = .light
  }

  /// The empty demo (Waiting shows "Nothing waiting", on the ground), with Settings open.
  private func launchSettings(_ extra: [String] = []) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunDemoEmpty", "-bosunTab", "settings"] + extra
    app.launch()
    return app
  }

  private func choose(_ app: XCUIApplication, _ label: String) {
    let picker = app.segmentedControls["settings-appearance"]
    XCTAssertTrue(picker.waitForExistence(timeout: 10))
    var attempts = 0
    while !picker.isHittable, attempts < 10 {
      app.swipeUp(velocity: .slow)
      attempts += 1
    }
    picker.buttons[label].tap()
    XCTAssertTrue(picker.buttons[label].isSelected, "\(label) is not selected")
  }

  private func closeSettings(_ app: XCUIApplication) {
    app.buttons["settings-done"].firstMatch.tap()
    XCTAssertTrue(app.staticTexts["Nothing waiting"].waitForExistence(timeout: 10))
  }

  func testSystemIsTheDefault() {
    let app = launchSettings()
    let picker = app.segmentedControls["settings-appearance"]
    XCTAssertTrue(picker.waitForExistence(timeout: 10))
    XCTAssertTrue(picker.buttons["System"].isSelected)
    closeSettings(app)
    assertGround(Ground.light, "Waiting, System on a light phone")
  }

  func testDarkOnALightPhoneReachesTheSheetAndTheScreens() {
    let app = launchSettings()
    choose(app, "Dark")
    // The sheet itself, at its leading margin beside the grouped rows.
    assertGround(Ground.dark, "Settings, Dark on a light phone", across: 0.015, down: 0.6)
    closeSettings(app)
    assertGround(Ground.dark, "Waiting, Dark on a light phone")
  }

  func testLightOnADarkPhoneThenSystemAgain() {
    XCUIDevice.shared.appearance = .dark
    let app = launchSettings()
    choose(app, "Light")
    assertGround(Ground.light, "Settings, Light on a dark phone", across: 0.015, down: 0.6)
    choose(app, "System")
    assertGround(Ground.dark, "Settings, System on a dark phone", across: 0.015, down: 0.6)
    closeSettings(app)
    assertGround(Ground.dark, "Waiting, System on a dark phone")
  }

  /// `-bosunAppearance dark`: the demo starts with Dark already chosen, as a real launch reads it from its file.
  func testAChoiceMadeEarlierHoldsFromTheFirstScreen() {
    let app = XCUIApplication()
    app.launchArguments = [
      "-bosunDemo", "-bosunDemoEmpty", "-bosunTab", "waiting", "-bosunAppearance", "dark",
    ]
    app.launch()
    XCTAssertTrue(app.staticTexts["Nothing waiting"].waitForExistence(timeout: 10))
    assertGround(Ground.dark, "Waiting at launch, Dark chosen earlier on a light phone")
  }
}
