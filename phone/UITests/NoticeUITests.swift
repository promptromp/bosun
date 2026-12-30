// bosun's notice that an approval went to the wrong window (`-bosunDemoNotice`): nothing on its card or its page
// answers it or names the Mac, and a tap on its notification opens the Waiting list, whatever was open.
import UserNotifications
import XCTest

@MainActor
final class NoticeUITests: XCTestCase {
  private let notice = "notice:acme-api:3752e5471b0c7751"

  override func setUp() { continueAfterFailure = false }

  private func launch(_ extra: [String]) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunDemoNotice"] + extra
    app.launch()
    return app
  }

  // MARK: Its card and page

  /// What a request at the Mac says; the Working section's "waits at the Mac" is another window's state.
  private let atMac = NSPredicate(
    format: "label CONTAINS 'you at the Mac' OR label CONTAINS 'Answer it at the Mac'")

  func testItsCardInformsAndOffersNoAnswer() {
    let app = launch(["-bosunTab", "waiting"])
    let note = app.descendants(matching: .any)["notice-\(notice)"].firstMatch
    XCTAssertTrue(note.waitForExistence(timeout: 10))
    let words = NSPredicate(format: "label BEGINSWITH %@", "Your \"Approved all\" went to")
    XCTAssertTrue(app.staticTexts.matching(words).firstMatch.exists)
    XCTAssertFalse(app.descendants(matching: .any)["at-mac-\(notice)"].exists)
    XCTAssertEqual(app.descendants(matching: .any).matching(atMac).count, 0, "the folded list names no Mac")
    for button in ["approve", "deny", "recommended", "choose", "other", "review"] {
      XCTAssertFalse(app.buttons["\(button)-\(notice)"].exists, button)
    }
    app.staticTexts["title-\(notice)"].tap()
    XCTAssertTrue(app.descendants(matching: .any)["request-notice"].firstMatch.waitForExistence(timeout: 5))
    XCTAssertFalse(app.descendants(matching: .any)["request-at-mac"].exists)
    XCTAssertEqual(app.descendants(matching: .any).matching(atMac).count, 0)
    for control in ["request-approve", "request-deny", "request-voice", "request-send", "request-other"] {
      XCTAssertFalse(app.buttons[control].exists, control)
    }
  }

  /// In History a closed notice was needed no longer; it was not closed "on" a Mac, which other requests still say.
  func testClosedItReadsNoLongerNeededInHistory() {
    let app = launch(["-bosunTab", "history"])
    let closed = "notice:acme-web:9d0c1f7a52e846b3"
    let pill = app.descendants(matching: .any)["pill-\(closed)"].firstMatch
    XCTAssertTrue(pill.waitForExistence(timeout: 10))
    XCTAssertEqual(pill.label, "no longer needed")
    XCTAssertEqual(app.descendants(matching: .any)["pill-ask-demo-h3"].firstMatch.label, "closed on Home")
    app.descendants(matching: .any)["history-\(closed)"].firstMatch.tap()
    XCTAssertTrue(app.navigationBars["Request"].waitForExistence(timeout: 5))
    XCTAssertTrue(app.staticTexts["no longer needed"].firstMatch.waitForExistence(timeout: 5))
  }

  // MARK: Its notification

  /// Launches with `ask`'s notification armed and a page left open on Waiting, then the app on History.
  private func leftOnHistory(with ask: String) -> XCUIApplication {
    let app = launch(["-bosunTab", "waiting", "-bosunDemoAlert", ask])
    let other = app.staticTexts["title-ask-demo-approve"]
    XCTAssertTrue(other.waitForExistence(timeout: 10))
    other.tap()
    XCTAssertTrue(app.navigationBars["Request"].waitForExistence(timeout: 5))
    app.tab(.history).tap()
    XCTAssertTrue(app.navigationBars["History"].waitForExistence(timeout: 5))
    return app
  }

  /// Returns once the system's notification service answers, which took over a minute on a new simulator.
  private func notificationsAnswer() async {
    _ = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
  }

  /// Leaves the app and taps its notification in Notification Center.
  private func tapNotification(_ title: String, of app: XCUIApplication) {
    XCUIDevice.shared.press(.home)
    let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
    XCTAssertTrue(springboard.wait(for: .runningForeground, timeout: 10))
    let top = springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0))
    let bottom = springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.9))
    let alert = springboard.descendants(matching: .any)
      .matching(NSPredicate(format: "identifier == 'NotificationShortLookView' AND label CONTAINS %@", title))
      .firstMatch
    // One that arrives while Notification Center is open does not show in it: closed and opened again.
    for _ in 1...6 {
      top.press(forDuration: 0.1, thenDragTo: bottom)
      if alert.waitForExistence(timeout: 10) { break }
      XCUIDevice.shared.press(.home)
    }
    XCTAssertTrue(alert.exists, "the notification")
    alert.tap()
    // Notification Center answers some taps with a hint to slide it open instead, which is the same action.
    if !app.wait(for: .runningForeground, timeout: 5) {
      let left = alert.coordinate(withNormalizedOffset: CGVector(dx: 0.1, dy: 0.5))
      let right = alert.coordinate(withNormalizedOffset: CGVector(dx: 1, dy: 0.5))
      left.press(forDuration: 0.05, thenDragTo: right)
    }
    XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10), "opened by its notification")
  }

  func testItsNotificationOpensTheWaitingList() async {
    await notificationsAnswer()
    let app = leftOnHistory(with: notice)
    tapNotification("Approval in the wrong window", of: app)
    let list = app.navigationBars["Waiting"]
    XCTAssertTrue(list.waitForExistence(timeout: 10), "the list, not the page left open")
    XCTAssertTrue(app.staticTexts["title-\(notice)"].waitForExistence(timeout: 5))
  }

  func testItsNotificationClosesSettings() async {
    await notificationsAnswer()
    let app = launch(["-bosunTab", "settings", "-bosunDemoAlert", notice])
    let settings = app.navigationBars["Settings"]
    XCTAssertTrue(settings.waitForExistence(timeout: 10))
    tapNotification("Approval in the wrong window", of: app)
    XCTAssertTrue(settings.waitForNonExistence(timeout: 10), "Settings closed")
    XCTAssertTrue(app.staticTexts["title-\(notice)"].isHittable, "the list in front")
  }

  func testItsNotificationClosesACommandSheet() async {
    await notificationsAnswer()
    let app = launch([
      "-bosunTab", "macs", "-bosunOpenMac", "Lab", "-bosunOpenCommand", "refresh", "-bosunDemoAlert", notice,
    ])
    let sentence = app.descendants(matching: .any)["command-sentence"].firstMatch
    XCTAssertTrue(sentence.waitForExistence(timeout: 10))
    tapNotification("Approval in the wrong window", of: app)
    XCTAssertTrue(sentence.waitForNonExistence(timeout: 10), "the sheet closed")
    XCTAssertTrue(app.staticTexts["title-\(notice)"].isHittable, "the list in front")
  }

  func testAnotherRequestsNotificationLeavesTheTab() async {
    await notificationsAnswer()
    let app = leftOnHistory(with: "ask-demo-choice-plain")
    tapNotification("Which environment", of: app)
    XCTAssertTrue(app.navigationBars["History"].waitForExistence(timeout: 5), "as before")
    XCTAssertFalse(app.navigationBars["Waiting"].exists)
  }
}
