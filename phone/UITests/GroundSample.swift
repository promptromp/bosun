// The screen's colour at one point, for the tests that check bosun's ground (`Palette.ground`) is behind a screen.
import XCTest

enum Ground {
  /// `Palette.ground`'s two colours, as 8-bit sRGB.
  static let light: [Int] = [0xF6, 0xF5, 0xF1]
  static let dark: [Int] = [0x0D, 0x17, 0x20]

  /// The screen's colour at a point given as fractions of its width (`across`) and height (`down`), in sRGB 0-255, or
  /// [] without a screenshot. By default well below an empty state's words, clear of the tab bar, at the trailing side.
  @MainActor static func sample(across: CGFloat = 0.9, down: CGFloat = 0.72) -> [Int] {
    guard let cgImage = XCUIScreen.main.screenshot().image.cgImage else { return [] }
    let point = CGPoint(x: CGFloat(cgImage.width) * across, y: CGFloat(cgImage.height) * down)
    var pixel = [UInt8](repeating: 0, count: 4)
    let space = CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB()
    let drawn = pixel.withUnsafeMutableBytes { bytes -> Bool in
      guard
        let context = CGContext(
          data: bytes.baseAddress, width: 1, height: 1, bitsPerComponent: 8, bytesPerRow: 4, space: space,
          bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
      else { return false }
      // Core Graphics counts from the bottom: the image moved so that the point lands on the one pixel.
      context.draw(
        cgImage,
        in: CGRect(
          x: -point.x, y: point.y - CGFloat(cgImage.height) + 1, width: CGFloat(cgImage.width),
          height: CGFloat(cgImage.height)))
      return true
    }
    return drawn ? pixel.prefix(3).map(Int.init) : []
  }

  /// Whether a sample is the expected colour, within the screenshot's rounding.
  static func matches(_ sample: [Int], _ expected: [Int]) -> Bool {
    sample.count == 3 && zip(sample, expected).allSatisfy { abs($0 - $1) <= 6 }
  }
}

extension XCTestCase {
  @MainActor func assertGround(
    _ expected: [Int], _ screen: String, across: CGFloat = 0.9, down: CGFloat = 0.72,
    file: StaticString = #filePath, line: UInt = #line
  ) {
    let sample = Ground.sample(across: across, down: down)
    XCTAssertTrue(
      Ground.matches(sample, expected),
      "\(screen): the background is \(sample), not bosun's ground \(expected)", file: file, line: line)
  }
}
