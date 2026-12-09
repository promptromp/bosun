import XCTest

@testable import BosunCodec

/// A compose with photos through the relay: they are fetched only after the claim, into a folder of the inbox that
/// bosun is given with `--photos` and that is removed after; the finish takes them out of iCloud, also after a
/// restart; photos that don't arrive, or a folder that can't be made, fail the compose without running bosun.
final class RelayComposePhotosTests: XCTestCase {
  private let jpeg = Data([0xFF, 0xD8, 0xFF, 0xE0, 0, 0, 0, 0])
  private let filed =
    #"{"exit":0,"item":"task:2026-12-04/kyg4gd","state":"accepted","repeat":false,"error":null}"#
  private let id = "1796380000-a1b2c3"

  private func rig(photos: Int, stored: Int) async -> RelayRig {
    let rig = RelayRig()
    rig.bosun.reply("phone compose", RelayFixture.ok(Data(filed.utf8)))
    await rig.store.setCommands([
      RelayFixture.command(.compose, ["text": "this screen", "photos": "\(photos)"], id: id)
    ])
    await rig.store.setPhotos(id, Array(repeating: jpeg, count: stored))
    return rig
  }

  func testThePhotosGoToBosunInTheInboxAndLeaveIt() async throws {
    let rig = await rig(photos: 2, stored: 2)
    await rig.engine.tick(watchFired: false)

    let calls = await rig.store.calls
    let claim = try XCTUnwrap(calls.firstIndex(of: "claim"))
    let fetch = try XCTUnwrap(calls.firstIndex(of: "fetchPhotos"))
    XCTAssertLessThan(claim, fetch, "photos are fetched only once the command is this relay's")
    let folder = try XCTUnwrap(rig.inbox.made.first)
    XCTAssertEqual(folder.lastPathComponent, "cmd-\(id)")
    let call = try XCTUnwrap(rig.bosun.calls("phone compose").first)
    XCTAssertEqual(
      call.args, ["phone", "compose", "--command", "cmd-\(id)", "--json", "--photos", folder.path])
    XCTAssertEqual(call.input, #"{"photos":"2","text":"this screen"}"#)
    XCTAssertEqual(rig.inbox.removed, [folder])
    XCTAssertFalse(FileManager.default.fileExists(atPath: folder.path))
    let finished = await rig.store.finished
    XCTAssertEqual(finished.map(\.state), [.done])
    XCTAssertEqual(finished.first?.args["photos"], "2", "the finish knows to take the photos out of iCloud")
  }

  func testPhotosThatDidntAllArriveFailTheComposeWithoutBosun() async throws {
    let rig = await rig(photos: 2, stored: 1)
    await rig.engine.tick(watchFired: false)

    XCTAssertTrue(rig.bosun.calls("phone compose").isEmpty)
    let finished = await rig.store.finished
    XCTAssertEqual(finished.map(\.state), [.failed])
    XCTAssertEqual(finished.first?.result, RelayEngine.photosNotFetched)
    XCTAssertEqual(rig.inbox.removed.count, 1)
  }

  func testAFetchICloudRefusesFailsTheCompose() async throws {
    let rig = await rig(photos: 1, stored: 1)
    await rig.store.fail("fetchPhotos", .other("a photo is not a JPEG"))
    await rig.engine.tick(watchFired: false)

    XCTAssertTrue(rig.bosun.calls("phone compose").isEmpty)
    let finished = await rig.store.finished
    XCTAssertEqual(finished.first?.result, RelayEngine.photosNotFetched)
  }

  func testAnInboxThatCantBeMadeFailsTheCompose() async throws {
    let rig = await rig(photos: 1, stored: 1)
    rig.inbox.failing = true
    await rig.engine.tick(watchFired: false)

    XCTAssertTrue(rig.bosun.calls("phone compose").isEmpty)
    let calls = await rig.store.calls
    XCTAssertFalse(calls.contains("fetchPhotos"))
    let finished = await rig.store.finished
    XCTAssertEqual(finished.first?.result, RelayEngine.photosNotFetched)
  }

  func testAComposeWithoutPhotosFetchesNone() async throws {
    let rig = RelayRig()
    rig.bosun.reply("phone compose", RelayFixture.ok(Data(filed.utf8)))
    await rig.store.setCommands([RelayFixture.command(.compose, ["text": "plain"], id: id)])
    await rig.engine.tick(watchFired: false)

    let calls = await rig.store.calls
    XCTAssertFalse(calls.contains("fetchPhotos"))
    XCTAssertTrue(rig.inbox.made.isEmpty)
    XCTAssertEqual(rig.bosun.calls("phone compose").first?.args.contains("--photos"), false)
  }

  func testAFinishAfterARestartStillTakesThePhotosOut() async throws {
    let rig = await rig(photos: 1, stored: 1)
    await rig.store.fail("finish", .network)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.states.current.claimed[id]?.args, ["photos": "1"], "only the marker is kept")

    let again = rig.restarted()
    await again.store.fail("finish", nil)
    again.clock.advance(60)
    await again.engine.tick(watchFired: false)
    let finished = await again.store.finished
    XCTAssertEqual(finished.last?.args["photos"], "1")
    XCTAssertEqual(again.bosun.calls("phone compose").count, 0, "never run again")
  }

  func testAnExpiredComposeWithPhotosStillTakesThemOut() async throws {
    let rig = RelayRig()
    await rig.store.setCommands([
      RelayFixture.command(.compose, ["text": "old", "photos": "1"], id: id, age: 86_401)
    ])
    await rig.engine.tick(watchFired: false)
    let finished = await rig.store.finished
    XCTAssertEqual(finished.map(\.state), [.expired])
    XCTAssertEqual(finished.first?.args["photos"], "1")
  }
}
