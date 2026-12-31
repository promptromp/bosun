// Drives the Simulator build in demo mode (its own store folder, fresh at each launch; no iCloud).
import XCTest

@MainActor
final class WaitingUITests: XCTestCase {
  override func setUp() {
    continueAfterFailure = false
  }

  private func launch(_ extra: [String] = []) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "waiting"] + extra
    app.launch()
    return app
  }

  private func row(_ app: XCUIApplication, _ id: String) -> XCUIElement { app.otherElements["row-\(id)"] }

  private func waitGone(_ element: XCUIElement) {
    let gone = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: element)
    XCTAssertEqual(XCTWaiter.wait(for: [gone], timeout: 8), .completed)
  }

  /// Polls until `condition` holds (the timeout is a failsafe only).
  private func waitUntil(_ what: String, line: UInt = #line, _ condition: () -> Bool) {
    let end = Date().addingTimeInterval(10)
    while !condition(), Date() < end { RunLoop.current.run(until: Date().addingTimeInterval(0.1)) }
    XCTAssertTrue(condition(), what, line: line)
  }

  /// A list builds its rows lazily and the cards are tall: swipe until the element is on screen, down the list
  /// first and then back up, since on a small screen (the iPhone SE) it may be above the screen as well.
  private func scroll(_ app: XCUIApplication, to element: XCUIElement, line: UInt = #line) {
    _ = element.waitForExistence(timeout: 3)
    var attempts = 0
    while !(element.exists && element.isHittable), attempts < 25 {
      if attempts < 10 { app.swipeUp(velocity: .slow) } else { app.swipeDown(velocity: .slow) }
      attempts += 1
    }
    XCTAssertTrue(element.exists && element.isHittable, "could not scroll to \(element)", line: line)
  }

  /// Taps "Show N more" and waits for the third card, which the fold hid.
  private func unfold(_ app: XCUIApplication) {
    let fold = app.buttons["waiting-fold"]
    scroll(app, to: fold)
    fold.tap()
    // The cards it shows come in above the fold; on a small screen (the iPhone SE) the fold was scrolled near the
    // top, so they are above the screen and the lazy list has not made them yet: back up to the third.
    let third = row(app, "ask-demo-choice-plain")
    var attempts = 0
    while !third.waitForExistence(timeout: 2), attempts < 6 {
      app.swipeDown(velocity: .slow)
      attempts += 1
    }
    XCTAssertTrue(third.exists, "the fold did not show the third card")
  }

  func testApproveRemovesTheRowAndLowersTheBadge() {
    let app = launch()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    waitForBadge(app, 5)
    app.buttons["approve-ask-demo-approve"].tap()
    waitGone(row(app, "ask-demo-approve"))
    waitForBadge(app, 4)
  }

  func testSwipeDismissRemovesTheRow() {
    let app = launch()
    // The plain choice is the third card, folded at first.
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    unfold(app)
    let rowElement = row(app, "ask-demo-choice-plain")
    scroll(app, to: rowElement)
    // From the title, clear of the card's buttons.
    app.staticTexts["title-ask-demo-choice-plain"].swipeLeft()
    app.buttons["Dismiss"].tap()
    waitGone(rowElement)
    waitForBadge(app, 4)
  }

  func testTypedAnswerOnTheRequestPageReturnsToWaiting() {
    let app = launch()
    XCTAssertTrue(app.staticTexts["title-ask-demo-approve"].waitForExistence(timeout: 10))
    app.staticTexts["title-ask-demo-approve"].tap()
    let field = app.textFields["request-text"]
    XCTAssertTrue(field.waitForExistence(timeout: 5))
    field.tap()
    field.typeText("ship it")
    app.buttons["request-send"].tap()
    XCTAssertTrue(app.navigationBars["Waiting"].waitForExistence(timeout: 5))
    waitGone(row(app, "ask-demo-approve"))
  }

  func testChooseOpensTheChoiceSheet() {
    let app = launch()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    unfold(app)
    let choose = app.buttons["choose-ask-demo-choice-plain"]
    scroll(app, to: choose)
    choose.tap()
    XCTAssertTrue(app.buttons["choice-option-1"].waitForExistence(timeout: 5))
    app.buttons["choice-option-1"].tap()
    waitGone(row(app, "ask-demo-choice-plain"))
  }

  /// The demo data has five requests and two working windows: two cards show, the rest are under the fold.
  func testHeadlineAndFold() {
    let app = launch()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    XCTAssertTrue(heading(app, "Needs you, 5").waitForExistence(timeout: 10))
    XCTAssertFalse(app.staticTexts["waiting-count"].exists, "no count line under the title")
    XCTAssertTrue(row(app, "ask-demo-choice-rec").exists)
    // "Show 3 more" says three cards are folded (a row missing from a lazy list proves nothing); after
    // unfolding the third one exists.
    let fold = app.buttons["waiting-fold"]
    scroll(app, to: fold)
    XCTAssertEqual(fold.label, "Show 3 more")
    fold.tap()
    scroll(app, to: row(app, "ask-demo-choice-plain"))
    scroll(app, to: row(app, "ask-demo-long"))
    let again = app.buttons["waiting-fold"]
    scroll(app, to: again)
    XCTAssertEqual(again.label, "Show fewer")
    again.tap()
    waitGone(row(app, "ask-demo-long"))
  }

  func testWhatHappensShowsTheEffect() {
    let app = launch()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    let effect = "Squash-merges PR #42 into main and deletes its branch. The release job does not run."
    XCTAssertTrue(app.staticTexts[effect].waitForExistence(timeout: 5))
  }

  /// The agent's own dialog: the card says it needs the Mac and offers no answer, here or on its page.
  func testAtMacCardHasNoAnswerButtons() {
    let app = launch()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    unfold(app)
    let card = row(app, "ask-demo-at-mac")
    scroll(app, to: card)
    let note = app.descendants(matching: .any)["at-mac-ask-demo-at-mac"].firstMatch
    XCTAssertTrue(note.exists)
    XCTAssertEqual(note.label, "Needs you at the Mac")
    XCTAssertTrue(
      app.staticTexts["Answer it at the Mac. bosun never answers this one for you."].exists)
    for button in ["approve", "deny", "recommended", "choose"] {
      XCTAssertFalse(app.buttons["\(button)-ask-demo-at-mac"].exists, button)
    }
    // Snooze stays; the page offers no answer either.
    XCTAssertTrue(app.buttons["snooze-ask-demo-at-mac"].exists)
    app.staticTexts["title-ask-demo-at-mac"].tap()
    XCTAssertTrue(
      app.descendants(matching: .any)["request-at-mac"].firstMatch.waitForExistence(timeout: 5))
    for control in ["request-approve", "request-deny", "request-voice", "request-send"] {
      XCTAssertFalse(app.buttons[control].exists, control)
    }
    XCTAssertFalse(app.textFields["request-text"].exists)
  }

  func testSnoozeHidesAndWakeBringsBack() {
    let app = launch()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    waitForBadge(app, 5)
    app.buttons["snooze-ask-demo-approve"].tap()
    let hour = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'In an hour'")).firstMatch
    XCTAssertTrue(hour.waitForExistence(timeout: 5))
    hour.tap()
    waitGone(row(app, "ask-demo-approve"))
    waitForBadge(app, 4)
    let snoozed = app.buttons["waiting-snoozed"]
    scroll(app, to: snoozed)
    XCTAssertEqual(snoozed.label, "Snoozed \u{00B7} 1")
    snoozed.tap()
    let wake = app.buttons["wake-ask-demo-approve"]
    XCTAssertTrue(wake.waitForExistence(timeout: 5))
    wake.tap()
    // The woken card comes back first, above where the list was scrolled to (a lazy list has no row off screen).
    app.tab(.waiting).tap()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    waitForBadge(app, 5)
  }

  /// Every request snoozed: the empty line still says how many are set aside, and so does the Snoozed row.
  func testNothingNeedsYouSaysHowManyAreSnoozed() {
    let app = launch()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    unfold(app)
    for id in [
      "ask-demo-approve", "ask-demo-choice-rec", "ask-demo-choice-plain", "ask-demo-long",
      "ask-demo-at-mac",
    ] {
      let snooze = app.buttons["snooze-\(id)"]
      scroll(app, to: snooze)
      snooze.tap()
      let first = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'In an hour'")).firstMatch
      XCTAssertTrue(first.waitForExistence(timeout: 5))
      first.tap()
      waitUntil("\(id) is snoozed") { !row(app, id).exists }
    }
    // Snoozing the last cards leaves a small screen (the iPhone SE) at the list's end, the line above it and so not
    // made: the tab's tap goes back to the top.
    app.tab(.waiting).tap()
    let nothing = app.staticTexts["waiting-nothing"]
    XCTAssertTrue(nothing.waitForExistence(timeout: 10))
    XCTAssertEqual(nothing.label, "Nothing needs you \u{00B7} 5 snoozed")
    let snoozed = app.buttons["waiting-snoozed"]
    scroll(app, to: snoozed)
    XCTAssertEqual(snoozed.label, "Snoozed \u{00B7} 5")
  }

  /// The demo's Macs report five windows that work or wait, one whose agent exited, which is listed last and counted
  /// with them, and one idle. The Lab's report is old.
  func testWorkingRows() {
    let app = launch()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    let api = app.buttons["working-Work-api"]
    scroll(app, to: api)
    XCTAssertTrue(api.label.hasPrefix("api, Work \u{00B7} running the tests"), api.label)
    let lab = app.buttons["working-Lab-orchestrator"]
    scroll(app, to: lab)
    XCTAssertTrue(lab.label.contains("waits at the Mac"), lab.label)
    XCTAssertTrue(lab.label.contains("as of"), lab.label)
    let waits = app.buttons["working-Home-api"]
    XCTAssertTrue(waits.label.contains("Home \u{00B7} waits on you"), waits.label)
    XCTAssertFalse(waits.label.contains("as of"), waits.label)
    let exited = app.buttons["working-Work-docs"]
    scroll(app, to: exited)
    XCTAssertTrue(exited.label.contains("exited"), exited.label)
    let idle = app.staticTexts["working-idle"]
    scroll(app, to: idle)
    XCTAssertEqual(idle.label, "1 idle")
    let heading = app.descendants(matching: .any)["working-heading"].firstMatch
    XCTAssertEqual(heading.label, "Working, 6")
  }

  /// A row that waits on you opens the fold and scrolls to its newest card.
  func testWaitsOnYouRowScrollsToItsCard() {
    let app = launch()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    let fold = app.buttons["waiting-fold"]
    scroll(app, to: fold)
    XCTAssertEqual(fold.label, "Show 3 more", "the third card is folded")
    let waits = app.buttons["working-Work-web"]
    scroll(app, to: waits)
    waits.tap()
    let card = row(app, "ask-demo-choice-plain")
    XCTAssertTrue(card.waitForExistence(timeout: 10))
    waitUntil("the card is on screen") { card.isHittable }
  }

  /// A row whose requests are all snoozed says so, and opens Snoozed.
  func testSnoozedWaitsOnYouRowOpensSnoozed() {
    let app = launch()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    unfold(app)
    let snooze = app.buttons["snooze-ask-demo-choice-plain"]
    scroll(app, to: snooze)
    snooze.tap()
    let hour = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'In an hour'")).firstMatch
    XCTAssertTrue(hour.waitForExistence(timeout: 5))
    hour.tap()
    waitGone(row(app, "ask-demo-choice-plain"))
    let waits = app.buttons["working-Work-web"]
    scroll(app, to: waits)
    XCTAssertTrue(waits.label.contains("waits on you \u{00B7} snoozed"), waits.label)
    waits.tap()
    XCTAssertTrue(app.buttons["wake-ask-demo-choice-plain"].waitForExistence(timeout: 5))
  }

  /// A working row opens its Mac's page.
  func testWorkingRowOpensTheMacPage() {
    let app = launch()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    let api = app.buttons["working-Work-api"]
    scroll(app, to: api)
    api.tap()
    XCTAssertTrue(app.navigationBars["Work"].waitForExistence(timeout: 5))
  }

  /// A working row's menu offers "Tell this window\u{2026}", which opens the sheet on that window; a waiting row's
  /// menu does not.
  func testWorkingRowMenuTellsItsWindow() {
    let app = launch()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    let waits = app.buttons["working-Work-web"]
    scroll(app, to: waits)
    waits.press(forDuration: 1.0)
    XCTAssertFalse(app.buttons["Tell this window\u{2026}"].exists, waits.label)
    let api = app.buttons["working-Work-api"]
    scroll(app, to: api)
    api.press(forDuration: 1.0)
    let tell = app.buttons["Tell this window\u{2026}"]
    XCTAssertTrue(tell.waitForExistence(timeout: 5))
    tell.tap()
    XCTAssertTrue(app.descendants(matching: .any)["message-text"].firstMatch.waitForExistence(timeout: 10))
    XCTAssertEqual(app.descendants(matching: .any)["message-window"].firstMatch.label, "Window, api")
  }

  func testMoreMenuDismisses() {
    let app = launch()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    app.buttons["more-ask-demo-approve"].tap()
    let dismiss = app.buttons["Dismiss"]
    XCTAssertTrue(dismiss.waitForExistence(timeout: 5))
    dismiss.tap()
    waitGone(row(app, "ask-demo-approve"))
    waitForBadge(app, 4)
  }

  func testAnsweredRequestAppearsInHistoryUnderToday() {
    let app = launch()
    XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
    app.buttons["approve-ask-demo-approve"].tap()
    waitGone(row(app, "ask-demo-approve"))
    app.tab(.history).tap()
    XCTAssertTrue(app.navigationBars["History"].waitForExistence(timeout: 5))
    let pill = app.staticTexts["pill-ask-demo-approve"]
    XCTAssertTrue(pill.waitForExistence(timeout: 5))
    XCTAssertEqual(pill.label, "approve · the app")
    XCTAssertTrue(app.staticTexts["Today"].exists)
    // The seeded outcomes read as specified (below the screen on an iPhone SE).
    scroll(app, to: app.staticTexts["Yesterday"])
    scroll(app, to: app.staticTexts["pill-ask-demo-h2"])
    XCTAssertEqual(app.staticTexts["pill-ask-demo-h2"].label, "dismissed")
    scroll(app, to: app.staticTexts["pill-ask-demo-h3"])
    XCTAssertEqual(app.staticTexts["pill-ask-demo-h3"].label, "closed on Home")
  }

  func testHistoryRowOpensTheReadOnlyPage() {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "history"]
    app.launch()
    let row = app.descendants(matching: .any)["history-ask-demo-h1"].firstMatch
    XCTAssertTrue(row.waitForExistence(timeout: 10))
    row.tap()
    XCTAssertTrue(app.navigationBars["Request"].waitForExistence(timeout: 5))
    XCTAssertTrue(app.staticTexts["Run the database migration?"].exists)
    XCTAssertTrue(app.staticTexts["approve · notification"].exists)
    XCTAssertFalse(app.buttons["request-approve"].exists)
    XCTAssertFalse(app.textFields["request-text"].exists)
  }
}

