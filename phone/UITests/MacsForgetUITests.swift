// Forgetting a Mac in demo mode (no iCloud): the row's swipe action and the Mac page's button, each behind a
// confirmation, on every Mac. In the demo, Home reports now (green), Work is green with requests, and Attic last
// reported a day ago (grey).
import XCTest

@MainActor
final class MacsForgetUITests: XCTestCase {
  override func setUp() {
    continueAfterFailure = false
  }

  private func launch(_ extra: [String] = []) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "macs"] + extra
    app.launch()
    return app
  }

  /// A list builds its rows lazily: swipes up until the row exists.
  private func row(_ app: XCUIApplication, _ name: String) -> XCUIElement {
    let row = app.descendants(matching: .any)["mac-\(name)"].firstMatch
    var attempts = 0
    while !row.waitForExistence(timeout: 1), attempts < 8 {
      app.swipeUp(velocity: .slow)
      attempts += 1
    }
    XCTAssertTrue(row.exists, "no row for \(name)")
    return row
  }

  private func confirm(_ app: XCUIApplication) {
    let forget = app.sheets.buttons["Forget"].firstMatch
    XCTAssertTrue(forget.waitForExistence(timeout: 5), "no confirmation")
    forget.tap()
  }

  func testSwipeForgetsAGreyMac() {
    let app = launch()
    let attic = row(app, "Attic")
    attic.swipeLeft()
    let action = app.buttons["forget-Attic"]
    XCTAssertTrue(action.waitForExistence(timeout: 5))
    action.tap()
    confirm(app)
    XCTAssertTrue(attic.waitForNonExistence(timeout: 5), "Attic is still listed")
  }

  func testCancelKeepsTheMac() {
    let app = launch()
    let attic = row(app, "Attic")
    attic.swipeLeft()
    app.buttons["forget-Attic"].tap()
    let cancel = app.sheets.buttons["Cancel"].firstMatch
    if cancel.waitForExistence(timeout: 5) { cancel.tap() } else { app.tap() }
    XCTAssertTrue(attic.exists)
  }

  /// A live Mac can be forgotten too; the confirmation says it comes back with its next report.
  func testAGreenMacCanBeForgottenAndSaysItComesBack() {
    let app = launch()
    let home = row(app, "Home")
    home.swipeLeft()
    let action = app.buttons["forget-Home"]
    XCTAssertTrue(action.waitForExistence(timeout: 5), "no Forget on a green Mac")
    action.tap()
    let message =
      "Home is reporting now, so it comes back with its next report, within 5 minutes. To keep it away, turn its "
      + "relay off on that Mac."
    XCTAssertTrue(app.staticTexts[message].waitForExistence(timeout: 5))
    confirm(app)
    XCTAssertTrue(home.waitForNonExistence(timeout: 5), "Home is still listed")
  }

  func testThePageForgetsAndGoesBack() {
    let app = launch(["-bosunOpenMac", "Attic"])
    let button = app.buttons["mac-forget"]
    var attempts = 0
    while !button.waitForExistence(timeout: 1), attempts < 8 {
      app.swipeUp(velocity: .slow)
      attempts += 1
    }
    XCTAssertTrue(button.exists, "no Forget This Mac on Attic's page")
    button.tap()
    confirm(app)
    XCTAssertTrue(app.navigationBars["Macs"].waitForExistence(timeout: 5), "the page did not close")
    XCTAssertFalse(app.descendants(matching: .any)["mac-Attic"].firstMatch.waitForExistence(timeout: 2))
  }

  /// Work is green and has requests: its page offers Forget below the stop buttons, and the row goes, its requests
  /// notwithstanding.
  func testAMacWithRequestsIsForgottenFromItsPage() {
    let app = launch(["-bosunOpenMac", "Work"])
    XCTAssertTrue(app.navigationBars["Work"].waitForExistence(timeout: 5))
    let button = app.buttons["mac-forget"]
    var attempts = 0
    while !button.waitForExistence(timeout: 1), attempts < 8 {
      app.swipeUp(velocity: .slow)
      attempts += 1
    }
    XCTAssertTrue(button.exists, "no Forget This Mac on Work's page")
    let stop = app.buttons["action-stop-now"]
    XCTAssertLessThan(stop.frame.maxY, button.frame.minY, "Forget sits below the stop buttons")
    button.tap()
    confirm(app)
    XCTAssertTrue(app.navigationBars["Macs"].waitForExistence(timeout: 5), "the page did not close")
    XCTAssertFalse(app.descendants(matching: .any)["mac-Work"].firstMatch.waitForExistence(timeout: 2))
  }
}
