// Compose (`-bosunDemoCompose`): the button, the sheet, Send (demo mode skips Face ID and saves nothing), the toast and
// From you; an item's page with its thread and reply; a queued compose cancelled. With BOSUN_SHOTS_DIR set, each step's
// screen is written there as compose-<screen>-<appearance>.png.
import XCTest

@MainActor
final class ComposeUITests: XCTestCase {
  /// The app's own Appearance, chosen at launch: the screenshots' light or dark.
  private var appearance = "light"

  override func setUp() {
    continueAfterFailure = false
  }

  private func launch(tab: String = "waiting", _ extra: [String] = []) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments =
      ["-bosunDemo", "-bosunDemoCompose", "-bosunAppearance", appearance, "-bosunTab", tab] + extra
    app.launch()
    return app
  }

  /// The compose circle, over a tab's root screen.
  private func composeButton(_ app: XCUIApplication) -> XCUIElement { app.buttons["compose-open"] }

  private func scroll(_ app: XCUIApplication, to element: XCUIElement) {
    _ = element.waitForExistence(timeout: 3)
    var attempts = 0
    while !(element.exists && element.isHittable), attempts < 15 {
      app.swipeUp(velocity: .slow)
      attempts += 1
    }
    XCTAssertTrue(element.exists && element.isHittable, "could not scroll to \(element)")
  }

  /// Taps a hint chip once it is above the Send bar: on a small iPhone with the keyboard up, the bar covers the chips,
  /// and a tap at a covered chip's place lands on Send.
  private func tapHint(_ app: XCUIApplication, _ id: String) {
    let chip = app.buttons[id]
    let send = app.buttons["compose-send"]
    var attempts = 0
    while chip.frame.maxY > send.frame.minY - 4, attempts < 6 {
      app.scrollViews.firstMatch.swipeUp(velocity: .slow)
      attempts += 1
    }
    chip.tap()
  }

  private func shot(_ name: String) {
    let screenshot = XCUIScreen.main.screenshot()
    let suffix = appearance
    let attachment = XCTAttachment(screenshot: screenshot)
    attachment.name = "compose-\(name)-\(suffix)"
    attachment.lifetime = .keepAlways
    add(attachment)
    if let dir = ProcessInfo.processInfo.environment["BOSUN_SHOTS_DIR"], !dir.isEmpty {
      try? screenshot.pngRepresentation.write(
        to: URL(fileURLWithPath: dir).appendingPathComponent("compose-\(name)-\(suffix).png"))
    }
  }

  func testSendFromTheSheetShowsInFromYou() {
    let app = launch()
    composeButton(app).tap()
    let text = app.descendants(matching: .any)["compose-text"]
    XCTAssertTrue(text.waitForExistence(timeout: 5))
    XCTAssertFalse(app.buttons["compose-send"].isEnabled, "nothing to send yet")
    text.tap()
    text.typeText("Add a grand-total row to the invoice CSV export")
    tapHint(app, "compose-hint-task")
    XCTAssertEqual(
      app.staticTexts["compose-hint-note"].label, "A task: bosun files it and hands it to a window.")
    app.buttons["compose-send"].tap()
    let toast = app.descendants(matching: .any)["compose-toast"]
    XCTAssertTrue(toast.waitForExistence(timeout: 5))
    XCTAssertTrue(toast.label.contains("Sent to Home"), toast.label)
    XCTAssertFalse(text.exists, "the sheet closed at once")
    let heading = app.descendants(matching: .any)["from-you-heading"]
    scroll(app, to: heading)
    XCTAssertEqual(heading.label, "From you, 5")
  }

  func testTheSheetRefusesASlashCommand() {
    let app = launch(tab: "compose")
    let text = app.descendants(matching: .any)["compose-text"]
    XCTAssertTrue(text.waitForExistence(timeout: 5))
    text.tap()
    text.typeText("/clear")
    XCTAssertTrue(app.staticTexts["compose-refusal"].waitForExistence(timeout: 3))
    XCTAssertEqual(app.staticTexts["compose-refusal"].label, "it can't start with /")
    XCTAssertFalse(app.buttons["compose-send"].isEnabled)
  }

  func testAnItemsPageAndAReply() {
    let app = launch(["-bosunOpen", "task:2026-12-07/kyg4gd"])
    XCTAssertTrue(app.staticTexts["item-pill"].waitForExistence(timeout: 10))
    XCTAssertEqual(app.staticTexts["item-summary"].label, "handed to api \u{00B7} running the tests")
    XCTAssertTrue(app.descendants(matching: .any)["item-child-pr:acme/exporter#108"].exists)
    let reply = app.descendants(matching: .any)["reply-text"]
    reply.tap()
    reply.typeText("Add a test for a month with no invoices too")
    app.buttons["reply-send"].tap()
    XCTAssertTrue(
      app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "a month with no invoices too"))
        .firstMatch.waitForExistence(timeout: 5), "the reply shows in the thread while it is on its way")
  }

  func testAQueuedComposeCancelled() {
    let app = launch(["-bosunOpen", "pending"])
    let words = app.staticTexts["pending-words"]
    XCTAssertTrue(words.waitForExistence(timeout: 10))
    XCTAssertTrue(words.label.hasPrefix("queued \u{00B7} Lab last reported"), words.label)
    app.buttons["pending-cancel"].tap()
    let heading = app.descendants(matching: .any)["from-you-heading"]
    scroll(app, to: heading)
    XCTAssertEqual(heading.label, "From you, 3")
  }

  /// The circle opens the sheet and leaves you on the tab you were on, with Diagnostics showing too.
  func testTheButtonKeepsTheTab() {
    let app = launch(tab: "diagnostics")
    app.tab(.history).tap()
    composeButton(app).tap()
    XCTAssertTrue(app.descendants(matching: .any)["compose-text"].waitForExistence(timeout: 5))
    app.buttons["compose-cancel"].tap()
    XCTAssertTrue(app.tab(.history).isSelected, "back on History, not Waiting")
    shot("entry-diagnostics")
  }

  /// An item's page has no circle: it would cover the reply box, and compose belongs to the tabs' own screens.
  func testAnItemsPageHasNoButton() {
    let app = launch(["-bosunOpen", "task:2026-12-07/kyg4gd"])
    XCTAssertTrue(app.staticTexts["item-pill"].waitForExistence(timeout: 10))
    XCTAssertFalse(composeButton(app).exists)
    app.navigationBars.buttons.element(boundBy: 0).tap()
    XCTAssertTrue(composeButton(app).waitForExistence(timeout: 5), "back on Waiting, the circle is there")
  }

  /// The entry alone: Waiting with the circle.
  func testEntryShot() {
    let app = launch()
    XCTAssertTrue(composeButton(app).waitForExistence(timeout: 10))
    shot("entry")
  }

  /// The screenshots, light then dark (BOSUN_SHOTS_DIR).
  func testShots() {
    for chosen in ["light", "dark"] {
      appearance = chosen
      shots()
    }
  }

  private func shots() {
    var app = launch()
    XCTAssertTrue(composeButton(app).waitForExistence(timeout: 10))
    shot("entry")
    composeButton(app).tap()
    let text = app.descendants(matching: .any)["compose-text"]
    XCTAssertTrue(text.waitForExistence(timeout: 5))
    shot("sheet-empty")
    text.tap()
    text.typeText(
      "Add a grand-total row to the invoice CSV export, and make sure the API tests cover a month with no invoices."
    )
    tapHint(app, "compose-hint-task")
    _ = app.staticTexts["compose-hint-note"].waitForExistence(timeout: 2)
    shot("sheet-filled")
    app.buttons["compose-send"].tap()
    XCTAssertTrue(app.descendants(matching: .any)["compose-toast"].waitForExistence(timeout: 5))
    shot("toast")
    scroll(app, to: app.descendants(matching: .any)["from-you-item-Home-task:2026-12-07/w8xz2b"])
    shot("from-you")
    app = launch(["-bosunOpen", "task:2026-12-07/kyg4gd"])
    XCTAssertTrue(app.staticTexts["item-pill"].waitForExistence(timeout: 10))
    shot("item")
    let reply = app.descendants(matching: .any)["reply-text"]
    reply.tap()
    reply.typeText("Add a test for a month with no invoices too")
    app.buttons["reply-send"].tap()
    app.swipeUp(velocity: .slow)
    shot("item-reply")
    app = launch(["-bosunOpen", "pending"])
    XCTAssertTrue(app.staticTexts["pending-words"].waitForExistence(timeout: 10))
    shot("queued")
  }
}
