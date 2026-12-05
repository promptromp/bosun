import CloudKit
import XCTest

@testable import BosunCodec

/// A store call iCloud refuses is a state, `storeFailed`: only a call that succeeded counts as reaching iCloud, and
/// `lastGoodPoll` moves only on a pass with no store error.
final class RelayEngineStoreFailedTests: XCTestCase {
  func testARefusedWriteIsStoreFailed() async throws {
    let rig = RelayRig()
    await rig.store.fail("saveNewAsk", .other("CloudKit error 25"))
    await rig.engine.tick(watchFired: false)

    let snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.health, .storeFailed)
    XCTAssertNil(snapshot.lastGoodPoll)
    XCTAssertEqual(snapshot.lastError, "saving an ask: iCloud refused it")
  }

  func testStoreFailedStaysUntilTheRefusedWorkSucceeds() async throws {
    let rig = RelayRig()
    // Without the held ask the report waits 30 s, so the pass at +10 s polls only commands.
    let unheld = try RelayFixture.reportData(dropping: ["wait-1796376300000:4244:session-c"])
    rig.bosun.reply("phone report", RelayFixture.ok(unheld))
    await rig.store.fail("saveNewAsk", .other("CloudKit error 25"))
    await rig.engine.tick(watchFired: false)

    // A commands-only pass with no store error: the asks still aren't saved, so it isn't ok.
    rig.clock.advance(10)
    await rig.engine.tick(watchFired: false)
    let reports = rig.bosun.calls("phone report").count
    XCTAssertEqual(reports, 1, "this pass ran no report")
    var snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.health, .storeFailed)
    XCTAssertEqual(snapshot.lastError, "saving an ask: iCloud refused it")
    XCTAssertEqual(snapshot.lastGoodPoll, rig.clock.now(), "that pass itself had no store error")

    await rig.store.fail("saveNewAsk", nil)
    rig.clock.advance(21)
    await rig.engine.tick(watchFired: false)
    snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.health, .ok)
    XCTAssertNil(snapshot.lastError)
  }

  func testAChangedRecordDoesNotMoveLastGoodPoll() async throws {
    let rig = RelayRig()
    await rig.store.setCommands([RelayFixture.command(.refresh)])
    await rig.store.fail("finish", .changed)
    await rig.engine.tick(watchFired: false)

    let snapshot = await rig.engine.snapshot
    XCTAssertNil(snapshot.lastGoodPoll)
    XCTAssertNotEqual(snapshot.health, .storeFailed, "another poller's write is not a refusal")
  }

  func testAnExistingAskIsNoStoreError() async throws {
    let store = FakeStore()
    for ask in try RelayFixture.report().asks { await store.preload(ask.record(deployment: "acme-laptop")) }
    let rig = RelayRig(store: store)
    await rig.engine.tick(watchFired: false)
    let snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.health, .ok)
    XCTAssertEqual(snapshot.lastGoodPoll, rig.clock.now())
  }

  func testStoreFailedIsInTheStatus() throws {
    let snapshot = RelayStatus(
      health: .storeFailed, lastGoodPoll: nil, lastError: "saving an ask: iCloud refused it",
      pausedUntil: nil,
      openAsks: 0, build: "dev")
    let printed = RelayStatusOutput.json(snapshot: try RelayStatusOutput.encode(snapshot), running: true)
    let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: printed) as? [String: Any])
    XCTAssertEqual(object["health"] as? String, "storeFailed")
  }

  // MARK: The error codes

  func testAccountTemporarilyUnavailableIsNoAccount() {
    XCTAssertEqual(
      StoreError.from(code: CloudErrorCode.accountTemporarilyUnavailable, retryAfter: nil), .noAccount)
  }

  func testAZoneGoneIsTold() {
    XCTAssertTrue(CloudErrorCode.zoneGone(CloudErrorCode.zoneNotFound))
    XCTAssertTrue(CloudErrorCode.zoneGone(CloudErrorCode.userDeletedZone))
    XCTAssertFalse(CloudErrorCode.zoneGone(CloudErrorCode.serverRecordChanged))
    XCTAssertEqual(
      StoreError.from(code: CloudErrorCode.zoneNotFound, retryAfter: nil), .other("CloudKit error 26"))
  }

  func testTheNewConstantsAreCloudKitsRawValues() {
    let pairs: [(Int, CKError.Code)] = [
      (CloudErrorCode.zoneNotFound, .zoneNotFound),
      (CloudErrorCode.userDeletedZone, .userDeletedZone),
      (CloudErrorCode.accountTemporarilyUnavailable, .accountTemporarilyUnavailable),
    ]
    for (constant, code) in pairs { XCTAssertEqual(constant, code.rawValue, "\(code)") }
  }
}
