// The chat composer's mocks (task:2026-12-08/kpgg7q, docs/design/phone-composer.md): both looks (`-bosunComposer
// card|row`) in the item thread and at the compose sheet's foot, empty, with several lines and photos, at the line cap
// with the count, listening, the + menu and the keyboard up, light and dark, at the largest text size. Each writes
// composer-<look>-<state>-<appearance>.png to BOSUN_SHOTS_DIR, for the owner's choice; it checks only what keeps a mock
// honest: the field, + , mic and Send are there and inside the screen.
import XCTest

@MainActor
final class ComposerMockUITests: XCTestCase {
  private static let item = "task:2026-12-07/kyg4gd"
  private static let lines =
    "Look at the March export's skipped rows too.\nThe two from the Lab were refunds, not errors.\n"
    + "Keep the totals as they are."
  private static let long = String(
    repeating: "Check why the nightly export took forty minutes and whether the new index helps. ", count: 21)
  private static let largest = [
    "-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL",
  ]

  override func setUp() { continueAfterFailure = false }

  private var isPad: Bool { UIDevice.current.userInterfaceIdiom == .pad }

  private struct Case {
    var state: String
    var thread = false
    var text = ""
    var photos = 0
    var listening = false
    var extra: [String] = []
  }

  private func launch(_ look: String, _ shape: Case, appearance: String) -> (XCUIApplication, String) {
    let app = XCUIApplication()
    app.launchArguments =
      ["-bosunDemo", "-bosunDemoCompose", "-bosunAppearance", appearance, "-bosunComposer", look]
      + (shape.thread ? ["-bosunOpen", Self.item] : ["-bosunTab", "compose"])
      + (shape.listening ? ["-bosunComposerListening"] : []) + shape.extra
    app.launchEnvironment["BOSUN_COMPOSER_TEXT"] = shape.text
    app.launchEnvironment["BOSUN_COMPOSER_PHOTOS"] = String(shape.photos)
    app.launch()
    let prefix = shape.thread ? "reply" : "compose"
    let text = app.descendants(matching: .any)["\(prefix)-text"]
    if !shape.thread, !text.waitForExistence(timeout: 10) { app.buttons["compose-open"].tap() }
    XCTAssertTrue(text.waitForExistence(timeout: 10), "\(look) \(shape.state): the composer is up")
    return (app, prefix)
  }

  private func check(_ app: XCUIApplication, _ prefix: String, _ mode: String) {
    let screen = app.windows.firstMatch.frame
    for part in ["text", "send", "mic", "attach"] {
      let element = app.descendants(matching: .any)["\(prefix)-\(part)"].firstMatch
      XCTAssertTrue(element.exists, "\(mode): \(part) is there")
      XCTAssertLessThanOrEqual(element.frame.maxX, screen.maxX + 1, "\(mode): \(part) runs off the screen")
      XCTAssertGreaterThanOrEqual(element.frame.minX, screen.minX - 1, "\(mode): \(part) runs off the screen")
    }
  }

  private func shot(_ name: String) {
    let screenshot = XCUIScreen.main.screenshot()
    let attachment = XCTAttachment(screenshot: screenshot)
    attachment.name = "composer-\(name)"
    attachment.lifetime = .keepAlways
    add(attachment)
    if let dir = ProcessInfo.processInfo.environment["BOSUN_SHOTS_DIR"], !dir.isEmpty {
      try? screenshot.pngRepresentation.write(
        to: URL(fileURLWithPath: dir).appendingPathComponent("composer-\(name).png"))
    }
  }

  private func run(
    _ shape: Case, appearances: [String] = ["light"], then: ((XCUIApplication, String) -> Void)? = nil
  ) {
    for look in ["card", "row"] {
      for appearance in appearances {
        let (app, prefix) = launch(look, shape, appearance: appearance)
        check(app, prefix, "\(look) \(shape.state) \(appearance)")
        then?(app, prefix)
        shot("\(look)-\(shape.state)-\(appearance)")
        app.terminate()
      }
    }
  }

  func testTheThread() {
    run(Case(state: "thread-empty", thread: true), appearances: ["light", "dark"])
    run(
      Case(state: "thread-lines", thread: true, text: Self.lines, photos: 2), appearances: ["light", "dark"])
    run(Case(state: "thread-largest", thread: true, text: Self.lines, photos: 1, extra: Self.largest))
  }

  func testTheSheet() {
    run(Case(state: "sheet-empty"), appearances: ["light", "dark"])
    run(Case(state: "sheet-lines", text: Self.lines, photos: 3), appearances: ["light", "dark"])
    run(Case(state: "sheet-cap", text: Self.long))
    run(Case(state: "sheet-listening", text: "Ask Kim whether", listening: true))
    run(Case(state: "sheet-largest", text: Self.lines, photos: 1, extra: Self.largest))
  }

  func testThePlusMenuAndTheKeyboard() {
    run(Case(state: "sheet-plus", text: "Here is the screen")) { app, prefix in
      app.descendants(matching: .any)["\(prefix)-attach"].firstMatch.tap()
      XCTAssertTrue(app.buttons["Photo Library"].waitForExistence(timeout: 5), "the menu offers the library")
      XCTAssertTrue(app.buttons["Camera"].exists, "and the camera")
    }
    guard !isPad else { return }
    run(Case(state: "sheet-keyboard", text: Self.lines)) { app, prefix in
      app.descendants(matching: .any)["\(prefix)-text"].firstMatch.tap()
      XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5), "the keyboard is up")
      let send = app.descendants(matching: .any)["\(prefix)-send"].firstMatch
      XCTAssertLessThanOrEqual(
        send.frame.maxY, app.keyboards.firstMatch.frame.minY + 1, "Send stays above it")
    }
  }
}
