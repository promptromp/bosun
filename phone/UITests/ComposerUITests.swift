// The chat composer (docs/design/phone-composer.md) in the item thread and at the compose sheet's foot: empty, with
// several lines, at the limit with the count, listening, with the keyboard up, light and dark, at the default and the
// largest text size, and with photos (task:2026-12-08/1amcsr): + to a Mac that takes them, none to one that doesn't,
// the thumbnails with remove buttons that never cover the photo. Each writes composer-<state>-<appearance>.png to
// BOSUN_SHOTS_DIR.
import XCTest

@MainActor
final class ComposerUITests: XCTestCase {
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
    var listening = false
    var extra: [String] = []
  }

  private func launch(_ shape: Case, appearance: String) -> (XCUIApplication, String) {
    let app = XCUIApplication()
    app.launchArguments =
      ["-bosunDemo", "-bosunDemoCompose", "-bosunAppearance", appearance]
      + (shape.thread ? ["-bosunOpen", Self.item] : ["-bosunTab", "compose"])
      + (shape.listening ? ["-bosunComposerListening"] : []) + shape.extra
    app.launchEnvironment["BOSUN_COMPOSER_TEXT"] = shape.text
    app.launch()
    let prefix = shape.thread ? "reply" : "compose"
    let text = app.descendants(matching: .any)["\(prefix)-text"]
    if !shape.thread, !text.waitForExistence(timeout: 10) { app.buttons["compose-open"].tap() }
    XCTAssertTrue(text.waitForExistence(timeout: 10), "\(shape.state): the composer is up")
    return (app, prefix)
  }

  /// The field, the mic, Send and + inside the screen (the demo's Home takes photos), and the card below the
  /// navigation bar, so that the thread or the sheet's top stays in sight and Back or Cancel in reach.
  private func check(_ app: XCUIApplication, _ prefix: String, _ mode: String) {
    let screen = app.windows.firstMatch.frame
    for part in ["text", "send", "mic", "attach"] {
      let element = app.descendants(matching: .any)["\(prefix)-\(part)"].firstMatch
      XCTAssertTrue(element.exists, "\(mode): \(part) is there")
      XCTAssertLessThanOrEqual(element.frame.maxX, screen.maxX + 1, "\(mode): \(part) runs off the screen")
      XCTAssertGreaterThanOrEqual(element.frame.minX, screen.minX - 1, "\(mode): \(part) runs off the screen")
    }
    let send = app.descendants(matching: .any)["\(prefix)-send"].firstMatch
    XCTAssertTrue(send.isHittable, "\(mode): Send")
    let bar = app.navigationBars.firstMatch
    if bar.exists {
      let field = app.descendants(matching: .any)["\(prefix)-text"].firstMatch
      XCTAssertGreaterThan(
        field.frame.minY, bar.frame.maxY + 20, "\(mode): the card leaves the page above it")
    }
  }

  private func shot(_ name: String) {
    let screenshot = XCUIScreen.main.screenshot()
    let attachment = XCTAttachment(screenshot: screenshot)
    attachment.name = "composer-\(name)"
    attachment.lifetime = .keepAlways
    add(attachment)
    if let dir = ProcessInfo.processInfo.environment["BOSUN_SHOTS_DIR"], !dir.isEmpty {
      try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
      try? screenshot.pngRepresentation.write(
        to: URL(fileURLWithPath: dir).appendingPathComponent("composer-\(name).png"))
    }
  }

  private func run(
    _ shape: Case, appearances: [String] = ["light"], then: ((XCUIApplication, String) -> Void)? = nil
  ) {
    for appearance in appearances {
      let (app, prefix) = launch(shape, appearance: appearance)
      check(app, prefix, "\(shape.state) \(appearance)")
      then?(app, prefix)
      shot("\(shape.state)-\(appearance)")
      app.terminate()
    }
  }

  func testTheThread() {
    run(Case(state: "thread-empty", thread: true), appearances: ["light", "dark"]) { app, _ in
      XCTAssertEqual(app.staticTexts["reply-note"].label, "A reply is a note, never an approval.")
    }
    run(Case(state: "thread-lines", thread: true, text: Self.lines), appearances: ["light", "dark"])
    run(Case(state: "thread-largest", thread: true, text: Self.long, extra: Self.largest)) { app, _ in
      let count = app.staticTexts["reply-count"]
      XCTAssertLessThan(count.frame.height, 60, "the count stays on one line")
    }
  }

  func testTheSheet() {
    run(Case(state: "sheet-empty"), appearances: ["light", "dark"]) { app, _ in
      XCTAssertFalse(app.buttons["compose-send"].isEnabled, "nothing to send yet")
      XCTAssertFalse(app.staticTexts["compose-count"].exists, "no count for a short message")
      XCTAssertEqual(app.buttons["compose-send"].label, "Send with Face ID")
    }
    run(Case(state: "sheet-lines", text: Self.lines), appearances: ["light", "dark"])
    run(Case(state: "sheet-cap", text: Self.long)) { app, _ in
      XCTAssertTrue(app.staticTexts["compose-count"].label.hasSuffix("/ 2,000"), "the count near the limit")
    }
    run(Case(state: "sheet-listening", text: "Ask Kim whether", listening: true)) { app, _ in
      XCTAssertEqual(app.buttons["compose-mic"].label, "Stop dictating")
    }
    run(Case(state: "sheet-largest", text: Self.long, extra: Self.largest))
  }

  /// In an iPad's narrow column at the largest text size the note under the card wraps to three lines; the field
  /// still shows its two lines, not one and a part cut by the tool row (task:2026-12-08/yfqvb4). `-bosunWidth` is the
  /// narrow column's stand-in, so this runs on an iPhone too.
  func testTheFieldKeepsItsLinesInANarrowColumn() {
    let narrow = Self.largest + ["-bosunWidth", "320"]
    var heights: [String: CGFloat] = [:]
    for (state, text) in [("narrow-one-line", "Yes"), ("narrow-lines", Self.lines)] {
      run(Case(state: state, thread: true, text: text, extra: narrow)) { app, prefix in
        XCTAssertGreaterThan(app.staticTexts["\(prefix)-note"].frame.height, 100, "\(state): the note wraps")
        let field = app.descendants(matching: .any)["\(prefix)-text"].firstMatch.frame
        let mic = app.descendants(matching: .any)["\(prefix)-mic"].firstMatch.frame
        XCTAssertLessThanOrEqual(field.maxY, mic.minY + 1, "\(state): the tools stay under the field")
        heights[state] = field.height
      }
    }
    let one = heights["narrow-one-line"] ?? 0
    let two = heights["narrow-lines"] ?? 0
    XCTAssertGreaterThan(two, one * 1.8, "the field grew to two lines (\(one) for one, \(two) for two)")
  }

  /// Four photos in the sheet and two in the reply, at the default and the largest text size: each thumbnail in the
  /// card, its remove button in its corner and a third of it at most, + off at four.
  func testPhotos() {
    let sizes: [(String, [String])] = [("", []), ("-largest", Self.largest)]
    for (suffix, extra) in sizes {
      let four = ["-bosunComposerPhotos", "4"] + extra
      run(Case(state: "sheet-photos\(suffix)", text: Self.lines, extra: four)) { app, prefix in
        self.checkPhotos(app, prefix, count: 4)
        XCTAssertFalse(app.buttons["compose-attach"].isEnabled, "four photos is the most")
      }
      let two = ["-bosunComposerPhotos", "2"] + extra
      run(Case(state: "thread-photos\(suffix)", thread: true, text: Self.lines, extra: two)) { app, prefix in
        self.checkPhotos(app, prefix, count: 2)
        XCTAssertTrue(app.buttons["reply-attach"].isEnabled, "room for two more")
      }
    }
  }

  private func checkPhotos(_ app: XCUIApplication, _ prefix: String, count: Int) {
    for number in 1...count {
      let photo = app.descendants(matching: .any)["\(prefix)-photo-\(number)"].firstMatch
      let remove = app.buttons["\(prefix)-photo-\(number)-remove"].firstMatch
      XCTAssertTrue(photo.waitForExistence(timeout: 5), "photo \(number) is there")
      guard photo.isHittable else { continue }  // scrolled out of the row: the first ones are checked
      XCTAssertTrue(photo.frame.contains(remove.frame), "photo \(number): its remove button is in its corner")
      XCTAssertLessThanOrEqual(
        remove.frame.width * remove.frame.height, photo.frame.width * photo.frame.height / 4,
        "photo \(number): the remove button leaves the photo in sight")
    }
    XCTAssertFalse(app.descendants(matching: .any)["\(prefix)-photo-\(count + 1)"].exists)
  }

  /// A Mac whose relay doesn't take photos yet (the demo's Lab) gets no +.
  func testNoPlusForAMacWithoutPhotos() {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunDemoCompose", "-bosunTab", "compose"]
    app.launch()
    let text = app.descendants(matching: .any)["compose-text"]
    if !text.waitForExistence(timeout: 10) { app.buttons["compose-open"].tap() }
    XCTAssertTrue(text.waitForExistence(timeout: 10))
    XCTAssertTrue(app.buttons["compose-attach"].exists, "Home takes photos")
    app.descendants(matching: .any)["compose-to"].firstMatch.tap()
    let lab = app.buttons["Lab"].firstMatch
    guard lab.waitForExistence(timeout: 5) else { return XCTFail("the To menu lists Lab") }
    lab.tap()
    XCTAssertFalse(app.buttons["compose-attach"].waitForExistence(timeout: 2), "Lab doesn't take photos")
    shot("sheet-no-photos-light")
  }

  /// On an iPhone the keyboard comes up under the composer: Send stays above it and Cancel in reach, at the default
  /// and the largest text size.
  func testTheKeyboard() throws {
    try XCTSkipIf(isPad, "an iPhone's keyboard")
    for (state, extra) in [("sheet-keyboard", [String]()), ("sheet-keyboard-largest", Self.largest)] {
      run(Case(state: state, text: Self.lines, extra: extra)) { app, prefix in
        app.descendants(matching: .any)["\(prefix)-text"].firstMatch.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5), "\(state): the keyboard is up")
        let send = app.descendants(matching: .any)["\(prefix)-send"].firstMatch
        XCTAssertLessThanOrEqual(
          send.frame.maxY, app.keyboards.firstMatch.frame.minY + 1, "\(state): Send stays above it")
        XCTAssertTrue(send.isHittable, "\(state): Send")
        XCTAssertTrue(app.buttons["compose-cancel"].isHittable, "\(state): Cancel")
      }
    }
  }
}
