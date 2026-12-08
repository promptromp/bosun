// An item's page (From you) while it stays open, in demo mode, whose Mac takes a reply a second after its save, lists
// it a second later and answers four seconds after that, once the reads that follow a send have ended
// (`DemoData+Replies`): the reply is on the page the whole way, faded while on its way and then in the thread, and
// bosun's answer shows without leaving the page (task:2026-12-08/2mr6nc).
import XCTest

@MainActor
final class ThreadUITests: XCTestCase {
  private let words = "Add a test for a month with no invoices too"

  override func setUp() {
    continueAfterFailure = false
    XCUIDevice.shared.appearance = .light
  }

  private func openItem() -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = [
      "-bosunDemo", "-bosunDemoCompose", "-bosunTab", "waiting", "-bosunOpen", "task:2026-12-07/kyg4gd",
    ]
    app.launch()
    XCTAssertTrue(app.staticTexts["item-pill"].waitForExistence(timeout: 10), app.debugDescription)
    return app
  }

  private func mine(_ app: XCUIApplication, _ id: String) -> XCUIElement {
    app.descendants(matching: .any).matching(identifier: id)
      .containing(NSPredicate(format: "label CONTAINS %@", words)).firstMatch
  }

  func testAReplyLandsAndTheAnswerComesWhileThePageStaysOpen() {
    let app = openItem()
    let reply = app.descendants(matching: .any)["reply-text"]
    reply.tap()
    reply.typeText(words)
    app.buttons["reply-send"].tap()
    let onItsWay = mine(app, "thread-on-its-way")
    let inThread = mine(app, "thread-you")
    XCTAssertTrue(onItsWay.waitForExistence(timeout: 3), "the reply shows at once, faded")
    // Never gone in between: faded until the thread has it, read every quarter second until it does.
    let deadline = Date().addingTimeInterval(10)
    while !inThread.exists, Date() < deadline {
      XCTAssertTrue(onItsWay.exists || inThread.exists, "the reply vanished while on its way")
      RunLoop.current.run(until: Date().addingTimeInterval(0.25))
    }
    XCTAssertTrue(inThread.exists, "the thread lists the reply without leaving the page")
    XCTAssertFalse(onItsWay.exists, "and its faded copy is gone")
    let answer = app.descendants(matching: .any).matching(identifier: "thread-bosun")
      .containing(NSPredicate(format: "label CONTAINS %@", "Noted, and passed on to api.")).firstMatch
    XCTAssertTrue(answer.waitForExistence(timeout: 10), "bosun's answer shows without leaving the page")
    XCTAssertTrue(app.staticTexts["item-pill"].exists, "still on the item's page")
  }
}
