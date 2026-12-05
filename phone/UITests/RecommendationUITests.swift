// A choice request with a recommendation on Waiting (option A, docs/design/apps-look.md), in demo mode: the button
// says only "Use recommended", the row carries the option, and More opens the other options in place.
import XCTest

@MainActor
final class RecommendationUITests: XCTestCase {
  private let id = "ask-demo-choice-rec"

  override func setUp() { continueAfterFailure = false }

  private func launch() -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "waiting"]
    app.launch()
    return app
  }

  private func waitGone(_ element: XCUIElement, line: UInt = #line) {
    let gone = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: element)
    XCTAssertEqual(XCTWaiter.wait(for: [gone], timeout: 8), .completed, line: line)
  }

  /// A list builds its rows lazily: swipe until the element is on screen.
  private func scroll(_ app: XCUIApplication, to element: XCUIElement, line: UInt = #line) {
    _ = element.waitForExistence(timeout: 5)
    var attempts = 0
    while !(element.exists && element.isHittable), attempts < 15 {
      app.swipeUp(velocity: .slow)
      attempts += 1
    }
    XCTAssertTrue(element.exists && element.isHittable, "could not scroll to \(element)", line: line)
  }

  func testTheButtonIsShortAndTheRowCarriesTheOption() {
    let app = launch()
    let use = app.buttons["recommended-\(id)"]
    scroll(app, to: use)
    XCTAssertTrue(use.label.hasPrefix("Use recommended"), "the button reads \(use.label)")
    XCTAssertTrue(app.staticTexts["recommendation-\(id)"].label.contains("invoice-exporter"))
    use.tap()
    waitGone(app.otherElements["row-\(id)"])
  }

  func testMoreOpensTheOtherOptionsAndLessFoldsThem() {
    let app = launch()
    let others = app.descendants(matching: .any)["recommendation-others-\(id)"]
    let more = app.buttons["recommendation-more-\(id)"]
    scroll(app, to: more)
    XCTAssertFalse(others.exists)
    more.tap()
    XCTAssertTrue(others.waitForExistence(timeout: 5))
    XCTAssertTrue(others.label.contains("Retry now"), "the other options read \(others.label)")
    more.tap()
    waitGone(others)
  }
}
