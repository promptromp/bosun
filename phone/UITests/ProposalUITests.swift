// An orchestrator proposal on Waiting, in demo mode (`-bosunDemoProposal`): its subtitle under the title, Approve
// and Reject (never Deny), and a request page with no voice or typed answer, since bosun takes none for a proposal:
// only Other…, words sent to the orchestrator as a note, after which the request stays on Waiting saying so.
// Every Other… (the card's, and the Lock Screen card's or Live Activity's link, whichever tab is in front and also
// with the app in the background) opens the page with the box first and its field focused; its Send is a filled
// button on the action's navy, in light and dark.
// With BOSUN_SHOTS_DIR set, the row and the page are also written there as proposal-*.png.
import XCTest

@MainActor
final class ProposalUITests: XCTestCase {
  private let id = "proposal:demo:0123456789abcdef"

  override func setUp() { continueAfterFailure = false }

  private func launch(_ extra: [String] = [], tab: String = "waiting") -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", tab, "-bosunDemoProposal"] + extra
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

  /// The box open and its field focused: typing goes straight into it, with no tap on the field first.
  /// `before`: run once the field has the keyboard, before typing (a screenshot of Send while disabled).
  private func assertOtherBoxFocused(
    _ app: XCUIApplication, typing words: String, before: () -> Void = {}
  ) {
    XCTAssertTrue(app.navigationBars["Request"].waitForExistence(timeout: 10))
    let view = app.textViews["request-other-text"]
    let field = view.waitForExistence(timeout: 5) ? view : app.textFields["request-other-text"]
    XCTAssertTrue(field.exists, "the Other… box is open")
    XCTAssertTrue(field.isHittable, "the box is in sight, above the keyboard")
    let focused = NSPredicate(format: "hasKeyboardFocus == true")
    let wait = XCTNSPredicateExpectation(predicate: focused, object: field)
    XCTAssertEqual(XCTWaiter().wait(for: [wait], timeout: 5), .completed, "the field has the keyboard")
    XCTAssertFalse(app.buttons["request-other-send"].isEnabled, "Send waits for words")
    before()
    app.typeText(words)
    XCTAssertEqual(field.value as? String, words)
    let send = app.buttons["request-other-send"]
    XCTAssertTrue(send.isEnabled)
    XCTAssertGreaterThan(send.frame.width, app.frame.width / 2, "Send is a filled button across the row")
    let keyboard = app.keyboards.element
    let above = NSPredicate { _, _ in send.frame.maxY <= keyboard.frame.minY }
    let shown = XCTNSPredicateExpectation(predicate: above, object: nil)
    XCTAssertEqual(
      XCTWaiter().wait(for: [shown], timeout: 5), .completed, "Send is in sight, above the keyboard")
  }

  private var otherLink: URL {
    get throws { try XCTUnwrap(URL(string: "bosunpoc://other?askId=\(id)")) }
  }

  func testTheCardsOtherOpensThePageWithTheBoxOpen() {
    let app = launch()
    let other = app.buttons["other-\(id)"]
    XCTAssertTrue(other.waitForExistence(timeout: 10))
    XCTAssertEqual(other.label, "Other…")
    shot("row-other")
    other.tap()
    assertOtherBoxFocused(app, typing: "approve, but squash it first")
    shot("other-from-card")
  }

  /// The Lock Screen card's Other… is a link to the same place (ActivityKit does not run in the unsigned Simulator
  /// build, so the test opens the card's own link).
  func testTheLockScreenCardsOtherLinkOpensTheSamePlace() throws {
    let app = launch()
    XCTAssertTrue(app.buttons["other-\(id)"].waitForExistence(timeout: 10))
    app.open(try otherLink)
    assertOtherBoxFocused(app, typing: "why not rebase?")
  }

  /// The link opened while another tab is in front shows Waiting's page, not a page behind the tab.
  func testTheOtherLinkFromAnotherTabShowsWaiting() throws {
    let app = launch(tab: "history")
    XCTAssertTrue(app.navigationBars["History"].waitForExistence(timeout: 10))
    app.open(try otherLink)
    assertOtherBoxFocused(app, typing: "and the changelog?")
  }

  /// The link opened with the app in the background, as a tap on the Lock Screen or the Live Activity does: the
  /// keyboard still comes up once the app is in front.
  func testTheOtherLinkWithTheAppInTheBackground() throws {
    let app = launch()
    XCTAssertTrue(app.buttons["other-\(id)"].waitForExistence(timeout: 10))
    XCUIDevice.shared.press(.home)
    XCTAssertTrue(app.wait(for: .runningBackground, timeout: 10) || app.state == .runningBackgroundSuspended)
    app.open(try otherLink)
    assertOtherBoxFocused(app, typing: "ship it after lunch")
    shot("other-from-background")
  }

  /// Send under the box, in light and dark (the screenshots show it reads as a button in both).
  private func sendButton(_ variant: String) throws {
    let app = launch()
    XCTAssertTrue(app.buttons["other-\(id)"].waitForExistence(timeout: 10))
    app.open(try otherLink)
    assertOtherBoxFocused(app, typing: "approve, but squash it first") { shot("other-send-empty-\(variant)") }
    shot("other-send-\(variant)")
  }

  /// At the largest text size the request fills the screen and the box starts below it: the keyboard still comes up.
  func testTheOtherLinkAtTheLargestTextSize() throws {
    let app = launch(["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"])
    XCTAssertTrue(app.buttons["other-\(id)"].waitForExistence(timeout: 15))
    app.open(try otherLink)
    assertOtherBoxFocused(app, typing: "too long to read here")
    shot("other-largest-text")
  }

  func testOtherSendButtonLight() throws {
    XCUIDevice.shared.appearance = .light
    try sendButton("light")
  }

  func testOtherSendButtonDark() throws {
    XCUIDevice.shared.appearance = .dark
    defer { XCUIDevice.shared.appearance = .light }
    try sendButton("dark")
  }

  /// Swiping a row left shows Dismiss on its own red, in light and dark (the screenshots show it reads); the dark
  /// run also shows the row with Other….
  private func dismissSwipe(_ variant: String) {
    let app = launch()
    let other = app.buttons["other-\(id)"]
    XCTAssertTrue(other.waitForExistence(timeout: 10))
    shot("row-\(variant)")
    app.staticTexts["subtitle-\(id)"].swipeLeft()
    XCTAssertTrue(app.buttons["dismiss-\(id)"].waitForExistence(timeout: 5))
    shot("dismiss-swipe-\(variant)")
  }

  func testDismissSwipeActionLight() {
    XCUIDevice.shared.appearance = .light
    dismissSwipe("light")
  }

  func testDismissSwipeActionDark() {
    XCUIDevice.shared.appearance = .dark
    defer { XCUIDevice.shared.appearance = .light }
    dismissSwipe("dark")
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
