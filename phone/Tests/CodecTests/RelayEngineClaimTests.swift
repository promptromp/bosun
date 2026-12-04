import XCTest

@testable import BosunCodec

/// A command the relay claimed is recorded before it runs and kept until its finish lands, so it never stays
/// `running` and never runs twice; and the commands the table refuses or ignores never run.
final class RelayEngineClaimTests: XCTestCase {
  private let id = "1796380000-a1b2c3"

  func testAClaimIsRecordedBeforeTheCommandRuns() async throws {
    let rig = RelayRig()
    await rig.store.setCommands([RelayFixture.command(.refresh)])
    await rig.engine.tick(watchFired: false)

    let call = try XCTUnwrap(rig.bosun.calls("refresh").first)
    XCTAssertEqual(call.stateAtRun?.claimed[id]?.state, .running)
    XCTAssertEqual(rig.states.current.claimed, [:], "cleared once the finish landed")
    let events = await rig.store.events
    XCTAssertEqual(events.map(\.detail), ["\(id) ok"])
  }

  func testAFailedFinishIsRetriedWithTheSameResultAndNeverRunAgain() async throws {
    let rig = RelayRig()
    await rig.store.setCommands([RelayFixture.command(.refresh)])
    await rig.store.fail("finish", .other("CloudKit error 25"))
    await rig.engine.tick(watchFired: false)

    let kept = try XCTUnwrap(rig.states.current.claimed[id])
    XCTAssertEqual(kept.state, .done)
    XCTAssertEqual(kept.result, "ok")
    XCTAssertEqual(kept.finishedAt, RelayFixture.start)
    var events = await rig.store.events
    XCTAssertEqual(events, [], "the event waits for the finish")

    // Still failing: iCloud still lists it as requested, and it is not run again.
    rig.clock.advance(10)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.bosun.calls("refresh").count, 1)

    await rig.store.fail("finish", nil)
    rig.clock.advance(10)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.bosun.calls("refresh").count, 1, "a claimed command is never run again")
    let finished = await rig.store.finished
    XCTAssertEqual(finished.map(\.state), [.done])
    XCTAssertEqual(finished.map(\.result), ["ok"])
    XCTAssertEqual(finished.map(\.finishedAt), [RelayFixture.start], "the same result as the run's")
    XCTAssertEqual(rig.states.current.claimed, [:])
    events = await rig.store.events
    XCTAssertEqual(events.map(\.detail), ["\(id) ok"])
  }

  func testAClaimLeftByARelayThatDiedIsFinishedAsFailed() async throws {
    var state = RelayState()
    let (command, _) = RelayFixture.command(.refresh)
    var running = command
    running.state = .running
    state.claimed[id] = running
    let rig = RelayRig(state: state)
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.bosun.calls("refresh").count, 0, "never run again")
    let finished = await rig.store.finished
    XCTAssertEqual(finished.map(\.commandId), [id])
    XCTAssertEqual(finished.map(\.state), [.failed])
    XCTAssertEqual(finished.map(\.result), ["the relay restarted before it finished"])
    XCTAssertEqual(rig.states.current.claimed, [:])
  }

  func testAClaimThatCantBeRecordedIsFinishedNotRun() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    rig.states.failing(true)
    await rig.store.setCommands([RelayFixture.command(.refresh, age: 0)])
    rig.clock.advance(10)
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.bosun.calls("refresh").count, 0, "never run unrecorded")
    let finished = await rig.store.finished
    XCTAssertEqual(finished.map(\.state), [.failed])
    XCTAssertEqual(finished.map(\.result), ["the relay couldn't save its state"])
  }

  // MARK: The state file

  func testClaimsRoundTripAndAreReadLeniently() throws {
    var state = RelayState()
    state.claimed[id] = RelayFixture.command(.refresh).0
    let read = try XCTUnwrap(RelayState.read(try RelayState.encode(state)))
    XCTAssertEqual(read.claimed, state.claimed)

    let older = try XCTUnwrap(RelayState.read(Data(#"{"sweptAt":"2026-12-04T10:00:00Z"}"#.utf8)))
    XCTAssertEqual(older.claimed, [:], "a file from before claims")
    let unreadable = Data(#"{"claimed":{"x":{"action":"teleport"}},"deployment":"acme-laptop"}"#.utf8)
    let lenient = try XCTUnwrap(RelayState.read(unreadable))
    XCTAssertEqual(lenient.claimed, [:])
    XCTAssertEqual(lenient.deployment, "acme-laptop", "the rest of the file is kept")
  }

  func testOnlyRunningClaimsFailAtStart() {
    var state = RelayState()
    var running = RelayFixture.command(.refresh, id: "a").0
    running.state = .running
    var ended = RelayFixture.command(.refresh, id: "b").0
    ended.state = .done
    ended.result = "ok"
    state.claimed = ["a": running, "b": ended]
    state.failInterruptedClaims(at: RelayFixture.start)
    XCTAssertEqual(state.claimed["a"]?.state, .failed)
    XCTAssertEqual(state.claimed["a"]?.result, RelayState.restartedResult)
    XCTAssertEqual(state.claimed["a"]?.finishedAt, RelayFixture.start)
    XCTAssertEqual(state.claimed["b"], ended, "an outcome already kept is sent as it is")
  }

  // MARK: Refused and ignored commands

  func testARefusedCommandIsFinishedFailedNeverClaimedOrRun() async throws {
    let rig = RelayRig()
    await rig.store.setCommands([RelayFixture.command(.refresh, ["now": "1"])])
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.bosun.calls("refresh").count, 0)
    let claims = await rig.store.calls.filter { $0 == "claim" }
    XCTAssertEqual(claims, [])
    let finished = await rig.store.finished
    XCTAssertEqual(finished.map(\.state), [.failed])
    XCTAssertEqual(finished.map(\.result), ["refresh takes no arguments"])
  }

  func testACommandNotRequestedIsIgnored() async throws {
    let rig = RelayRig()
    var (command, createdAt) = RelayFixture.command(.refresh)
    command.state = .running
    await rig.store.setCommands([(command, createdAt)])
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.bosun.calls("refresh").count, 0)
    let calls = await rig.store.calls
    XCTAssertFalse(calls.contains("claim"))
    XCTAssertFalse(calls.contains("finish"))
  }
}
