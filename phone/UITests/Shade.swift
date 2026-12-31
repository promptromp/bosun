// The appearance a test launches the app in, and the check that a picture was taken in it. The app is told
// (`-bosunAppearance`), not the phone: an iOS 27 Simulator just made takes `XCUIDevice.shared.appearance`, reports it
// back and stays light until it is restarted, so that the iPhone's "dark" pictures equalled their light ones
// (task:2026-12-30/bfy39w). `AppearanceUITests` has the one test that needs the phone itself dark.
import XCTest

enum Shade: String {
  case light, dark

  /// The app's launch arguments for it: Settings' Appearance, already chosen.
  var arguments: [String] { ["-bosunAppearance", rawValue] }

  /// Whether a picture of this mean brightness (0 black, 1 white) can be in it. bosun's screens measure about 0.1-0.15
  /// dark and 0.8-0.97 light, and no brightness is both, so a dark picture that equals its light one always fails.
  func holds(_ brightness: Double) -> Bool { (brightness < 0.5) == (self == .dark) }

  /// The picture's mean brightness, from a small grey copy; nil when it can't be read.
  static func brightness(of image: CGImage) -> Double? {
    var pixels = [UInt8](repeating: 0, count: 32 * 32)
    let drawn = pixels.withUnsafeMutableBytes { bytes -> Bool in
      guard
        let context = CGContext(
          data: bytes.baseAddress, width: 32, height: 32, bitsPerComponent: 8, bytesPerRow: 32,
          space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue)
      else { return false }
      context.interpolationQuality = .medium
      context.draw(image, in: CGRect(x: 0, y: 0, width: 32, height: 32))
      return true
    }
    guard drawn else { return nil }
    return Double(pixels.reduce(0) { $0 + Int($1) }) / Double(pixels.count) / 255
  }
}

extension XCTestCase {
  /// Fails when a picture isn't in the appearance its name says.
  @MainActor func assertShade(
    _ shade: Shade, _ picture: XCUIScreenshot, _ name: String, file: StaticString = #filePath,
    line: UInt = #line
  ) {
    guard let brightness = picture.image.cgImage.flatMap(Shade.brightness) else {
      XCTFail("\(name): the picture can't be read", file: file, line: line)
      return
    }
    XCTAssertTrue(
      shade.holds(brightness),
      "\(name): not a \(shade.rawValue) picture (brightness \(String(format: "%.2f", brightness)))",
      file: file, line: line)
  }
}
