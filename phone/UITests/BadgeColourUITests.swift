// Waiting's badge counts what waits on you: amber (`Palette.amber`), never the system's red, which means a failure.
// iOS 26's floating tab bar ignores `UITabBarItem.appearance().badgeColor` (it reads the tab bar appearance's badge
// colours), so this samples the screen around the Waiting tab, in light and dark.
import XCTest

@MainActor
final class BadgeColourUITests: XCTestCase {
  override func setUp() {
    continueAfterFailure = false
    XCUIDevice.shared.appearance = .light
  }

  override func tearDown() {
    XCUIDevice.shared.appearance = .light
  }

  /// The pixels around the Waiting tab, where its badge sits (it overhangs the button's top and trailing edges).
  private func badgeArea(_ app: XCUIApplication) -> [[Int]] {
    let tab = app.tab(.waiting)
    XCTAssertTrue(tab.waitForExistence(timeout: 10))
    let frame = tab.frame.insetBy(dx: -14, dy: -14)
    let screen = app.windows.firstMatch.frame
    return Ground.pixels(in: frame, screen: screen)
  }

  private func isRed(_ pixel: [Int]) -> Bool { pixel[0] > 200 && pixel[1] < 100 && pixel[2] < 100 }

  /// Near `Palette.amber` (E6A020 light, F0B54A dark): a warm yellow, red and green high, blue low.
  private func isAmber(_ pixel: [Int]) -> Bool {
    pixel[0] > 200 && (140...200).contains(pixel[1]) && pixel[2] < 110
  }

  private func assertAmberBadge(_ mode: String) throws {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "waiting"]
    app.launch()
    XCTAssertTrue(app.buttons["approve-ask-demo-approve"].waitForExistence(timeout: 10))
    // The iPad's full-width bar at the top is not a tab bar: it reads neither badge colour (task:2026-12-07/c3xwe8).
    try XCTSkipUnless(app.hasTabBar, "the iPad's top bar keeps the system's badge colour for now")
    let pixels = badgeArea(app)
    let red = pixels.filter(isRed).count
    let amber = pixels.filter(isAmber).count
    XCTAssertGreaterThan(amber, 20, "\(mode): no amber badge by the Waiting tab (\(red) red pixels)")
    XCTAssertEqual(red, 0, "\(mode): the badge is the system's red (\(red) pixels), not amber")
  }

  func testTheBadgeIsAmberInLight() throws { try assertAmberBadge("light") }

  func testTheBadgeIsAmberInDark() throws {
    XCUIDevice.shared.appearance = .dark
    try assertAmberBadge("dark")
  }
}
