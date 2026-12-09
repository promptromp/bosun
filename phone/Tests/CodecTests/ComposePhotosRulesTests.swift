import XCTest

@testable import BosunCodec

/// The photos' rules the phone and the relay share: the count bosun takes, a reply's photos, and what a photo must be.
final class ComposePhotosRulesTests: XCTestCase {
  func testTheCountIsOneToFour() {
    XCTAssertNil(PhotoRules.countProblem("1"))
    XCTAssertNil(PhotoRules.countProblem("4"))
    XCTAssertEqual(PhotoRules.countProblem("5"), "at most 4 photos go with one message")
    for bad in ["0", "02", "two", "", "٣", "-1"] {
      XCTAssertEqual(PhotoRules.countProblem(bad), "photos must be a count from 1 to 4", bad)
    }
    XCTAssertEqual(PhotoRules.count(["photos": "3"]), 3)
    XCTAssertEqual(PhotoRules.count(["photos": "9"]), 0)
    XCTAssertEqual(PhotoRules.count([:]), 0)
  }

  func testNewWorkAndARepliesTakePhotos() {
    XCTAssertNil(ComposeRules.problem(["text": "this screen", "photos": "2"]))
    XCTAssertNil(ComposeRules.problem(["text": "and this", "item": "task:2026-12-04/kyg4gd", "photos": "1"]))
    XCTAssertEqual(
      ComposeRules.problem(["text": "x", "item": "task:2026-12-04/kyg4gd", "hint": "task"]),
      "a reply takes only item, text and photos")
    XCTAssertEqual(
      ComposeRules.problem(["text": "x", "photos": "5"]), "at most 4 photos go with one message")
  }

  func testAPhotoIsANonEmptyJPEGUnderTheLimit() {
    let jpeg = Data([0xFF, 0xD8, 0xFF, 0xE0])
    XCTAssertNil(PhotoRules.problem(size: 4, head: jpeg))
    XCTAssertEqual(PhotoRules.problem(size: 0, head: jpeg), "a photo is empty")
    XCTAssertEqual(PhotoRules.problem(size: PhotoRules.maxBytes + 1, head: jpeg), "a photo is over 8 MB")
    let png = Data([0x89, 0x50, 0x4E, 0x47])
    XCTAssertEqual(PhotoRules.problem(size: 8, head: png), "a photo is not a JPEG")
  }

  func testTheInboxPlacesOnlyCheckedPhotos() throws {
    let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    defer { try? FileManager.default.removeItem(at: root) }
    let inbox = FolderPhotoInbox(root: root)
    let folder = try inbox.folder(for: "1796380000-a1b2c3")
    let good = root.appendingPathComponent("good")
    try Data([0xFF, 0xD8, 0xFF, 0xE0, 1]).write(to: good)
    try FolderPhotoInbox.place(good, in: folder, number: 1)
    let png = root.appendingPathComponent("png")
    try Data([0x89, 0x50, 0x4E, 0x47, 1]).write(to: png)
    XCTAssertThrowsError(try FolderPhotoInbox.place(png, in: folder, number: 2)) { error in
      XCTAssertEqual(error as? PhotoProblem, PhotoProblem(reason: "a photo is not a JPEG"))
    }
    XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: folder.path), ["1.jpg"])
    let attributes = try FileManager.default.attributesOfItem(atPath: folder.path)
    XCTAssertEqual((attributes[.posixPermissions] as? NSNumber)?.intValue, 0o700)
    // A second run of the same command starts from an empty folder.
    let again = try inbox.folder(for: "1796380000-a1b2c3")
    XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: again.path), [])
    inbox.remove(folder)
    XCTAssertFalse(FileManager.default.fileExists(atPath: folder.path))
    XCTAssertThrowsError(try inbox.folder(for: "../x"))
  }
}

/// The composer's photo rules: a Mac that doesn't take them, the remove button's size, the args' marker.
final class ComposerPhotoRulesTests: XCTestCase {
  func testPhotosToAMacThatDoesntTakeThemAreRefused() {
    XCTAssertNil(ComposerRules.photosRefusal(count: 0, takesPhotos: false))
    XCTAssertNil(ComposerRules.photosRefusal(count: 2, takesPhotos: true))
    XCTAssertEqual(
      ComposerRules.photosRefusal(count: 1, takesPhotos: false),
      "This Mac doesn't take photos yet: remove them, or send to another Mac.")
  }

  func testTheRemoveButtonNeverCoversThePhoto() {
    // The largest text size scales the glyph to about 60 points; the thumbnail stops at 88.
    let side = ComposerRules.thumbnailSide(scaled: 150)
    XCTAssertEqual(side, 88)
    XCTAssertLessThanOrEqual(ComposerRules.removeSide(thumbnail: side, scaled: 60), side / 3)
    XCTAssertEqual(ComposerRules.removeSide(thumbnail: 64, scaled: 20), 22)
    XCTAssertEqual(ComposerRules.thumbnailSide(scaled: 40), 64)
  }

  func testTheMarker() {
    XCTAssertNil(ComposerRules.photosArg(0))
    XCTAssertEqual(ComposerRules.photosArg(3), "3")
  }

  func testTheDemoMacsThatTakePhotos() {
    let macs = DemoData.withCompose(DemoData.macs(now: Date()), now: Date())
    let taking = macs.filter(\.status.takesPhotos).map(\.deployment)
    XCTAssertEqual(taking, ["Home", "Work"])
  }
}
