// The compose sheet's To chip with a long computer name (`BOSUN_DEMO_MAC_NAME`): the name stays on one line, cut in the
// middle, so the chip keeps its height at every text size, on an iPhone and an iPad, and VoiceOver reads the whole
// name. With BOSUN_SHOTS_DIR set, each case's sheet is written there as compose-to-<size>-<appearance>.png.
import XCTest

@MainActor
final class ComposeToUITests: XCTestCase {
  /// 39 characters, near the 40 a name is cut to (`MacTitle.maxLength`): too long for one line on any phone.
  private static let longName = "Sam's MacBook Pro M2 Max 14-inch (2023)"
  private static let largest = [
    "-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL",
  ]

  override func setUp() {
    continueAfterFailure = false
  }

  private func openSheet(appearance: String, _ extra: [String]) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments =
      [
        "-bosunDemo", "-bosunDemoCompose", "-bosunAppearance", appearance, "-bosunTab", "compose",
      ] + extra
    app.launchEnvironment["BOSUN_DEMO_MAC_NAME"] = Self.longName
    app.launch()
    let text = app.descendants(matching: .any)["compose-text"]
    // A cold simulator's first launch has dropped the sheet the launch opens (seen once on an iPad): open it by hand.
    if !text.waitForExistence(timeout: 10) { app.buttons["compose-open"].tap() }
    XCTAssertTrue(text.waitForExistence(timeout: 5), "the sheet is open")
    return app
  }

  private func checkChip(_ app: XCUIApplication, _ mode: String) {
    let chip = app.descendants(matching: .any)["compose-to"].firstMatch
    XCTAssertTrue(chip.waitForExistence(timeout: 5))
    XCTAssertEqual(chip.label, "To \(Self.longName)", "\(mode): VoiceOver reads the whole name")
    let toLabel = app.staticTexts["To"].firstMatch
    XCTAssertTrue(toLabel.exists)
    // One line: the chip is its 32-point minimum, or one line of its text (as tall as "To" beside it), never two.
    let oneLine = max(32, toLabel.frame.height * 1.5)
    XCTAssertLessThanOrEqual(
      chip.frame.height, oneLine + 1, "\(mode): the chip is \(chip.frame.height) tall, the name wrapped")
    let window = app.windows.firstMatch.frame
    XCTAssertLessThanOrEqual(chip.frame.maxX, window.maxX + 1, "\(mode): the chip runs off the screen")
    XCTAssertGreaterThanOrEqual(chip.frame.minX, window.minX - 1)
  }

  private func shot(_ name: String) {
    let screenshot = XCUIScreen.main.screenshot()
    let attachment = XCTAttachment(screenshot: screenshot)
    attachment.name = "compose-to-\(name)"
    attachment.lifetime = .keepAlways
    add(attachment)
    if let dir = ProcessInfo.processInfo.environment["BOSUN_SHOTS_DIR"], !dir.isEmpty {
      try? screenshot.pngRepresentation.write(
        to: URL(fileURLWithPath: dir).appendingPathComponent("compose-to-\(name).png"))
    }
  }

  func testALongNameStaysOnOneLine() {
    for appearance in ["light", "dark"] {
      for (size, extra) in [("default", [String]()), ("largest", Self.largest)] {
        let app = openSheet(appearance: appearance, extra)
        checkChip(app, "\(size), \(appearance)")
        shot("\(size)-\(appearance)")
        app.terminate()
      }
    }
  }

  /// The menu still lists the Macs by their whole names, and picking another moves the chip to it.
  func testTheMenuStillPicksAnotherMac() {
    let app = openSheet(appearance: "light", [])
    app.descendants(matching: .any)["compose-to"].firstMatch.tap()
    let work = app.buttons["Work"].firstMatch
    XCTAssertTrue(work.waitForExistence(timeout: 5), "the menu lists Work")
    XCTAssertTrue(app.buttons[Self.longName].firstMatch.exists, "the menu shows the long name whole")
    work.tap()
    XCTAssertTrue(
      app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "To Work")).firstMatch
        .waitForExistence(timeout: 5))
  }
}
