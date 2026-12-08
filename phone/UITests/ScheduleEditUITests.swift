// The Schedule section's Edit, in demo mode: the editor starts from what the Mac reported, Review stays off until
// something changed, the command sheet names only the change, Close closes the editor whole, and the Mac's password
// locks the days and the start time but not Awake until. With BOSUN_SHOTS_DIR set each screenshot is also written
// there as schedule-edit-<what>-<variant>.png.
import XCTest

@MainActor
final class ScheduleEditUITests: XCTestCase {
  override func setUp() {
    continueAfterFailure = false
    XCUIDevice.shared.appearance = .light
  }

  override func tearDown() {
    XCUIDevice.shared.appearance = .light
  }

  private static let big = [
    "-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL",
  ]

  private func element(_ app: XCUIApplication, _ id: String) -> XCUIElement {
    app.descendants(matching: .any)[id].firstMatch
  }

  /// A Mac's page, then its Schedule's Edit; returns once the editor shows.
  private func openEditor(_ mac: String, _ extra: [String] = []) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "macs", "-bosunOpenMac", mac] + extra
    app.launch()
    let edit = app.buttons["schedule-edit"]
    XCTAssertTrue(edit.waitForExistence(timeout: 10), app.debugDescription)
    edit.tap()
    XCTAssertTrue(app.buttons["edit-day-M"].waitForExistence(timeout: 5), app.debugDescription)
    return app
  }

  private func shot(_ name: String, _ variant: String) {
    let screenshot = XCUIScreen.main.screenshot()
    let attachment = XCTAttachment(screenshot: screenshot)
    attachment.name = "schedule-edit-\(name)-\(variant)"
    attachment.lifetime = .keepAlways
    add(attachment)
    if let dir = ProcessInfo.processInfo.environment["BOSUN_SHOTS_DIR"], !dir.isEmpty {
      try? screenshot.pngRepresentation.write(
        to: URL(fileURLWithPath: dir).appendingPathComponent("schedule-edit-\(name)-\(variant).png"))
    }
  }

  // MARK: Behaviour

  func testReviewNamesOnlyTheChangeAndCloseClosesTheEditor() {
    let app = openEditor("Home")
    let saturday = app.buttons["edit-day-S"]
    let review = app.buttons["schedule-review"]
    XCTAssertEqual(saturday.value as? String, "off")
    XCTAssertFalse(review.isEnabled, "nothing changed yet")
    saturday.tap()
    XCTAssertEqual(saturday.value as? String, "on")
    XCTAssertTrue(review.isEnabled)
    review.tap()
    XCTAssertTrue(element(app, "command-sentence").waitForExistence(timeout: 5))
    XCTAssertEqual(element(app, "command-sentence").label, "Home will change its schedule: days Mon–Sat.")
    XCTAssertTrue(app.buttons["command-confirm"].exists)
    app.buttons["Close"].tap()
    XCTAssertTrue(app.buttons["schedule-edit"].waitForExistence(timeout: 5))
    XCTAssertFalse(app.buttons["edit-day-S"].exists, "Close closed the editor, not only the command sheet")
    XCTAssertEqual(
      element(app, "day-S").value as? String, "off", "the page shows what the Mac reported, never the draft")
  }

  func testTurningADayBackIsNoChange() {
    let app = openEditor("Home")
    app.buttons["edit-day-S"].tap()
    app.buttons["edit-day-S"].tap()
    XCTAssertFalse(app.buttons["schedule-review"].isEnabled)
  }

  func testThePasswordLocksTheDaysAndTheStartButNotAwakeUntil() {
    let app = openEditor("Studio")
    XCTAssertTrue(element(app, "edit-password-note").label.hasPrefix("Needs your Mac's password"))
    XCTAssertFalse(app.buttons["edit-day-M"].isEnabled)
    XCTAssertEqual(app.buttons["edit-day-M"].value as? String, "on", "a locked day still says it is on")
    XCTAssertFalse(app.datePickers["edit-start"].exists, "the start time is shown, not offered")
    XCTAssertTrue(element(app, "edit-start").label.contains("8:30"), element(app, "edit-start").label)
    XCTAssertTrue(app.datePickers["edit-until"].exists)
    XCTAssertFalse(app.buttons["schedule-review"].isEnabled)
  }

  func testDaysAreAtLeast44Points() {
    let app = openEditor("Home")
    let wednesday = app.buttons["edit-day-W"]
    XCTAssertGreaterThanOrEqual(wednesday.frame.height, 44)
    XCTAssertGreaterThanOrEqual(wednesday.frame.width, 44)
    XCTAssertEqual(wednesday.label, "Wednesday")
  }

  // MARK: Screenshots

  private func shots(_ variant: String, extra: [String] = []) {
    let app = openEditor("Home", extra)
    shot("editor", variant)
    app.buttons["edit-day-S"].tap()
    app.buttons["schedule-review"].tap()
    XCTAssertTrue(element(app, "command-sentence").waitForExistence(timeout: 5))
    shot("review", variant)
  }

  func testShotsLight() { shots("light") }

  func testShotsDark() {
    XCUIDevice.shared.appearance = .dark
    shots("dark")
  }

  func testShotsLarge() {
    let app = openEditor("Home", Self.big)
    shot("editor", "xxxl")
    app.swipeUp(velocity: .slow)
    shot("editor-1", "xxxl")
  }

  func testShotsPassword() {
    _ = openEditor("Studio")
    shot("password", "light")
    XCUIDevice.shared.appearance = .dark
    shot("password", "dark")
  }
}
