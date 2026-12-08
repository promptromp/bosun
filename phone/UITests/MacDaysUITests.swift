// A Mac's Schedule days, read at a glance: an on day is teal (as a switch that is on), an off day an outline on the
// section's ground, in light and dark, and so also while the Mac's password holds the days back (the Studio demo:
// Mon–Fri). The disabled system style had greyed them all alike, letters included.
import XCTest

@MainActor
final class MacDaysUITests: XCTestCase {
  /// `Palette.teal` and `Palette.section`, as 8-bit sRGB.
  private static let teal = (light: [0x0B, 0x7A, 0x72], dark: [0x3C, 0xC2, 0xB4])
  private static let section = (light: [0xFF, 0xFF, 0xFF], dark: [0x16, 0x23, 0x30])

  override func setUp() {
    continueAfterFailure = false
    XCUIDevice.shared.appearance = .light
  }

  override func tearDown() {
    XCUIDevice.shared.appearance = .light
  }

  private func openStudio() -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunTab", "macs", "-bosunOpenMac", "Studio"]
    app.launch()
    XCTAssertTrue(day(app, "M").waitForExistence(timeout: 10))
    return app
  }

  private func day(_ app: XCUIApplication, _ letter: String) -> XCUIElement {
    app.descendants(matching: .any)["day-\(letter)"].firstMatch
  }

  /// The chip's fill, beside its letter: a few points in from its leading edge, at mid height.
  private func fill(_ app: XCUIApplication, _ letter: String) -> [Int] {
    let chip = day(app, letter).frame
    let screen = app.windows.firstMatch.frame
    return Ground.sample(across: (chip.minX + 6) / screen.width, down: chip.midY / screen.height)
  }

  private func assertDays(onColour: [Int], offColour: [Int], _ mode: String) {
    let app = openStudio()
    for letter in ["M", "T", "W", "R", "F"] {
      let sample = Ground.awaited(onColour) { fill(app, letter) }
      XCTAssertTrue(Ground.matches(sample, onColour), "\(mode): \(letter) is on but \(sample), not teal")
      XCTAssertEqual(day(app, letter).value as? String, "on")
    }
    for letter in ["S", "U"] {
      let sample = Ground.awaited(offColour) { fill(app, letter) }
      XCTAssertTrue(Ground.matches(sample, offColour), "\(mode): \(letter) is off but \(sample)")
      XCTAssertEqual(day(app, letter).value as? String, "off")
    }
  }

  func testOnDaysAreTealAndOffDaysOutlinedInLight() {
    assertDays(onColour: Self.teal.light, offColour: Self.section.light, "light")
  }

  func testOnDaysAreTealAndOffDaysOutlinedInDark() {
    XCUIDevice.shared.appearance = .dark
    assertDays(onColour: Self.teal.dark, offColour: Self.section.dark, "dark")
  }
}
