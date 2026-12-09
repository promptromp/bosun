// A photo made ready to send with a compose (docs/design/phone-composer.md, "Photos"): scaled to at most 2048 pixels
// on its long edge, turned upright, and written again as a JPEG with none of the original's metadata (no GPS, no
// EXIF, no maker notes), whatever it was (HEIC, PNG, a JPEG from the camera). The owner's choice,
// decision:task:2026-12-08/1amcsr/bmrgej: never the original. ImageIO only, so the codec's tests check it on the Mac.
import Foundation
import ImageIO

enum PhotoEncoder {
  /// JPEG quality: a 2048-pixel photo comes out at about 1 MB.
  static let quality = 0.8

  /// The photo in `data` as a JPEG to send; nil when it can't be read as an image or the result is not one bosun
  /// takes (`PhotoRules.problem`).
  static func jpeg(_ data: Data) -> Data? {
    guard let source = CGImageSourceCreateWithData(data as CFData, nil),
      let image = CGImageSourceCreateThumbnailAtIndex(source, 0, thumbnailOptions)
    else { return nil }
    let out = NSMutableData()
    guard let destination = CGImageDestinationCreateWithData(out, "public.jpeg" as CFString, 1, nil) else {
      return nil
    }
    // A CGImage carries no metadata of its own: only what is passed here is written, so only the quality.
    let properties = [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary
    CGImageDestinationAddImage(destination, image, properties)
    guard CGImageDestinationFinalize(destination) else { return nil }
    let jpeg = out as Data
    return PhotoRules.problem(size: jpeg.count, head: jpeg) == nil ? jpeg : nil
  }

  /// Always from the full image (never an embedded preview), upright as it was shown, its long edge at most 2048.
  private static var thumbnailOptions: CFDictionary {
    [
      kCGImageSourceCreateThumbnailFromImageAlways: true,
      kCGImageSourceCreateThumbnailWithTransform: true,
      kCGImageSourceThumbnailMaxPixelSize: PhotoRules.longEdge,
      kCGImageSourceShouldCacheImmediately: true,
    ] as CFDictionary
  }
}

/// The photos of the composes this phone holds, in the App Group beside the queue (`composes.json`): one folder per
/// command, `<root>/<command id>/1.jpg ...`, kept until the compose ends (it leaves the queue), so that one held for
/// the network, sent again or edited still has them.
struct ComposePhotoFiles: Sendable {
  var root: URL

  func folder(_ id: String) -> URL { root.appendingPathComponent(id, isDirectory: true) }

  /// The command's photos, in the order they were added.
  func files(_ id: String) -> [URL] {
    let names = (try? FileManager.default.contentsOfDirectory(atPath: folder(id).path)) ?? []
    return names.filter { $0.hasSuffix(".jpg") }
      .sorted { (Int($0.dropLast(4)) ?? 0) < (Int($1.dropLast(4)) ?? 0) }
      .map { folder(id).appendingPathComponent($0) }
  }

  func read(_ id: String) -> [Data] { files(id).compactMap { try? Data(contentsOf: $0) } }

  /// Writes the photos for `id`, replacing any there; throws when one can't be written (nothing is left then).
  func write(_ photos: [Data], for id: String) throws {
    guard PhotoRules.folderable(id) else { throw PhotoProblem(reason: "an id that can't name a folder") }
    let files = FileManager.default
    try? files.removeItem(at: folder(id))
    guard !photos.isEmpty else { return }
    do {
      try files.createDirectory(at: folder(id), withIntermediateDirectories: true)
      for (index, photo) in photos.enumerated() {
        try photo.write(
          to: folder(id).appendingPathComponent("\(index + 1).jpg"),
          options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
      }
    } catch {
      try? files.removeItem(at: folder(id))
      throw PhotoProblem(reason: "the photos couldn't be kept on this phone")
    }
  }

  /// Removes the folders of every compose not in `keep` (one that ended: filed, cancelled, removed, expired).
  func tidy(keeping keep: Set<String>) {
    let names = (try? FileManager.default.contentsOfDirectory(atPath: root.path)) ?? []
    for name in names where !keep.contains(name) {
      try? FileManager.default.removeItem(at: folder(name))
    }
  }
}
