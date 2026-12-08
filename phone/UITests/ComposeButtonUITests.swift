// The compose circle (`ComposeButton.swift`): a button of its own at the bottom trailing corner, never one of the tabs,
// above the tab bar where the tabs are at the bottom (an iPhone, an iPad's narrow window at `-bosunWidth 320`) and
// above the home indicator under the iPad's tabs at the top; the last row of a list scrolls clear of it, and it shows
// only while a Mac takes compose (`-bosunDemoCompose`). With BOSUN_SHOTS_DIR set, each layout's screen is written there
// as compose-button-<layout>-<appearance>.png.
import XCTest

@MainActor
final class ComposeButtonUITests: XCTestCase {
  override func setUp() { continueAfterFailure = false }

  private var isPad: Bool { UIDevice.current.userInterfaceIdiom == .pad }

  private func launch(
    _ tab: String = "waiting", appearance: String = "light", compose: Bool = true, extra: [String] = []
  ) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments =
      ["-bosunDemo", "-bosunAppearance", appearance, "-bosunTab", tab]
      + (compose ? ["-bosunDemoCompose"] : []) + extra
    app.launch()
    return app
  }

  private func button(_ app: XCUIApplication) -> XCUIElement { app.buttons["compose-open"] }

  private func shot(_ name: String) {
    let screenshot = XCUIScreen.main.screenshot()
    let attachment = XCTAttachment(screenshot: screenshot)
    attachment.name = "compose-button-\(name)"
    attachment.lifetime = .keepAlways
    add(attachment)
    if let dir = ProcessInfo.processInfo.environment["BOSUN_SHOTS_DIR"], !dir.isEmpty {
      try? screenshot.pngRepresentation.write(
        to: URL(fileURLWithPath: dir).appendingPathComponent("compose-button-\(name).png"))
    }
  }

  /// A circle of at least 56 points, said as "Compose", in the bottom trailing corner and clear of the tab bar,
  /// whose buttons are the sections alone.
  private func checkPlacement(_ app: XCUIApplication, _ layout: String) {
    let circle = button(app)
    XCTAssertTrue(circle.waitForExistence(timeout: 10), layout)
    XCTAssertEqual(circle.label, "Compose", layout)
    let frame = circle.frame
    XCTAssertGreaterThanOrEqual(frame.width, 56, layout)
    XCTAssertEqual(frame.width, frame.height, accuracy: 1, "\(layout): a circle")
    let content = app.windows.firstMatch.frame
    XCTAssertGreaterThan(frame.midX, content.midX, "\(layout): on the trailing side")
    XCTAssertGreaterThan(frame.midY, content.height * 0.7, "\(layout): at the bottom")
    if app.hasTabBar {
      let bar = app.tabBars.firstMatch
      XCTAssertLessThanOrEqual(frame.maxY, bar.frame.minY, "\(layout): above the tab bar")
      XCTAssertEqual(bar.buttons.count, 3, "\(layout): the tab bar holds the sections only")
      XCTAssertFalse(bar.buttons["Compose"].exists, layout)
    } else {
      XCTAssertEqual(app.tabCount, 3, "\(layout): the sections only")
    }
  }

  func testTheButtonIsACircleInTheCornerNotATab() {
    for tab in ["waiting", "history", "macs"] {
      let app = launch(tab)
      checkPlacement(app, tab)
    }
  }

  func testNoButtonWithoutAMacThatTakesCompose() {
    let app = launch(compose: false)
    XCTAssertTrue(app.navigationBars["Waiting"].waitForExistence(timeout: 10))
    XCTAssertFalse(button(app).exists)
  }

  /// At the end of Waiting's list, the last row ends above the circle, which never covers it.
  func testTheLastRowScrollsClearOfTheButton() {
    let app = launch()
    let circle = button(app)
    XCTAssertTrue(circle.waitForExistence(timeout: 10))
    let list = app.collectionViews.firstMatch
    for _ in 0..<12 { list.swipeUp(velocity: .fast) }
    XCTAssertTrue(circle.waitForExistence(timeout: 5), "back once the list stops")
    let rows = list.cells.allElementsBoundByIndex.filter { $0.exists && !$0.frame.isEmpty }
    let last = rows.max { $0.frame.maxY < $1.frame.maxY }
    XCTAssertNotNil(last, "Waiting lists rows")
    if let last { XCTAssertLessThanOrEqual(last.frame.maxY, circle.frame.minY + 1, "the last row clears it") }
    shot("scrolled-end-light")
  }

  /// The circle goes while the list scrolls toward its end and is back once it stops; it shows again on the way back
  /// up (decision trmhas). Demo mode counts its hides in its accessibility value, since a test cannot look mid-scroll.
  func testTheCircleGoesWhileTheListScrolls() {
    let app = launch()
    let circle = button(app)
    XCTAssertTrue(circle.waitForExistence(timeout: 10))
    XCTAssertEqual(circle.value as? String, "hid 0", "shown at rest")
    let list = app.collectionViews.firstMatch
    list.swipeUp(velocity: .slow)
    XCTAssertTrue(circle.waitForExistence(timeout: 5), "back once the list stops")
    XCTAssertTrue(circle.isHittable)
    let afterDown = circle.value as? String
    XCTAssertNotEqual(afterDown, "hid 0", "it went away while the list scrolled toward its end")
    list.swipeDown(velocity: .slow)
    XCTAssertTrue(circle.waitForExistence(timeout: 5))
    XCTAssertEqual(circle.value as? String, afterDown, "scrolling back up never hides it")
  }

  /// The iPad: the circle in the content's bottom trailing corner, in the full-width window and in a narrow one.
  func testAnIPadPlacesItInTheCorner() throws {
    try XCTSkipUnless(isPad, "an iPad's layouts")
    checkPlacement(launch(), "full width")
    checkPlacement(launch(extra: ["-bosunWidth", "320"]), "narrow")
  }

  /// The screens for judging the look, light and dark (BOSUN_SHOTS_DIR): an iPhone's, or an iPad's two layouts.
  func testShots() {
    for appearance in ["light", "dark"] {
      let layouts: [(String, [String])] =
        isPad ? [("ipad-full", []), ("ipad-narrow", ["-bosunWidth", "320"])] : [("iphone", [])]
      for (name, extra) in layouts {
        for tab in ["waiting", "macs"] {
          let app = launch(tab, appearance: appearance, extra: extra)
          XCTAssertTrue(button(app).waitForExistence(timeout: 10))
          shot("\(name)-\(tab)-\(appearance)")
        }
      }
    }
  }
}
