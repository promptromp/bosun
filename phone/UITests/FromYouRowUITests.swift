// From you with long names (`BOSUN_DEMO_MAC_NAME`, `BOSUN_DEMO_WINDOW`): the row's pill says only "working" and the
// window goes under the title beside the Mac, so a long window name never squeezes the title; and the compose circle
// leaves Waiting's last row clear at the end of the list. Light and dark, the default and the largest text size. With
// BOSUN_SHOTS_DIR set, each case is written there as from-you-<size>-<appearance>.png and from-you-end-<...>.png.
import XCTest

@MainActor
final class FromYouRowUITests: XCTestCase {
  private static let macName = "Sam's MacBook Pro M2 Max 14-inch (2023)"
  private static let window = "bosun-phone-asks-and-more"
  private static let largest = [
    "-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL",
  ]
  private static let rowId = "from-you-item-Home-task:2026-12-07/kyg4gd"

  override func setUp() {
    continueAfterFailure = false
  }

  private func launch(appearance: String, _ extra: [String]) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments =
      ["-bosunDemo", "-bosunDemoCompose", "-bosunAppearance", appearance, "-bosunTab", "waiting"]
      + extra
    app.launchEnvironment["BOSUN_DEMO_MAC_NAME"] = Self.macName
    app.launchEnvironment["BOSUN_DEMO_WINDOW"] = Self.window
    app.launch()
    return app
  }

  private func shot(_ name: String) {
    let screenshot = XCUIScreen.main.screenshot()
    let attachment = XCTAttachment(screenshot: screenshot)
    attachment.name = "from-you-\(name)"
    attachment.lifetime = .keepAlways
    add(attachment)
    if let dir = ProcessInfo.processInfo.environment["BOSUN_SHOTS_DIR"], !dir.isEmpty {
      try? screenshot.pngRepresentation.write(
        to: URL(fileURLWithPath: dir).appendingPathComponent("from-you-\(name).png"))
    }
  }

  /// Scrolls until `element` is on screen above the compose circle.
  private func reveal(_ app: XCUIApplication, _ element: XCUIElement) {
    let circle = app.buttons["compose-open"]
    var attempts = 0
    // The circle goes while the list scrolls: wait for it back before measuring against it.
    func clear() -> Bool {
      element.exists && element.isHittable && circle.waitForExistence(timeout: 3)
        && element.frame.maxY < circle.frame.minY
    }
    while !clear(), attempts < 20 {
      app.collectionViews.firstMatch.swipeUp(velocity: .slow)
      attempts += 1
    }
    XCTAssertTrue(element.isHittable, "could not scroll to \(element)")
  }

  private func checkRow(_ app: XCUIApplication, _ mode: String) {
    XCTAssertTrue(app.buttons["compose-open"].waitForExistence(timeout: 10), "\(mode): Waiting is up")
    // A list makes its rows as they scroll in: From you may sit below the screen until then.
    let row = app.descendants(matching: .any)[Self.rowId].firstMatch
    reveal(app, row)
    let label = row.label
    XCTAssertTrue(label.contains("working"), "\(mode): the pill says working: \(label)")
    XCTAssertTrue(
      label.contains("with bosun phone asks and more"), "\(mode): the window is under the title: \(label)")
    XCTAssertTrue(label.contains("Add a grand-total row"), "\(mode): the title is there: \(label)")
    let window = app.windows.firstMatch.frame
    XCTAssertLessThanOrEqual(row.frame.maxX, window.maxX + 1, "\(mode): the row runs off the screen")
  }

  /// At the end of Waiting the last row sits wholly above the circle, so the circle covers no row's pill.
  private func checkEnd(_ app: XCUIApplication, _ mode: String) {
    let circle = app.buttons["compose-open"]
    XCTAssertTrue(circle.waitForExistence(timeout: 5))
    let list = app.collectionViews.firstMatch
    for _ in 0..<15 { list.swipeUp(velocity: .fast) }
    XCTAssertTrue(circle.waitForExistence(timeout: 5), "\(mode): back once the list stops")
    let rows = list.cells.allElementsBoundByIndex.filter { $0.exists && !$0.frame.isEmpty }
    let last = rows.max { $0.frame.maxY < $1.frame.maxY }
    XCTAssertNotNil(last, "\(mode): Waiting lists rows")
    if let last {
      XCTAssertLessThanOrEqual(
        last.frame.maxY, circle.frame.minY + 1, "\(mode): the last row clears the circle")
    }
  }

  func testLongNamesInFromYouAndTheListsEnd() {
    for appearance in ["light", "dark"] {
      for (size, extra) in [("default", [String]()), ("largest", Self.largest)] {
        let app = launch(appearance: appearance, extra)
        checkRow(app, "\(size), \(appearance)")
        shot("\(size)-\(appearance)")
        checkEnd(app, "\(size), \(appearance)")
        shot("end-\(size)-\(appearance)")
        app.terminate()
      }
    }
  }
}
