// Screenshots for Review Focus 4. With BOSUN_SHOTS_DIR set (TEST_RUNNER_ prefix, see `phone/build.sh uitest`)
// each is also written there as task-6-<screen>-<variant>.png; always attached to the result bundle.
import XCTest

@MainActor
final class ShotUITests: XCTestCase {
  override func setUp() { continueAfterFailure = false }

  /// What the app is launched in and every picture is checked for: light until a test calls `dark()`.
  private var shade = Shade.light

  private func dark() { shade = .dark }

  private func launch(_ extra: [String]) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "waiting"] + extra + shade.arguments
    app.launch()
    return app
  }

  private static let big = [
    "-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL",
  ]

  private func scroll(_ app: XCUIApplication, to element: XCUIElement) {
    // A list builds its rows lazily: swipe until the element exists and can be tapped.
    _ = element.waitForExistence(timeout: 3)
    var attempts = 0
    while !(element.exists && element.isHittable), attempts < 15 {
      app.swipeUp(velocity: .slow)
      attempts += 1
    }
    XCTAssertTrue(element.exists && element.isHittable, "could not scroll to \(element)")
  }

  /// Nudges the list by short drags until the element sits in the upper middle of the screen, clear of
  /// both bars, so its whole row can be seen.
  private func center(_ app: XCUIApplication, element: XCUIElement) {
    let height = app.windows.firstMatch.frame.height
    for _ in 0..<12 {
      let centerY = element.frame.midY
      if centerY > height * 0.3, centerY < height * 0.45 { return }
      let from = app.coordinate(
        withNormalizedOffset: CGVector(dx: 0.5, dy: centerY > height * 0.45 ? 0.7 : 0.4))
      let to = app.coordinate(
        withNormalizedOffset: CGVector(dx: 0.5, dy: centerY > height * 0.45 ? 0.6 : 0.5))
      from.press(forDuration: 0.1, thenDragTo: to)
    }
  }

  private func shot(_ name: String, suffix: String, task: Int = 6) {
    let screenshot = XCUIScreen.main.screenshot()
    let attachment = XCTAttachment(screenshot: screenshot)
    attachment.name = "task-\(task)-\(name)-\(suffix)"
    attachment.lifetime = .keepAlways
    add(attachment)
    if let dir = ProcessInfo.processInfo.environment["BOSUN_SHOTS_DIR"], !dir.isEmpty {
      try? screenshot.pngRepresentation.write(
        to: URL(fileURLWithPath: dir).appendingPathComponent("task-\(task)-\(name)-\(suffix).png"))
    }
    assertShade(shade, screenshot, "\(name)-\(suffix)")
  }

  private var envSuffix: String? {
    let suffix = ProcessInfo.processInfo.environment["BOSUN_SHOT_SUFFIX"]
    return (suffix?.isEmpty ?? true) ? nil : suffix
  }

  func testDefaultSize() {
    let suffix = envSuffix ?? "default"
    let app = launch([])
    XCTAssertTrue(app.buttons["approve-ask-demo-approve"].waitForExistence(timeout: 10))
    shot("waiting", suffix: suffix)
    // The Working section, scrolled into view: its last line, since its first row counts as hittable under the
    // tab bar and stopped the scroll before the section showed.
    scroll(app, to: app.staticTexts["working-idle"])
    shot("waiting-working", suffix: suffix)
    app.terminate()
    let open = launch(["-bosunOpen", "ask-demo-choice-rec"])
    XCTAssertTrue(open.buttons["request-voice"].waitForExistence(timeout: 10))
    shot("request-rec", suffix: suffix)
    open.terminate()
    let approve = launch(["-bosunOpen", "ask-demo-approve"])
    XCTAssertTrue(approve.buttons["request-approve"].waitForExistence(timeout: 10))
    shot("request-approve", suffix: suffix)
  }

  func testWaitingDark() {
    dark()
    let app = launch([])
    XCTAssertTrue(app.buttons["approve-ask-demo-approve"].waitForExistence(timeout: 10))
    shot("waiting", suffix: "default-dark")
    scroll(app, to: app.staticTexts["working-idle"])
    shot("waiting-working", suffix: "default-dark")
    app.terminate()
    // A request's page, a Form: on bosun's ground as Waiting is, not the system's black.
    let open = launch(["-bosunOpen", "ask-demo-choice-rec"])
    XCTAssertTrue(open.buttons["request-voice"].waitForExistence(timeout: 10))
    shot("request-rec", suffix: "default-dark")
    open.terminate()
    let approve = launch(["-bosunOpen", "ask-demo-approve"])
    XCTAssertTrue(approve.buttons["request-approve"].waitForExistence(timeout: 10))
    shot("request-approve", suffix: "default-dark")
  }

  func testAccessibilitySize() {
    let app = launch(Self.big)
    XCTAssertTrue(app.otherElements["row-ask-demo-approve"].waitForExistence(timeout: 10))
    shot("waiting", suffix: "xxxl")
    scroll(app, to: app.buttons["working-Work-api"])
    shot("waiting-working", suffix: "xxxl")
    app.terminate()
    app.launch()
    scroll(app, to: app.buttons["recommended-ask-demo-choice-rec"])
    center(app, element: app.buttons["recommended-ask-demo-choice-rec"])
    shot("waiting-star", suffix: "xxxl")
    // The recommendation above the button: its label shrinks to one line, the option is cut to two, More follows.
    center(app, element: app.staticTexts["recommendation-ask-demo-choice-rec"])
    shot("waiting-recommendation", suffix: "xxxl")
    app.terminate()

    let open = launch(Self.big + ["-bosunOpen", "ask-demo-choice-rec"])
    XCTAssertTrue(open.navigationBars["Request"].waitForExistence(timeout: 10))
    scroll(open, to: open.buttons["option-2"])
    shot("request-options", suffix: "xxxl")
    scroll(open, to: open.buttons["request-send"])
    shot("request-mic-text", suffix: "xxxl")
  }

  // MARK: Task 7: History

  private func historyShots(_ variant: String, extra: [String]) {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "history"] + extra + shade.arguments
    app.launch()
    let first = app.descendants(matching: .any)["history-ask-demo-h1"].firstMatch
    XCTAssertTrue(first.waitForExistence(timeout: 10))
    shot("history", suffix: variant, task: 7)
    // Further down: the rest of the days (twice at the large size, which shows fewer rows).
    for step in 1...3 {
      app.swipeUp(velocity: .slow)
      app.swipeUp(velocity: .slow)
      shot("history-\(step)", suffix: variant, task: 7)
    }
    app.terminate()

    let page = XCUIApplication()
    page.launchArguments = ["-bosunDemo", "-bosunTab", "history"] + extra + shade.arguments
    page.launch()
    XCTAssertTrue(
      page.descendants(matching: .any)["history-ask-demo-h1"].firstMatch.waitForExistence(timeout: 10))
    page.descendants(matching: .any)["history-ask-demo-h1"].firstMatch.tap()
    XCTAssertTrue(page.navigationBars["Request"].waitForExistence(timeout: 5))
    shot("history-page", suffix: variant, task: 7)
    page.terminate()
  }

  func testHistoryDefault() { historyShots(envSuffix ?? "default", extra: []) }
  func testHistoryDark() {
    dark()
    historyShots("default-dark", extra: [])
  }
  func testHistoryAccessibility() { historyShots("xxxl", extra: Self.big) }
  func testHistoryAccessibilityDark() {
    dark()
    historyShots("xxxl-dark", extra: Self.big)
  }

  // MARK: Task 8: Settings

  private func settingsShots(_ variant: String, extra: [String]) {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "settings"] + extra + shade.arguments
    app.launch()
    XCTAssertTrue(
      app.descendants(matching: .any)["settings-show-card"].firstMatch.waitForExistence(timeout: 10))
    shot("settings", suffix: variant, task: 8)
    for step in 1...5 {
      app.swipeUp(velocity: .slow)
      app.swipeUp(velocity: .slow)
      shot("settings-\(step)", suffix: variant, task: 8)
    }
  }

  func testSettingsDefault() { settingsShots("default", extra: []) }
  func testSettingsDark() {
    dark()
    settingsShots("default-dark", extra: [])
  }
  func testSettingsAccessibility() { settingsShots("xxxl", extra: Self.big) }
  func testSettingsAccessibilityDark() {
    dark()
    settingsShots("xxxl-dark", extra: Self.big)
  }

  // MARK: Task 10: the card

  private func cardShots(_ variant: String, extra: [String]) {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "diagnostics"] + extra + shade.arguments
    app.launch()
    let segment = app.segmentedControls.buttons["Card"]
    XCTAssertTrue(segment.waitForExistence(timeout: 10))
    segment.tap()
    XCTAssertTrue(app.descendants(matching: .any)["card-preview"].firstMatch.waitForExistence(timeout: 5))
    shot("card", suffix: variant, task: 10)
    // The long recommendation's button, in view and whole.
    let star = app.buttons["card-recommended"].firstMatch
    scroll(app, to: star)
    shot("card-choice", suffix: variant, task: 10)
  }

  func testCardDefault() { cardShots("default", extra: []) }
  func testCardDark() {
    dark()
    cardShots("default-dark", extra: [])
  }
  func testCardAccessibility() { cardShots("xxxl", extra: Self.big) }
  func testCardAccessibilityDark() {
    dark()
    cardShots("xxxl-dark", extra: Self.big)
  }
}
