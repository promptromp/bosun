// A long command on Waiting, in demo mode (`-bosunDemoCommand`): the row offers only Review command, its page shows
// the whole command and Approve and Reject (Face ID is skipped in demo mode), and an answer takes it off Waiting.
// With BOSUN_SHOTS_DIR set, the row and the page are also written there as command-*.png.
import XCTest

@MainActor
final class CommandUITests: XCTestCase {
  private let id = "toolu-demo-whole:4242:session-a"

  override func setUp() { continueAfterFailure = false }

  private func launch(_ extra: [String] = []) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "waiting", "-bosunDemoCommand"] + extra
    app.launch()
    return app
  }

  private func shot(_ name: String) {
    let screenshot = XCUIScreen.main.screenshot()
    let attachment = XCTAttachment(screenshot: screenshot)
    attachment.name = "command-\(name)"
    attachment.lifetime = .keepAlways
    add(attachment)
    if let dir = ProcessInfo.processInfo.environment["BOSUN_SHOTS_DIR"], !dir.isEmpty {
      try? screenshot.pngRepresentation.write(
        to: URL(fileURLWithPath: dir).appendingPathComponent("command-\(name).png"))
    }
  }

  func testTheRowOffersOnlyReview() {
    let app = launch()
    let review = app.buttons["review-\(id)"]
    XCTAssertTrue(review.waitForExistence(timeout: 10))
    XCTAssertEqual(review.label, "Review command")
    XCTAssertFalse(app.buttons["approve-\(id)"].exists)
    XCTAssertFalse(app.buttons["deny-\(id)"].exists)
    shot("row")
    review.tap()
    XCTAssertTrue(app.navigationBars["Request"].waitForExistence(timeout: 10))
    XCTAssertTrue(app.staticTexts["request-command"].exists)
  }

  func testThePageShowsTheWholeCommandAndAnswersIt() {
    let app = launch(["-bosunOpen", id])
    XCTAssertTrue(app.navigationBars["Request"].waitForExistence(timeout: 10))
    let command = app.staticTexts["request-command"]
    XCTAssertTrue(command.exists)
    XCTAssertTrue(command.label.hasSuffix("| sort -n | head -20"), "the whole command, not the cut body")
    // Under the command: below the screen on an iPhone SE.
    let deny = app.buttons["request-deny"]
    var swipes = 0
    while !(deny.exists && deny.isHittable), swipes < 6 {
      app.swipeUp(velocity: .slow)
      swipes += 1
    }
    XCTAssertTrue(deny.label.contains("Reject"))
    XCTAssertFalse(app.buttons["request-voice"].exists)
    XCTAssertFalse(app.textFields["request-text"].exists || app.textViews["request-text"].exists)
    shot("request")
    app.buttons["request-approve"].tap()
    XCTAssertTrue(app.navigationBars["Waiting"].waitForExistence(timeout: 10))
    XCTAssertFalse(app.buttons["review-\(id)"].waitForExistence(timeout: 2))
  }
}
