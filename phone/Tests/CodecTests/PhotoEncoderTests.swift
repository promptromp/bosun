import ImageIO
import XCTest

@testable import BosunCodec

/// A photo to send: scaled to 2048 pixels, upright, a JPEG without the original's GPS and EXIF; and the phone's files
/// of the photos each held compose has.
final class PhotoEncoderTests: XCTestCase {
  /// A JPEG of `width` x `height` with GPS, EXIF and TIFF metadata, as a camera writes one.
  private func cameraJPEG(width: Int, height: Int, type: String = "public.jpeg") throws -> Data {
    let space = CGColorSpaceCreateDeviceRGB()
    let context = try XCTUnwrap(
      CGContext(
        data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0, space: space,
        bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue))
    context.setFillColor(CGColor(red: 0.1, green: 0.5, blue: 0.5, alpha: 1))
    context.fill(CGRect(x: 0, y: 0, width: width, height: height))
    let image = try XCTUnwrap(context.makeImage())
    let out = NSMutableData()
    let destination = try XCTUnwrap(CGImageDestinationCreateWithData(out, type as CFString, 1, nil))
    let metadata: [CFString: Any] = [
      kCGImagePropertyGPSDictionary: [
        kCGImagePropertyGPSLatitude: 32.08, kCGImagePropertyGPSLatitudeRef: "N",
        kCGImagePropertyGPSLongitude: 34.78, kCGImagePropertyGPSLongitudeRef: "E",
      ],
      kCGImagePropertyExifDictionary: [kCGImagePropertyExifUserComment: "acme secret"],
      kCGImagePropertyTIFFDictionary: [kCGImagePropertyTIFFModel: "Acme Phone"],
    ]
    CGImageDestinationAddImage(destination, image, metadata as CFDictionary)
    XCTAssertTrue(CGImageDestinationFinalize(destination))
    return out as Data
  }

  private func properties(_ data: Data) throws -> [CFString: Any] {
    let source = try XCTUnwrap(CGImageSourceCreateWithData(data as CFData, nil))
    return try XCTUnwrap(CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any])
  }

  func testACameraPhotoLeavesWithoutItsMetadataAndAt2048() throws {
    let original = try cameraJPEG(width: 4032, height: 3024)
    XCTAssertNotNil(try properties(original)[kCGImagePropertyGPSDictionary], "the sample has GPS")

    let sent = try XCTUnwrap(PhotoEncoder.jpeg(original))
    let kept = try properties(sent)
    XCTAssertNil(kept[kCGImagePropertyGPSDictionary])
    XCTAssertNil((kept[kCGImagePropertyExifDictionary] as? [CFString: Any])?[kCGImagePropertyExifUserComment])
    XCTAssertNil((kept[kCGImagePropertyTIFFDictionary] as? [CFString: Any])?[kCGImagePropertyTIFFModel])
    XCTAssertEqual(kept[kCGImagePropertyPixelWidth] as? Int, 2048)
    XCTAssertEqual(kept[kCGImagePropertyPixelHeight] as? Int, 1536)
    XCTAssertNil(PhotoRules.problem(size: sent.count, head: sent))
  }

  func testAPNGBecomesAJPEGAndASmallPhotoIsNotEnlarged() throws {
    let sent = try XCTUnwrap(PhotoEncoder.jpeg(try cameraJPEG(width: 300, height: 200, type: "public.png")))
    XCTAssertEqual(Array(sent.prefix(3)), PhotoRules.jpegStart)
    XCTAssertEqual(try properties(sent)[kCGImagePropertyPixelWidth] as? Int, 300)
  }

  func testWhatIsNotAnImageIsRefused() {
    XCTAssertNil(PhotoEncoder.jpeg(Data("not a photo".utf8)))
  }

  func testThePhonesFilesFollowTheQueue() throws {
    let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: root) }
    let files = ComposePhotoFiles(root: root)
    let photos = (1...3).map { Data([0xFF, 0xD8, 0xFF, UInt8($0)]) }
    try files.write(photos, for: "1796380000-a1b2c3")
    try files.write([photos[0]], for: "1796380001-d4e5f6")
    XCTAssertEqual(files.read("1796380000-a1b2c3"), photos)
    XCTAssertEqual(files.files("1796380000-a1b2c3").map(\.lastPathComponent), ["1.jpg", "2.jpg", "3.jpg"])
    files.tidy(keeping: ["1796380001-d4e5f6"])
    XCTAssertEqual(files.read("1796380000-a1b2c3"), [])
    XCTAssertEqual(files.read("1796380001-d4e5f6").count, 1)
    XCTAssertThrowsError(try files.write(photos, for: "../escape"))
  }
}