// The counts, read from the section headings (kept apart from the class, whose body would be over its length).
extension WaitingUITests {
  /// A section heading by its spoken label ("Needs you, 5", "Working, 2"), which carries the chip's count.
  fileprivate func heading(_ app: XCUIApplication, _ label: String) -> XCUIElement {
    app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", label)).firstMatch
  }

  /// `.badge` reaches the accessibility value after the view updates: wait for it. iOS 26.x's tab bar, and an
  /// iPad's floating bar, expose no badge in the accessibility tree at all (the value stays empty, whatever the wait),
  /// so there the Needs you heading's "Needs you, <n>" is waited for instead: its chip counts the same requests as
  /// the badge, which folded cards on screen no longer do.
  fileprivate func waitForBadge(_ app: XCUIApplication, _ count: Int, line: UInt = #line) {
    if ProcessInfo.processInfo.operatingSystemVersion.majorVersion == 26 || !app.hasTabBar {
      // The heading is a row of a lazy list: back at the top, where it is, if the test scrolled away (tapping the
      // selected tab scrolls its list up; a slow swipe if not, never one that pulls to refresh).
      let label = "Needs you, \(count)"
      var tries = 0
      while !heading(app, label).waitForExistence(timeout: 3), tries < 3 {
        if tries == 0 {
          app.tab(.waiting).tap()
        } else {
          app.collectionViews.firstMatch.swipeDown(velocity: .slow)
        }
        tries += 1
      }
      XCTAssertTrue(heading(app, label).exists, "expected the heading \(label)", line: line)
    } else {
      let tab = app.tab(.waiting)
      waitUntil("badge is \"\(tab.value ?? "nil")\", expected \(count)", line: line) {
        ((tab.value as? String) ?? "").hasPrefix("\(count)")
      }
    }
  }
}
