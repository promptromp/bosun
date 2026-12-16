// Send diagnostics at the foot of Diagnostics' Status page (task:2026-12-16/jwtfnb). Demo mode sends nothing, so a
// press ends failed: the line says why, the button offers another try, and Share and Copy carry the same text out.
import XCTest

@MainActor
final class DiagnosticsSendUITests: XCTestCase {
  override func setUp() {
    continueAfterFailure = false
  }

  func testAFailedSendOffersShareAndCopy() {
    let app = XCUIApplication()
    // -bosunDemoDiagnostics presses the button once the page is up and scrolls it into view.
    app.launchArguments = ["-bosunDemo", "-bosunTab", "diagnostics", "-bosunDemoDiagnostics"]
    app.launch()
    let line = app.staticTexts["diagnostics-line"]
    XCTAssertTrue(line.waitForExistence(timeout: 30), "the press ends with a line under the button")
    XCTAssertFalse(line.label.isEmpty)
    XCTAssertEqual(app.buttons["send-diagnostics"].label, "Send diagnostics again")
    XCTAssertTrue(app.buttons["copy-diagnostics"].exists, "Copy offered once it did not get through")
    XCTAssertTrue(app.descendants(matching: .any)["share-diagnostics"].exists, "and Share")
    app.buttons["copy-diagnostics"].tap()
    let copied = expectation(
      for: NSPredicate(format: "label == %@", "Copied"), evaluatedWith: app.buttons["copy-diagnostics"])
    wait(for: [copied], timeout: 5)
  }
}
