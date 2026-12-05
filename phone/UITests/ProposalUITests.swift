// An orchestrator proposal on Waiting, in demo mode (`-bosunDemoProposal`): its subtitle under the title, Approve
// and Reject (never Deny), and a request page with no voice or typed answer, since bosun takes none for a proposal:
// only Other…, words sent to the orchestrator as a note, after which the request stays on Waiting saying so.
// With BOSUN_SHOTS_DIR set, the row and the page are also written there as proposal-*.png.
import XCTest

@MainActor
final class ProposalUITests: XCTestCase {
  private let id = "proposal:demo:0123456789abcdef"

  override func setUp() { continueAfterFailure = false }

  private func launch(_ extra: [String] = []) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "waiting", "-bosunDemoProposal"] + extra
    app.launch()
    return app
  }

  private func shot(_ name: String) {
    let screenshot = XCUIScreen.main.screenshot()
    let attachment = XCTAttachment(screenshot: screenshot)
    attachment.name = "proposal-\(name)"
    attachment.lifetime = .keepAlways
    add(attachment)
    if let dir = ProcessInfo.processInfo.environment["BOSUN_SHOTS_DIR"], !dir.isEmpty {
      try? screenshot.pngRepresentation.write(
        to: URL(fileURLWithPath: dir).appendingPathComponent("proposal-\(name).png"))
    }
  }

  func testTheRowShowsTheSubtitleAndSaysReject() {
    let app = launch()
    let subtitle = app.staticTexts["subtitle-\(id)"]
    XCTAssertTrue(subtitle.waitForExistence(timeout: 10))
    XCTAssertTrue(subtitle.label.contains("acme/exporter#103"))
    XCTAssertEqual(app.buttons["deny-\(id)"].label, "Reject")
    XCTAssertEqual(app.buttons["approve-\(id)"].label, "Approve")
    shot("row")
  }

  func testTheRequestPageOffersOnlyApproveAndReject() {
    let app = launch(["-bosunOpen", id])
    XCTAssertTrue(app.navigationBars["Request"].waitForExistence(timeout: 10))
    XCTAssertTrue(app.staticTexts["request-subtitle"].exists)
    XCTAssertTrue(app.buttons["request-deny"].label.contains("Reject"))
    XCTAssertFalse(app.buttons["request-voice"].exists)
    XCTAssertFalse(app.textFields["request-text"].exists || app.textViews["request-text"].exists)
    shot("request")
  }

  func testOtherSendsWordsAndTheRequestStays() {
    let app = launch(["-bosunOpen", id])
    let other = app.buttons["request-other"]
    XCTAssertTrue(other.waitForExistence(timeout: 10))
    other.tap()
    // A vertical TextField is a text view on recent iOS, a text field on older ones.
    let view = app.textViews["request-other-text"]
    let field = view.waitForExistence(timeout: 5) ? view : app.textFields["request-other-text"]
    XCTAssertTrue(field.exists)
    XCTAssertFalse(app.buttons["request-other-send"].isEnabled)
    field.tap()
    field.typeText("approve, but squash it first")
    shot("other")
    app.buttons["request-other-send"].tap()
    let note = app.staticTexts["note-\(id)"]
    XCTAssertTrue(note.waitForExistence(timeout: 10), "the row stays on Waiting and says what I wrote")
    XCTAssertTrue(note.label.contains("You wrote: approve, but squash it first"))
    XCTAssertTrue(app.buttons["approve-\(id)"].exists)
    shot("noted")
  }
}
