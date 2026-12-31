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

  /// Appearance is the last section of Settings, a lazy list: below the fold (the permission rows are taller while
  /// not asked, with their Allow), the picker is not in the tree at all until it is scrolled to.
  private func appearancePicker(_ app: XCUIApplication) -> XCUIElement {
    let picker = app.segmentedControls["settings-appearance"]
    XCTAssertTrue(app.buttons["settings-done"].firstMatch.waitForExistence(timeout: 10), "Settings is open")
    var attempts = 0
    while !(picker.exists && picker.isHittable), attempts < 10 {
      app.swipeUp(velocity: .slow)
      attempts += 1
    }
    XCTAssertTrue(picker.exists && picker.isHittable, "could not scroll to Appearance")
    return picker
  }

  private func choose(_ app: XCUIApplication, _ label: String) {
    let picker = appearancePicker(app)
    picker.buttons[label].tap()
    XCTAssertTrue(picker.buttons[label].isSelected, "\(label) is not selected")
  }

  /// The sheet's leading margin, beside the grouped rows, as a fraction of the screen's width: at the screen's edge
  /// on an iPhone, where the sheet takes the whole width; inside the sheet an iPad centres over a dimmed backdrop.
  private func sheetMargin(_ app: XCUIApplication) -> CGFloat {
    let sheet = app.navigationBars["Settings"].frame
    let width = app.windows.firstMatch.frame.width
    guard sheet.minX > 1, width > 0 else { return 0.015 }
    return (sheet.minX + 6) / width
  }

  private func closeSettings(_ app: XCUIApplication) {
    app.buttons["settings-done"].firstMatch.tap()
    XCTAssertTrue(app.staticTexts["Nothing waiting"].waitForExistence(timeout: 10))
  }

  /// Whether the phone itself is dark, by Apple's Settings, which has no appearance of its own.
  private func phoneIsDark() -> Bool {
    let settings = XCUIApplication(bundleIdentifier: "com.apple.Preferences")
    settings.launch()
    defer { settings.terminate() }
    XCTAssertTrue(settings.navigationBars.firstMatch.waitForExistence(timeout: 20), "Settings didn't open")
    return XCUIScreen.main.screenshot().image.cgImage.flatMap(Shade.brightness).map(Shade.dark.holds) ?? false
  }

  func testSystemIsTheDefault() {
    let app = launchSettings()
    XCTAssertTrue(appearancePicker(app).buttons["System"].isSelected)
    closeSettings(app)
    assertGround(Ground.light, "Waiting, System on a light phone")
  }

  func testDarkOnALightPhoneReachesTheSheetAndTheScreens() {
    let app = launchSettings()
    choose(app, "Dark")
    // The sheet itself, at its leading margin beside the grouped rows.
    assertGround(Ground.dark, "Settings, Dark on a light phone", across: sheetMargin(app), down: 0.6)
    closeSettings(app)
    assertGround(Ground.dark, "Waiting, Dark on a light phone")
  }

  /// Needs a phone that is really dark. An iOS 27 Simulator just made takes the setter below, reports it back and
  /// stays light until it has been restarted once. Apple's Settings says which it is, so an app that doesn't follow a
  /// dark phone fails here and isn't skipped.
  func testLightOnADarkPhoneThenSystemAgain() throws {
    XCUIDevice.shared.appearance = .dark
    try XCTSkipUnless(
      phoneIsDark(), "the phone stayed light: restart the Simulator (simctl shutdown, boot), run again")
    let app = launchSettings()
    choose(app, "Light")
    assertGround(Ground.light, "Settings, Light on a dark phone", across: sheetMargin(app), down: 0.6)
    choose(app, "System")
    assertGround(Ground.dark, "Settings, System on a dark phone", across: sheetMargin(app), down: 0.6)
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
