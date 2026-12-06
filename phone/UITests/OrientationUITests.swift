// The app turns with an iPad, in every orientation, and stays upright on an iPhone (Info.plist's
// UISupportedInterfaceOrientations~ipad and UISupportedInterfaceOrientations). Run on an iPad simulator
// (`DEVICE='iPad Pro 13-inch (M5)' phone/build.sh uitest`) for the iPad tests, an iPhone one for the iPhone's; each
// skips on the other. A narrow window (Split View, a small Stage Manager window) is the app at `-bosunWidth 320`,
// since the Simulator cannot resize one. With BOSUN_SHOTS_DIR set, the iPad's screens are written there too.
import XCTest

@MainActor
final class OrientationUITests: XCTestCase {
  override func setUp() { continueAfterFailure = false }

  override func tearDown() { XCUIDevice.shared.orientation = .portrait }

  private var isPad: Bool { UIDevice.current.userInterfaceIdiom == .pad }

  private func launch(_ tab: String, _ extra: [String] = []) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", tab] + extra
    app.launch()
    return app
  }

  private func turn(_ app: XCUIApplication, to orientation: UIDeviceOrientation) {
    XCUIDevice.shared.orientation = orientation
    let window = app.windows.firstMatch
    let wide = NSPredicate { _, _ in window.frame.width > window.frame.height }
    let upright = NSCompoundPredicate(notPredicateWithSubpredicate: wide)
    expectation(for: orientation.isLandscape ? wide : upright, evaluatedWith: nil)
    waitForExpectations(timeout: 5)
  }

  private func shot(_ name: String) {
    let screenshot = XCUIScreen.main.screenshot()
    let attachment = XCTAttachment(screenshot: screenshot)
    attachment.name = "ipad-\(name)"
    attachment.lifetime = .keepAlways
    add(attachment)
    if let dir = ProcessInfo.processInfo.environment["BOSUN_SHOTS_DIR"], !dir.isEmpty {
      try? screenshot.pngRepresentation.write(
        to: URL(fileURLWithPath: dir).appendingPathComponent("ipad-\(name).png"))
    }
  }

  func testAnIPadTurnsWaitingToLandscapeAndBack() throws {
    try XCTSkipUnless(isPad, "an iPad's orientations")
    let app = launch("waiting")
    let approve = app.buttons["approve-ask-demo-approve"]
    XCTAssertTrue(approve.waitForExistence(timeout: 10))
    turn(app, to: .landscapeLeft)
    XCTAssertTrue(approve.isHittable, "a card's buttons in landscape")
    shot("waiting-landscape")
    turn(app, to: .landscapeRight)
    XCTAssertTrue(approve.isHittable)
    turn(app, to: .portrait)
    XCTAssertTrue(approve.isHittable)
  }

  func testAnIPadShowsHistoryInLandscape() throws {
    try XCTSkipUnless(isPad, "an iPad's orientations")
    let app = launch("history")
    XCTAssertTrue(app.navigationBars["History"].waitForExistence(timeout: 10))
    turn(app, to: .landscapeLeft)
    let row = app.descendants(matching: .any)["history-ask-demo-old-1"].firstMatch
    for _ in 0..<8 where !(row.exists && row.isHittable) { app.swipeUp() }
    XCTAssertTrue(row.isHittable, "an older request's row in landscape")
    shot("history-landscape")
    row.tap()
    XCTAssertTrue(app.staticTexts["page-body"].waitForExistence(timeout: 5), "its page in landscape")
    shot("request-landscape")
  }

  func testAnIPadShowsMacsInLandscape() throws {
    try XCTSkipUnless(isPad, "an iPad's orientations")
    let app = launch("macs")
    XCTAssertTrue(app.navigationBars["Macs"].waitForExistence(timeout: 10))
    turn(app, to: .landscapeRight)
    XCTAssertTrue(app.navigationBars["Macs"].isHittable)
    shot("macs-landscape")
  }

  /// The narrowest window iPadOS gives an app beside another: 320 points, narrower than any iPhone the app runs on.
  private static let narrow = ["-bosunWidth", "320"]

  private func scrollTo(_ element: XCUIElement, in app: XCUIApplication) {
    _ = element.waitForExistence(timeout: 5)
    for _ in 0..<12 where !(element.exists && element.isHittable) { app.swipeUp(velocity: .slow) }
    XCTAssertTrue(element.exists && element.isHittable, "could not scroll to \(element)")
  }

  /// Within the 320-point column, nothing cut off at its sides.
  private func assertInColumn(_ element: XCUIElement, _ app: XCUIApplication, _ what: String) {
    let window = app.windows.firstMatch.frame
    let left = window.midX - 160
    XCTAssertGreaterThanOrEqual(element.frame.minX, left - 1, "\(what) starts left of the column")
    XCTAssertLessThanOrEqual(element.frame.maxX, left + 321, "\(what) runs past the column")
  }

  func testAnIPadNarrowWindowKeepsTheCardsWhole() throws {
    try XCTSkipUnless(isPad, "an iPad's window")
    let app = launch("waiting", Self.narrow)
    let approve = app.buttons["approve-ask-demo-approve"]
    XCTAssertTrue(approve.waitForExistence(timeout: 10))
    XCTAssertTrue(approve.isHittable)
    assertInColumn(approve, app, "Approve")
    shot("narrow-waiting")
    let use = app.buttons["recommended-ask-demo-choice-rec"]
    scrollTo(use, in: app)
    assertInColumn(use, app, "Use recommended")
    let choose = app.buttons["choose-ask-demo-choice-rec"]
    assertInColumn(choose, app, "Choose…")
    // Side by side, Use recommended would be cut ("Use recomme…"): the answers stack instead, Choose… under it.
    XCTAssertGreaterThanOrEqual(choose.frame.minY, use.frame.maxY - 1, "Choose… sits under Use recommended")
    shot("narrow-choice")
    turn(app, to: .landscapeLeft)
    XCTAssertTrue(use.isHittable, "the narrow window in landscape")
  }

  func testAnIPadNarrowWindowShowsHistoryMacsAndSettings() throws {
    try XCTSkipUnless(isPad, "an iPad's window")
    let history = launch("history", Self.narrow)
    XCTAssertTrue(history.navigationBars["History"].waitForExistence(timeout: 10))
    let row = history.descendants(matching: .any)["history-ask-demo-old-1"].firstMatch
    scrollTo(row, in: history)
    shot("narrow-history")
    row.tap()
    XCTAssertTrue(history.staticTexts["page-body"].waitForExistence(timeout: 5))
    assertInColumn(history.staticTexts["page-body"], history, "the request's text")
    shot("narrow-request")
    history.terminate()
    let macs = launch("macs", Self.narrow)
    XCTAssertTrue(macs.navigationBars["Macs"].waitForExistence(timeout: 10))
    shot("narrow-macs")
    macs.terminate()
    let settings = launch("settings", Self.narrow)
    let done = settings.buttons["settings-done"].firstMatch
    XCTAssertTrue(done.waitForExistence(timeout: 10), "Settings opens in a narrow window")
    XCTAssertTrue(done.isHittable)
    shot("narrow-settings")
  }

  func testAnIPhoneStaysUpright() throws {
    try XCTSkipIf(isPad, "an iPhone's orientation")
    let app = launch("waiting")
    XCTAssertTrue(app.buttons["approve-ask-demo-approve"].waitForExistence(timeout: 10))
    XCUIDevice.shared.orientation = .landscapeLeft
    // Nothing to wait for if it stays: give a turn the time it would take, then look.
    let window = app.windows.firstMatch
    let turned = NSPredicate { _, _ in window.frame.width > window.frame.height }
    let turnedExpectation = expectation(for: turned, evaluatedWith: nil)
    turnedExpectation.isInverted = true
    wait(for: [turnedExpectation], timeout: 3)
  }
}
