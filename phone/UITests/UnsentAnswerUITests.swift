// An answer the phone has not sent yet (demo mode, `-bosunDemoUnsent`: the demo's outbox never empties): the request
// stays in Waiting, "Not sent yet", with Send now and no second answer, on its row, its page and in History.
import XCTest

@MainActor
final class UnsentAnswerUITests: XCTestCase {
  private let line =
    "You answered \u{201C}approve\u{201D}, but bosun hasn't had it yet. The phone sends it when it gets through; "
    + "Send now tries again."

  override func setUp() {
    continueAfterFailure = false
  }

  private func launch() -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "waiting", "-bosunDemoUnsent"]
    app.launch()
    return app
  }

  private func approveAndSeeItUnsent(_ app: XCUIApplication) {
    XCTAssertTrue(
      app.buttons["approve-ask-demo-approve"].waitForExistence(timeout: 10), "answerable at first")
    app.buttons["approve-ask-demo-approve"].tap()
    let note = app.descendants(matching: .any)["unsent-ask-demo-approve"].firstMatch
    XCTAssertTrue(note.waitForExistence(timeout: 10), "still in Waiting, not sent yet")
  }

  func testAnUnsentAnswerStaysInWaiting() {
    let app = launch()
    approveAndSeeItUnsent(app)
    XCTAssertTrue(app.staticTexts[line].exists)
    for button in ["approve", "deny", "recommended", "choose"] {
      XCTAssertFalse(app.buttons["\(button)-ask-demo-approve"].exists, button)
    }
    // Send now tries again; the demo's outbox still cannot send, so it stays.
    let send = app.buttons["send-now-ask-demo-approve"]
    XCTAssertTrue(send.exists)
    send.tap()
    XCTAssertTrue(
      app.descendants(matching: .any)["unsent-ask-demo-approve"].firstMatch.waitForExistence(timeout: 5))
    app.staticTexts["title-ask-demo-approve"].tap()
    XCTAssertTrue(
      app.descendants(matching: .any)["request-unsent"].firstMatch.waitForExistence(timeout: 5))
    XCTAssertEqual(app.staticTexts["request-unsent-line"].label, line)
    XCTAssertTrue(app.buttons["request-send-now"].exists)
    for control in ["request-approve", "request-deny", "request-voice", "request-send"] {
      XCTAssertFalse(app.buttons[control].exists, control)
    }
  }

  /// The last save failed (`-bosunDemoSendFailure`: it timed out): the row and the page say why, and Send now stays.
  func testAFailedSaveSaysWhy() {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "waiting", "-bosunDemoUnsent", "-bosunDemoSendFailure"]
    app.launch()
    approveAndSeeItUnsent(app)
    let failed =
      "You answered \u{201C}approve\u{201D}, but it hasn't reached bosun: iCloud didn't answer within 30 seconds. "
      + "Send now tries again."
    XCTAssertTrue(app.staticTexts[failed].waitForExistence(timeout: 5))
    app.staticTexts["title-ask-demo-approve"].tap()
    XCTAssertTrue(app.staticTexts["request-unsent-line"].waitForExistence(timeout: 5))
    XCTAssertEqual(app.staticTexts["request-unsent-line"].label, failed)
    XCTAssertTrue(app.buttons["request-send-now"].isEnabled)
  }

  func testHistorySaysTheAnswerIsNotSentYet() {
    let app = launch()
    approveAndSeeItUnsent(app)
    app.tab(.history).tap()
    XCTAssertTrue(app.navigationBars["History"].waitForExistence(timeout: 5))
    XCTAssertEqual(app.staticTexts["pill-ask-demo-approve"].label, "approve · the app")
    let unsent = app.staticTexts.matching(identifier: "unsent-ask-demo-approve").firstMatch
    XCTAssertTrue(unsent.waitForExistence(timeout: 5))
    XCTAssertEqual(unsent.label, "Not sent yet: bosun hasn't had this answer.")
    XCTAssertFalse(
      app.descendants(matching: .any)["unsent-ask-demo-h1"].firstMatch.exists, "only the unsent one")
  }
}
