// The Macs tab, a Mac's page and the command sheet in demo mode (no iCloud). With BOSUN_SHOTS_DIR set (see
// `phone/build.sh uitest`) each screenshot is also written there as task-12-<what>-<variant>.png.
import XCTest

@MainActor
final class MacsUITests: XCTestCase {
  override func setUp() {
    continueAfterFailure = false
    XCUIDevice.shared.appearance = .light
  }

  override func tearDown() {
    XCUIDevice.shared.appearance = .light
  }

  private static let big = [
    "-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL",
  ]

  private func dark() {
    XCUIDevice.shared.appearance = .dark
    XCTAssertEqual(XCUIDevice.shared.appearance, .dark)
  }

  private func launch(_ extra: [String] = []) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "macs"] + extra
    app.launch()
    return app
  }

  private func element(_ app: XCUIApplication, _ id: String) -> XCUIElement {
    app.descendants(matching: .any)[id].firstMatch
  }

  /// A list builds its rows lazily: swipes up until the element exists.
  private func reveal(_ app: XCUIApplication, _ element: XCUIElement) {
    var attempts = 0
    while !element.exists, attempts < 8 {
      app.swipeUp(velocity: .slow)
      attempts += 1
    }
    XCTAssertTrue(element.exists, "could not reach \(element)")
  }

  private func shot(_ name: String, _ variant: String) {
    let screenshot = XCUIScreen.main.screenshot()
    let attachment = XCTAttachment(screenshot: screenshot)
    attachment.name = "task-12-\(name)-\(variant)"
    attachment.lifetime = .keepAlways
    add(attachment)
    if let dir = ProcessInfo.processInfo.environment["BOSUN_SHOTS_DIR"], !dir.isEmpty {
      try? screenshot.pngRepresentation.write(
        to: URL(fileURLWithPath: dir).appendingPathComponent("task-12-\(name)-\(variant).png"))
    }
  }

  private func scrollShots(_ app: XCUIApplication, _ name: String, _ variant: String, pages: Int) {
    for page in 1...pages {
      app.swipeUp(velocity: .slow)
      app.swipeUp(velocity: .slow)
      shot("\(name)-\(page)", variant)
    }
  }

  // MARK: The list

  private func listShots(_ variant: String, extra: [String]) {
    let app = launch(extra)
    XCTAssertTrue(element(app, "mac-Home").waitForExistence(timeout: 10))
    shot("macs", variant)
    scrollShots(app, "macs", variant, pages: extra.isEmpty ? 1 : 3)
  }

  func testListDefault() { listShots("default", extra: []) }
  func testListDark() {
    dark()
    listShots("default-dark", extra: [])
  }
  func testListAccessibility() { listShots("xxxl", extra: Self.big) }
  func testListAccessibilityDark() {
    dark()
    listShots("xxxl-dark", extra: Self.big)
  }

  func testListRowsSayWhoIsWaiting() {
    let app = launch()
    let home = element(app, "mac-Home")
    XCTAssertTrue(home.waitForExistence(timeout: 10))
    XCTAssertTrue(home.label.contains("Home"))
    XCTAssertTrue(home.label.contains("Last request"), home.label)
    XCTAssertTrue(home.label.contains("2 waiting"), home.label)
    XCTAssertTrue(home.label.contains("orchestrator"), home.label)
    // A Mac that has sent no request says so.
    XCTAssertTrue(element(app, "mac-Studio").label.contains("No requests yet"))
  }

  func testTapOpensThePage() {
    let app = launch()
    element(app, "mac-Home").tap()
    XCTAssertTrue(element(app, "mac-state").waitForExistence(timeout: 5))
    XCTAssertTrue(element(app, "mac-state").label.hasPrefix("Running since"), element(app, "mac-state").label)
    XCTAssertTrue(app.navigationBars["Home"].exists)
  }

  // MARK: A Mac's page

  private func pageShots(_ name: String, mac: String, variant: String, extra: [String], pages: Int = 3) {
    let app = launch(["-bosunOpenMac", mac] + extra)
    XCTAssertTrue(element(app, "mac-state").waitForExistence(timeout: 10))
    shot("page-\(name)", variant)
    scrollShots(app, "page-\(name)", variant, pages: pages)
  }

  func testPagesDefault() {
    for (name, mac) in [
      ("current", "Home"), ("update", "Work"), ("outdated", "Lab"), ("stopped", "Cabin"),
      ("password", "Studio"), ("unknown", "Attic"),
    ] {
      pageShots(name, mac: mac, variant: "default", extra: [], pages: 2)
    }
  }

  func testPasswordPageDarkAndLarge() {
    pageShots("password", mac: "Studio", variant: "xxxl", extra: Self.big, pages: 4)
  }

  func testPasswordPageDark() {
    dark()
    pageShots("password", mac: "Studio", variant: "default-dark", extra: [])
  }

  func testPasswordPageLargeDark() {
    dark()
    pageShots("password", mac: "Studio", variant: "xxxl-dark", extra: Self.big, pages: 4)
  }

  func testLargeScenarioPages() {
    pageShots("outdated", mac: "Lab", variant: "xxxl", extra: Self.big, pages: 4)
    pageShots("unknown", mac: "Attic", variant: "xxxl", extra: Self.big, pages: 4)
  }

  /// The schedule rows, one short swipe per shot, so every row can be seen whole.
  func testScheduleRowsDefault() {
    let app = launch(["-bosunOpenMac", "Home"])
    XCTAssertTrue(element(app, "mac-state").waitForExistence(timeout: 10))
    XCTAssertTrue(app.buttons["day-M"].exists)
    shot("schedule-1", "default")
    app.swipeUp(velocity: .slow)
    shot("schedule-2", "default")
  }

  func testScheduleRowsAccessibility() {
    let app = launch(["-bosunOpenMac", "Home"] + Self.big)
    XCTAssertTrue(element(app, "mac-state").waitForExistence(timeout: 10))
    for page in 1...8 {
      shot("schedule-\(page)", "xxxl")
      app.swipeUp(velocity: .slow)
    }
  }

  func testAccessibilityDaysAreFullNamesWithACheck() {
    let app = launch(["-bosunOpenMac", "Home"] + Self.big)
    XCTAssertTrue(element(app, "mac-state").waitForExistence(timeout: 10))
    reveal(app, app.buttons["day-M"])
    XCTAssertEqual(app.buttons["day-M"].label, "Monday")
    XCTAssertEqual(app.buttons["day-M"].value as? String, "on")
    XCTAssertGreaterThanOrEqual(app.buttons["day-M"].frame.height, 44)
  }

  func testStandardDaysAreAtLeast44Points() {
    let app = launch(["-bosunOpenMac", "Home"])
    XCTAssertTrue(app.buttons["day-W"].waitForExistence(timeout: 10))
    XCTAssertGreaterThanOrEqual(app.buttons["day-W"].frame.height, 44)
    XCTAssertGreaterThanOrEqual(app.buttons["day-W"].frame.width, 44)
    XCTAssertEqual(app.buttons["day-W"].label, "Wednesday")
  }

  func testPasswordDisablesDaysAndStartButNotAwakeOrLogin() {
    let app = launch(["-bosunOpenMac", "Studio"])
    XCTAssertTrue(element(app, "password-note").waitForExistence(timeout: 10))
    XCTAssertTrue(element(app, "password-note").label.hasPrefix("Needs your Mac's password"))
    XCTAssertFalse(app.buttons["day-M"].isEnabled)
    XCTAssertFalse(app.buttons["schedule-BOSUN_START_TIME"].isEnabled)
    XCTAssertTrue(app.buttons["schedule-BOSUN_AWAKE_UNTIL"].isEnabled)
    XCTAssertTrue(app.switches["schedule-login"].isEnabled)
  }

  func testUnknownFieldsAreDashesAndDisabled() {
    let app = launch(["-bosunOpenMac", "Attic"])
    XCTAssertTrue(element(app, "mac-state").waitForExistence(timeout: 10))
    XCTAssertFalse(app.buttons["day-M"].isEnabled)
    XCTAssertFalse(app.buttons["schedule-BOSUN_START_TIME"].isEnabled)
    XCTAssertFalse(app.buttons["schedule-BOSUN_AWAKE_UNTIL"].isEnabled)
    XCTAssertFalse(app.buttons["schedule-login"].isEnabled)
    XCTAssertTrue(app.buttons["schedule-login"].label.contains("—"), app.buttons["schedule-login"].label)
    XCTAssertFalse(app.switches["schedule-login"].exists, "no toggle showing a made-up off")
    reveal(app, app.buttons["action-stop"])
    XCTAssertFalse(app.buttons["action-refresh"].isEnabled)
    XCTAssertFalse(app.buttons["action-stop"].isEnabled)
    XCTAssertTrue(app.buttons["schedule-BOSUN_START_TIME"].label.contains("—"))
  }

  func testOutdatedPageOffersTheRestart() {
    let app = launch(["-bosunOpenMac", "Lab"])
    XCTAssertTrue(element(app, "agent-outdated").waitForExistence(timeout: 10))
    XCTAssertTrue(app.buttons["action-refresh"].isEnabled)
  }

  func testUpdateAndStartButtonsFollowTheStatus() {
    let work = launch(["-bosunOpenMac", "Work"])
    XCTAssertTrue(work.buttons["action-update"].waitForExistence(timeout: 10))
    XCTAssertEqual(work.buttons["action-update"].label, "Update to v2026.12.02")
    work.terminate()
    let cabin = launch(["-bosunOpenMac", "Cabin"])
    XCTAssertTrue(element(cabin, "mac-state").waitForExistence(timeout: 10))
    reveal(cabin, cabin.buttons["action-start"])
    XCTAssertFalse(cabin.buttons["action-stop"].exists)
  }

  func testChangingDaysOffersTheChange() {
    let app = launch(["-bosunOpenMac", "Home"])
    XCTAssertTrue(app.buttons["day-S"].waitForExistence(timeout: 10))
    XCTAssertFalse(app.buttons["days-review"].exists)
    app.buttons["day-S"].tap()
    XCTAssertTrue(element(app, "days-review").waitForExistence(timeout: 3), app.debugDescription)
    element(app, "days-review").tap()
    XCTAssertTrue(element(app, "command-sentence").waitForExistence(timeout: 5))
    XCTAssertEqual(element(app, "command-sentence").label, "Home will change its schedule: days Mon–Sat.")
  }

  // MARK: The command sheet

  private func sheetShots(_ action: String, mac: String, variant: String, extra: [String]) {
    let app = launch(["-bosunOpenMac", mac, "-bosunOpenCommand", action] + extra)
    XCTAssertTrue(element(app, "command-sentence").waitForExistence(timeout: 10))
    // The sheet has stopped sliding up once its button can be tapped.
    let confirm = app.buttons["command-confirm"]
    let end = Date().addingTimeInterval(10)
    while !(confirm.exists && confirm.isHittable), Date() < end {
      RunLoop.current.run(until: Date().addingTimeInterval(0.2))
    }
    shot("sheet-\(action)", variant)
    if !extra.isEmpty {
      app.swipeUp(velocity: .slow)
      shot("sheet-\(action)-1", variant)
    }
  }

  func testSheetsDefault() {
    sheetShots("refresh", mac: "Lab", variant: "default", extra: [])
    sheetShots("update", mac: "Work", variant: "default", extra: [])
    sheetShots("stop", mac: "Home", variant: "default", extra: [])
    sheetShots("schedule", mac: "Home", variant: "default", extra: [])
    sheetShots("start", mac: "Cabin", variant: "default", extra: [])
  }

  func testSheetsDarkAndLarge() {
    sheetShots("update", mac: "Work", variant: "xxxl", extra: Self.big)
    sheetShots("schedule", mac: "Home", variant: "xxxl", extra: Self.big)
    dark()
    sheetShots("update", mac: "Work", variant: "default-dark", extra: [])
  }

  func testSheetSaysWhatItRuns() {
    let app = launch(["-bosunOpenMac", "Lab", "-bosunOpenCommand", "refresh"])
    XCTAssertTrue(element(app, "command-sentence").waitForExistence(timeout: 10))
    XCTAssertEqual(
      element(app, "command-sentence").label,
      "Lab will restart its idle windows on the new version of their agent.")
    XCTAssertTrue(
      element(app, "command-runs").label.contains("bosun refresh"), element(app, "command-runs").label)
    XCTAssertEqual(app.buttons["command-confirm"].label, "Restart with Face ID")
  }

  func testDemoModeRefusesToSend() {
    let app = launch(["-bosunOpenMac", "Home", "-bosunOpenCommand", "refresh"])
    let confirm = app.buttons["command-confirm"]
    XCTAssertTrue(confirm.waitForExistence(timeout: 10))
    shot("sheet-before-send", "default")
    confirm.tap()
    let error = element(app, "command-error")
    XCTAssertTrue(error.waitForExistence(timeout: 5))
    XCTAssertEqual(error.label, "Demo mode")
    XCTAssertFalse(element(app, "command-state").exists)
    shot("sheet-demo-refused", "default")
  }

  // MARK: Tell a window

  func testTellAWindowSheetRefusesASlashCommand() {
    let app = launch(["-bosunOpenMac", "Home"])
    XCTAssertTrue(element(app, "mac-state").waitForExistence(timeout: 10))
    let open = element(app, "tell-window-button")
    reveal(app, open)
    open.tap()
    let field = element(app, "message-text")
    XCTAssertTrue(field.waitForExistence(timeout: 10))
    XCTAssertTrue(element(app, "message-window").exists)
    XCTAssertEqual(element(app, "message-count").label, "0 / 2,000")
    XCTAssertFalse(element(app, "message-refusal").exists)
    XCTAssertFalse(app.buttons["command-confirm"].isEnabled)
    field.tap()
    field.typeText("/model")
    let refusal = element(app, "message-refusal")
    XCTAssertTrue(refusal.waitForExistence(timeout: 5))
    XCTAssertEqual(refusal.label, "a message can't start with /")
    XCTAssertEqual(element(app, "message-count").label, "6 / 2,000")
    XCTAssertFalse(app.buttons["command-confirm"].isEnabled)
    shot("tell-window-refused", "default")
  }

  func testTellAWindowSendsNothingInDemoMode() {
    let app = launch(["-bosunOpenMac", "Home"])
    XCTAssertTrue(element(app, "mac-state").waitForExistence(timeout: 10))
    let open = element(app, "tell-window-button")
    reveal(app, open)
    open.tap()
    let field = element(app, "message-text")
    XCTAssertTrue(field.waitForExistence(timeout: 10))
    field.tap()
    field.typeText("run the tests again")
    XCTAssertFalse(element(app, "message-refusal").exists)
    let confirm = app.buttons["command-confirm"]
    XCTAssertTrue(confirm.isEnabled)
    XCTAssertEqual(confirm.label, "Send with Face ID")
    app.keyboards.buttons["Return"].tap()
    confirm.tap()
    XCTAssertEqual(element(app, "command-error").label, "Demo mode")
    XCTAssertFalse(element(app, "command-state").exists)
    // The send was refused, so the sheet unlocks again (it locks from the press until the write is over).
    XCTAssertTrue(field.isEnabled)
    XCTAssertTrue(element(app, "message-window").isEnabled)
    XCTAssertTrue(confirm.isEnabled)
    field.tap()
    field.typeText("!")
    // 19 characters, the Return that closed the keyboard (a line break in this field), and the "!".
    XCTAssertEqual(element(app, "message-count").label, "21 / 2,000")
  }
}
