// A phone answer that never reached its window (demo mode, `-bosunDemoMiss`): the request comes back to Waiting
// as one at the Mac, says why, offers no answer, and History says the same under the answer.
import XCTest

@MainActor
final class MissedAnswerUITests: XCTestCase {
  private let line =
    "Didn't reach the window: bosun couldn't see this request on screen, so it stopped. Check it at the Mac."
  private let reason = "Didn't reach the window: bosun couldn't see this request on screen, so it stopped."

  override func setUp() {
    continueAfterFailure = false
  }

  private func launch() -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "waiting", "-bosunDemoMiss", "ask-demo-approve"]
    app.launch()
    return app
  }

  private func approveAndWaitForTheMiss(_ app: XCUIApplication) {
    XCTAssertTrue(
      app.buttons["approve-ask-demo-approve"].waitForExistence(timeout: 10), "answerable at first")
    app.buttons["approve-ask-demo-approve"].tap()
    let note = app.descendants(matching: .any)["at-mac-ask-demo-approve"].firstMatch
    XCTAssertTrue(note.waitForExistence(timeout: 10), "back in Waiting, at the Mac")
  }

  func testAMissedAnswerComesBackAtTheMac() {
    let app = launch()
    approveAndWaitForTheMiss(app)
    XCTAssertTrue(app.staticTexts[line].exists)
    for button in ["approve", "deny", "recommended", "choose"] {
      XCTAssertFalse(app.buttons["\(button)-ask-demo-approve"].exists, button)
    }
    app.staticTexts["title-ask-demo-approve"].tap()
    XCTAssertTrue(
      app.descendants(matching: .any)["request-at-mac"].firstMatch.waitForExistence(timeout: 5))
    XCTAssertEqual(app.staticTexts["request-at-mac-line"].label, line)
    for control in ["request-approve", "request-deny", "request-voice", "request-send"] {
      XCTAssertFalse(app.buttons[control].exists, control)
    }
  }

  func testHistorySaysTheAnswerMissed() {
    let app = launch()
    approveAndWaitForTheMiss(app)
    app.tab(.history).tap()
    XCTAssertTrue(app.navigationBars["History"].waitForExistence(timeout: 5))
    XCTAssertEqual(app.staticTexts["pill-ask-demo-approve"].label, "approve · the app")
    // The words, not the warning icon beside them: the Label gives both its identifier, and an iPad lists the
    // icon first.
    let missed = app.staticTexts.matching(identifier: "missed-ask-demo-approve").firstMatch
    XCTAssertTrue(missed.waitForExistence(timeout: 5))
    XCTAssertEqual(missed.label, reason)
    XCTAssertFalse(app.descendants(matching: .any)["missed-ask-demo-h1"].firstMatch.exists, "only the miss")
  }
}
