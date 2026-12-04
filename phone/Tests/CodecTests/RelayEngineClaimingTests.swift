import XCTest

@testable import BosunCodec

/// A claim whose outcome the relay doesn't know (its reply lost, or the relay gone before it was recorded) is
/// finished as failed and never run, so no command stays `running` in iCloud for ever.
final class RelayEngineClaimingTests: XCTestCase {
  private let id = "1796380000-a1b2c3"

  func testAClaimingEntryIsRecordedBeforeTheClaim() async throws {
    let rig = RelayRig()
    rig.states.failing(true)
    await rig.store.setCommands([RelayFixture.command(.refresh)])
    await rig.engine.tick(watchFired: false)

    let calls = await rig.store.calls
    XCTAssertFalse(calls.contains("claim"), "no claim the state file doesn't know of")
    XCTAssertEqual(rig.bosun.calls("refresh").count, 0)
    let finished = await rig.store.finished
    XCTAssertEqual(finished.map(\.result), ["the relay couldn't save its state"])
  }

  func testAClaimWhoseReplyIsLostIsFinishedAsFailedNotRun() async throws {
    let rig = RelayRig()
    await rig.store.setCommands([RelayFixture.command(.refresh)])
    await rig.store.loseClaimReply(.other("CloudKit error 4"))
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.bosun.calls("refresh").count, 0)
    let finished = await rig.store.finished
    XCTAssertEqual(finished.map(\.commandId), [id])
    XCTAssertEqual(finished.map(\.state), [.failed])
    XCTAssertEqual(finished.map(\.result), [RelayState.lostResult])
    XCTAssertEqual(rig.states.current.claiming, [:])
    XCTAssertEqual(rig.states.current.claimed, [:])
  }

  func testALostClaimWhoseFinishFailsIsRetriedAndNeverRun() async throws {
    let rig = RelayRig()
    await rig.store.setCommands([RelayFixture.command(.refresh)])
    await rig.store.loseClaimReply(.network)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(
      rig.states.current.claimed[id]?.result, RelayState.lostResult, "kept until its finish lands")

    await rig.store.loseClaimReply(nil)
    rig.clock.advance(60)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.bosun.calls("refresh").count, 0, "never run, though iCloud may still list it")
    let finished = await rig.store.finished
    XCTAssertEqual(finished.map(\.result), [RelayState.lostResult])
    XCTAssertEqual(rig.states.current.claimed, [:])
  }

  func testAClaimTakenByAnotherPollerLeavesNothing() async throws {
    let rig = RelayRig()
    await rig.store.setCommands([RelayFixture.command(.refresh)])
    await rig.store.setClaimWins(false)
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.bosun.calls("refresh").count, 0)
    let finished = await rig.store.finished
    XCTAssertEqual(finished, [])
    XCTAssertEqual(rig.states.current.claiming, [:])
  }

  func testAClaimingEntryFoundAtStartIsFinishedAsFailed() async throws {
    var state = RelayState()
    state.claiming[id] = RelayFixture.command(.refresh).0
    let rig = RelayRig(state: state)
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.bosun.calls("refresh").count, 0)
    let finished = await rig.store.finished
    XCTAssertEqual(finished.map(\.commandId), [id])
    XCTAssertEqual(finished.map(\.state), [.failed])
    XCTAssertEqual(finished.map(\.result), [RelayState.lostResult])
    XCTAssertEqual(rig.states.current.claiming, [:])
    XCTAssertEqual(rig.states.current.claimed, [:])
  }

  func testClaimingEntriesAreReadLeniently() throws {
    var state = RelayState()
    state.claiming[id] = RelayFixture.command(.refresh).0
    let read = try XCTUnwrap(RelayState.read(try RelayState.encode(state)))
    XCTAssertEqual(read.claiming, state.claiming)
    let unreadable = Data(#"{"claiming":{"x":{"action":"teleport"}},"deployment":"acme-laptop"}"#.utf8)
    let lenient = try XCTUnwrap(RelayState.read(unreadable))
    XCTAssertEqual(lenient.claiming, [:])
    XCTAssertEqual(lenient.deployment, "acme-laptop")
  }
}
