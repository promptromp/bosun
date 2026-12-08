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

  /// Every pixel of a rectangle given in points (`frame`, within `screen`), in sRGB 0-255; [] without a screenshot.
  @MainActor static func pixels(in frame: CGRect, screen: CGRect) -> [[Int]] {
    guard let cgImage = XCUIScreen.main.screenshot().image.cgImage, screen.width > 0 else { return [] }
    let scale = CGFloat(cgImage.width) / screen.width
    let area = CGRect(
      x: frame.minX * scale, y: frame.minY * scale, width: frame.width * scale, height: frame.height * scale
    ).integral.intersection(CGRect(x: 0, y: 0, width: cgImage.width, height: cgImage.height))
    guard let cropped = cgImage.cropping(to: area) else { return [] }
    let width = cropped.width
    let height = cropped.height
    var bytes = [UInt8](repeating: 0, count: width * height * 4)
    let space = CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB()
    let drawn = bytes.withUnsafeMutableBytes { buffer -> Bool in
      guard
        let context = CGContext(
          data: buffer.baseAddress, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
          space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
      else { return false }
      context.draw(cropped, in: CGRect(x: 0, y: 0, width: width, height: height))
      return true
    }
    guard drawn else { return [] }
    return stride(from: 0, to: bytes.count, by: 4).map { index in
      [Int(bytes[index]), Int(bytes[index + 1]), Int(bytes[index + 2])]
    }
  }

  /// A sample taken again until it is the expected colour, for up to `timeout` seconds; the last one taken. A switch of
  /// the phone's appearance (`XCUIDevice.shared.appearance`) reaches the app a moment after the test makes it, later
  /// on an iPad, so a screen sampled at once could still show the old one. The timeout is only a failsafe.
  @MainActor static func awaited(_ expected: [Int], timeout: TimeInterval = 5, _ take: () -> [Int]) -> [Int] {
    let deadline = Date().addingTimeInterval(timeout)
    var sample = take()
    while !matches(sample, expected), Date() < deadline { sample = take() }
    return sample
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
    let sample = Ground.awaited(expected) { Ground.sample(across: across, down: down) }
    XCTAssertTrue(
      Ground.matches(sample, expected),
      "\(screen): the background is \(sample), not bosun's ground \(expected)", file: file, line: line)
  }
}
