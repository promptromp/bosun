import XCTest

@testable import BosunCodec

final class AppearanceTests: XCTestCase {
  func testTheChoicesAreSystemLightDarkInThatOrder() {
    XCTAssertEqual(Appearance.allCases, [.system, .light, .dark])
    XCTAssertEqual(Appearance.allCases.map(\.label), ["System", "Light", "Dark"])
  }

  func testWhatIsStoredReadsBack() {
    for choice in Appearance.allCases {
      XCTAssertEqual(Appearance(stored: choice.stored), choice)
    }
  }

  func testNothingOrSomethingUnknownStoredIsSystem() {
    XCTAssertEqual(Appearance(stored: nil), .system)
    XCTAssertEqual(Appearance(stored: ""), .system)
    XCTAssertEqual(Appearance(stored: "sepia"), .system)
    XCTAssertEqual(Appearance(stored: " dark\n"), .dark, "a stray newline is no reason to lose the choice")
  }
}
