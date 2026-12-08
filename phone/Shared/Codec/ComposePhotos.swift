// Photos sent with a compose (docs/design/phone-composer.md, "Photos"): their limits (the owner's choice,
// decision:task:2026-12-08/1amcsr/bmrgej: 4 photos, 2048 pixels, never the originals), the `photos` marker in a
// compose's args, and the relay's inbox, the folder it fetches a command's photos into before bosun keeps them.
import Foundation

enum PhotoRules {
  /// At most this many photos go with one message.
  static let limit = 4
  /// The longest edge the phone scales a photo to.
  static let longEdge = 2048
  /// The most bytes one photo may have (bosun's limit too, lib/phone_photos.py): a 2048-pixel JPEG is about 1 MB.
  static let maxBytes = 8 * 1024 * 1024
  /// How every JPEG starts.
  static let jpegStart: [UInt8] = [0xFF, 0xD8, 0xFF]

  /// Why `raw` (args' `photos`) is not a count bosun takes: a number from 1 to 4, no leading zero.
  static func countProblem(_ raw: String) -> String? {
    guard let first = raw.first, first != "0", raw.allSatisfy(\.isASCII), raw.allSatisfy(\.isNumber),
      let count = Int(raw)
    else { return "photos must be a count from 1 to \(limit)" }
    return count > limit ? "at most \(limit) photos go with one message" : nil
  }

  /// How many photos a command's args say it carries; 0 for none (or a marker that is not a count).
  static func count(_ args: [String: String]) -> Int {
    guard let raw = args["photos"], countProblem(raw) == nil else { return 0 }
    return Int(raw) ?? 0
  }

  /// Why a photo of `size` bytes starting with `head` can't be sent on: empty, too big, or not a JPEG.
  static func problem(size: Int, head: Data) -> String? {
    if size <= 0 { return "a photo is empty" }
    if size > maxBytes { return "a photo is over \(maxBytes / (1024 * 1024)) MB" }
    return Array(head.prefix(jpegStart.count)) == jpegStart ? nil : "a photo is not a JPEG"
  }

  /// Whether a command id can name a folder of the inbox and bosun's kept photos (lib/phone_photos.py's
  /// `cmd-[A-Za-z0-9-]{1,80}`): letters, digits and dashes only, so never a path.
  static func folderable(_ commandId: String) -> Bool {
    (1...80).contains(commandId.count)
      && commandId.unicodeScalars.allSatisfy {
        $0.isASCII && (CharacterSet.alphanumerics.contains($0) || $0 == "-")
      }
  }
}

/// Why the relay couldn't place a photo in its inbox.
struct PhotoProblem: Error, Equatable, Sendable {
  var reason: String
}

/// The relay's folders for the photos of the commands it runs, one per command, removed once bosun has run.
protocol PhotoInbox: Sendable {
  /// An empty folder for the command's photos; what an earlier run left there is removed first.
  func folder(for commandId: String) throws -> URL
  /// Removes the folder and what is in it; a failure is left for bosun's daily prune.
  func remove(_ folder: URL)
}

/// The inbox in a folder of its own: `<state>/relay/inbox/cmd-<id>/`, mode 0700, where bosun's prune also
/// removes what a relay that died left (lib/phone_photos.py).
struct FolderPhotoInbox: PhotoInbox {
  var root: URL

  func folder(for commandId: String) throws -> URL {
    guard PhotoRules.folderable(commandId) else {
      throw PhotoProblem(reason: "an id that can't name a folder")
    }
    let folder = root.appendingPathComponent(Command.recordName(commandId), isDirectory: true)
    let files = FileManager.default
    try? files.removeItem(at: folder)
    try files.createDirectory(
      at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    return folder
  }

  func remove(_ folder: URL) {
    try? FileManager.default.removeItem(at: folder)
  }

  /// Copies the downloaded photo at `source` into `folder` as `<number>.jpg`, after checking its size and that it
  /// is a JPEG; a `PhotoProblem` says why not.
  static func place(_ source: URL, in folder: URL, number: Int) throws {
    let size = (try? source.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
    let head = (try? FileHandle(forReadingFrom: source)).flatMap { handle in
      defer { try? handle.close() }
      return try? handle.read(upToCount: PhotoRules.jpegStart.count)
    }
    if let problem = PhotoRules.problem(size: size, head: head ?? Data()) {
      throw PhotoProblem(reason: problem)
    }
    do {
      try FileManager.default.copyItem(at: source, to: folder.appendingPathComponent("\(number).jpg"))
    } catch {
      throw PhotoProblem(reason: "a photo couldn't be copied")
    }
  }
}
