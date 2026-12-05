// Every tab's empty screen sits on bosun's ground (`Palette.ground`), as its list does, in light and dark: the
// system's empty-state view brings no background of its own, and the screen behind it is white or black.
import XCTest

@MainActor
final class GroundUITests: XCTestCase {
  override func setUp() {
    continueAfterFailure = false
    XCUIDevice.shared.appearance = .light
  }

  override func tearDown() {
    XCUIDevice.shared.appearance = .light
  }

  /// `Palette.ground`'s two colours, as 8-bit sRGB.
  private static let light: [Int] = [0xF6, 0xF5, 0xF1]
  private static let dark: [Int] = [0x0D, 0x17, 0x20]

  /// The demo with nothing at all: no requests, no Macs, no History.
  private func launch(_ tab: String) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunDemoEmpty", "-bosunTab", tab]
    app.launch()
    return app
  }

  /// The colour of the screen well below the empty state's words and clear of the tab bar, at its trailing side.
  private func groundSample() -> [Int] {
    let image = XCUIScreen.main.screenshot().image
    guard let cgImage = image.cgImage else { return [] }
    let point = CGPoint(x: CGFloat(cgImage.width) * 0.9, y: CGFloat(cgImage.height) * 0.72)
    var pixel = [UInt8](repeating: 0, count: 4)
    let space = CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB()
    let drawn = pixel.withUnsafeMutableBytes { bytes -> Bool in
      guard
        let context = CGContext(
          data: bytes.baseAddress, width: 1, height: 1, bitsPerComponent: 8, bytesPerRow: 4, space: space,
          bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
      else { return false }
      context.draw(
        cgImage,
        in: CGRect(
          x: -point.x, y: point.y - CGFloat(cgImage.height) + 1, width: CGFloat(cgImage.width),
          height: CGFloat(cgImage.height)))
      return true
    }
    return drawn ? pixel.prefix(3).map(Int.init) : []
  }

  private func assertGround(_ expected: [Int], _ screen: String) {
    let sample = groundSample()
    XCTAssertEqual(sample.count, 3, "\(screen): no screenshot")
    let close = sample.count == 3 && zip(sample, expected).allSatisfy { abs($0 - $1) <= 6 }
    XCTAssertTrue(close, "\(screen): the background is \(sample), not bosun's ground \(expected)")
  }

  private func emptyScreens(_ expected: [Int], _ mode: String) {
    let waiting = launch("waiting")
    XCTAssertTrue(waiting.staticTexts["Nothing waiting"].waitForExistence(timeout: 10))
    assertGround(expected, "Waiting, nothing waiting, \(mode)")
    waiting.terminate()
    let history = launch("history")
    XCTAssertTrue(history.staticTexts["No answers yet"].waitForExistence(timeout: 10))
    assertGround(expected, "History, no answers yet, \(mode)")
    history.terminate()
    let macs = launch("macs")
    XCTAssertTrue(macs.descendants(matching: .any)["macs-empty"].firstMatch.waitForExistence(timeout: 10))
    assertGround(expected, "Macs, none yet, \(mode)")
  }

  func testEmptyScreensAreOnTheGroundInLight() { emptyScreens(Self.light, "light") }

  func testEmptyScreensAreOnTheGroundInDark() {
    XCUIDevice.shared.appearance = .dark
    emptyScreens(Self.dark, "dark")
  }
}
