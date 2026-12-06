// History's own source (D3), in demo mode: History reads the older requests itself (`DemoData.olderAsks`, two
// pages), keeps each with its text past Waiting's day and past its old 30 days, says "not answered here" for one the
// phone saw no outcome of, and "Show older" reads the next page until nothing is left.
import XCTest

@MainActor
final class HistorySourceUITests: XCTestCase {
  override func setUp() { continueAfterFailure = false }

  private func launch() -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "history"]
    app.launch()
    XCTAssertTrue(app.navigationBars["History"].waitForExistence(timeout: 10))
    return app
  }

  private func row(_ app: XCUIApplication, _ id: String) -> XCUIElement {
    app.descendants(matching: .any)["history-\(id)"].firstMatch
  }

  /// Scrolls down until the element is in sight (History's list is lazy), at most `swipes` times.
  private func scrollTo(_ element: XCUIElement, in app: XCUIApplication, swipes: Int = 8) {
    for _ in 0..<swipes where !(element.exists && element.isHittable) { app.swipeUp() }
  }

  func testTheFirstPageOfOlderRequestsShowsWithTheirText() {
    let app = launch()
    let old = row(app, "ask-demo-old-1")
    scrollTo(old, in: app)
    XCTAssertTrue(old.waitForExistence(timeout: 10), "a request from three days ago, read by History itself")
    XCTAssertTrue(app.staticTexts["pill-ask-demo-old-1"].label.contains("not answered here"))
    old.tap()
    XCTAssertTrue(app.navigationBars["Request"].waitForExistence(timeout: 5))
    let body = app.staticTexts["page-body"]
    XCTAssertTrue(body.waitForExistence(timeout: 5), "its text, from History's own store")
    XCTAssertEqual(body.label, "The changelog lists two fixes and one feature.")
  }

  func testShowOlderReadsTheNextPageUntilNothingIsLeft() {
    let app = launch()
    let older = app.buttons["history-older"]
    scrollTo(older, in: app, swipes: 12)
    XCTAssertTrue(older.waitForExistence(timeout: 10))
    XCTAssertFalse(row(app, "ask-demo-old-4").exists, "half a year back: not read yet")
    older.tap()
    let halfAYear = row(app, "ask-demo-old-4")
    scrollTo(halfAYear, in: app, swipes: 12)
    XCTAssertTrue(halfAYear.waitForExistence(timeout: 10), "past History's old 30 days: kept for a year")
    XCTAssertTrue(row(app, "ask-demo-old-3").exists)
    XCTAssertFalse(app.buttons["history-older"].exists, "nothing older left: no Show older")
    halfAYear.tap()
    XCTAssertEqual(app.staticTexts["page-body"].label, "Nobody has downloaded it this year.")
  }
}
