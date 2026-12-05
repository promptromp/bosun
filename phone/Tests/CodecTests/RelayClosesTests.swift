import XCTest

@testable import BosunCodec

/// The Closes record: saved when the closed set changes, at once, and at no other time.
final class RelayClosesTests: XCTestCase {
  private let start = Date(timeIntervalSince1970: 1_800_000_000)
  private let permission = "toolu-0001:4242:session-a"
  private let question = "toolu-0002:4243:session-b"

  private func state(closed: [String: TimeInterval], saved: [String: TimeInterval]?) -> RelayState {
    var state = RelayState()
    state.closed = closed.mapValues { start.addingTimeInterval($0) }
    state.closesSaved = saved?.mapValues { start.addingTimeInterval($0) }
    return state
  }

  // MARK: The decision

  func testNothingClosedYetIsNotDue() {
    XCTAssertFalse(RelayAsks.closesDue(state(closed: [:], saved: nil), now: start))
  }

  func testTheFirstCloseIsDue() {
    XCTAssertTrue(RelayAsks.closesDue(state(closed: ["a": 0], saved: nil), now: start))
  }

  func testAnUnchangedSetIsNotDueHoweverLongAgo() {
    let unchanged = state(closed: ["a": 0], saved: ["a": 0])
    XCTAssertFalse(RelayAsks.closesDue(unchanged, now: start))
    XCTAssertFalse(RelayAsks.closesDue(unchanged, now: start.addingTimeInterval(3_600)), "no heartbeat")
  }

  func testANewCloseIsDue() {
    XCTAssertTrue(RelayAsks.closesDue(state(closed: ["a": 0, "b": 60], saved: ["a": 0]), now: start))
  }

  func testAReopenIsDue() {
    XCTAssertTrue(RelayAsks.closesDue(state(closed: ["a": 0], saved: ["a": 0, "b": 0]), now: start))
    XCTAssertTrue(
      RelayAsks.closesDue(state(closed: [:], saved: ["b": 0]), now: start), "the last one reopened")
  }

  func testAnIdAgingOutIsNoChange() {
    // `closing` dropped `a` after 24 hours; the record still lists it, which is no reason to save (or push).
    let aged = state(closed: ["b": 80_000], saved: ["a": 0, "b": 80_000])
    XCTAssertFalse(RelayAsks.closesDue(aged, now: start.addingTimeInterval(86_400.5)))
    XCTAssertTrue(
      RelayAsks.closesDue(aged, now: start.addingTimeInterval(86_399)),
      "not aged out yet: `a` left for another reason")
  }

  func testAnIdClosedAgainAfterAgingOutIsDue() {
    let again = state(closed: ["a": 90_000], saved: ["a": 0])
    XCTAssertTrue(RelayAsks.closesDue(again, now: start.addingTimeInterval(90_000)))
  }

  // MARK: The engine

  func testAClosedAskSavesTheClosesRecordInTheSameTick() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    var saves = await rig.store.closesSaves
    XCTAssertEqual(saves, [], "nothing closed yet")

    rig.bosun.reply("phone report", RelayFixture.ok(try RelayFixture.reportData(dropping: [permission])))
    rig.clock.advance(2)
    await rig.engine.tick(watchFired: true)

    saves = await rig.store.closesSaves
    let saved = try XCTUnwrap(saves.last)
    XCTAssertEqual(saves.count, 1)
    XCTAssertEqual(saved.deployment, "acme-laptop")
    XCTAssertEqual(saved.savedAt, rig.clock.now())
    XCTAssertEqual(saved.closed, [permission: rig.clock.now()], "the same ids and times as `closed`")
    XCTAssertEqual(rig.states.current.closesSaved, saved.closed)
    let calls = await rig.store.calls
    let closesAt = try XCTUnwrap(calls.firstIndex(of: "saveCloses"))
    XCTAssertLessThan(closesAt, try XCTUnwrap(calls.lastIndex(of: "saveMac")), "before the Mac record")
  }

  func testAnUnchangedSetIsNeverSavedAgain() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    rig.bosun.reply("phone report", RelayFixture.ok(try RelayFixture.reportData(dropping: [permission])))
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)
    for _ in 0..<12 {
      rig.clock.advance(31)
      await rig.engine.tick(watchFired: false)
    }
    let saves = await rig.store.closesSaves
    XCTAssertEqual(saves.count, 1, "not on the Mac record's 5-minute save, not on any report")
    let macSaves = await rig.store.macSaves
    XCTAssertGreaterThan(macSaves.count, 2, "while the Mac record keeps its heartbeat")
  }

  func testEachNewCloseSavesTheWholeSet() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    rig.bosun.reply("phone report", RelayFixture.ok(try RelayFixture.reportData(dropping: [permission])))
    rig.clock.advance(1)
    await rig.engine.tick(watchFired: true)
    rig.bosun.reply(
      "phone report", RelayFixture.ok(try RelayFixture.reportData(dropping: [permission, question])))
    rig.clock.advance(1)
    await rig.engine.tick(watchFired: true)

    let saves = await rig.store.closesSaves
    XCTAssertEqual(saves.map { Set($0.closed.keys) }, [[permission], [permission, question]])
  }

  func testAFailedSaveIsTriedAgainAtTheNextReportNotEveryTick() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    await rig.store.fail("saveCloses", .other("unknown record type"))
    rig.bosun.reply("phone report", RelayFixture.ok(try RelayFixture.reportData(dropping: [permission])))
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)

    var tries = await rig.store.calls.filter { $0 == "saveCloses" }
    XCTAssertEqual(tries.count, 1)
    XCTAssertNil(rig.states.current.closesSaved, "still due")
    let macSaves = await rig.store.macSaves
    XCTAssertEqual(macSaves.count, 2, "a refused Closes record doesn't hold back the Mac record")
    let snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.health, .storeFailed)
    XCTAssertEqual(snapshot.lastError, "saving the closes record: iCloud refused it")

    for _ in 0..<5 {
      rig.clock.advance(1)
      await rig.engine.tick(watchFired: false)
    }
    tries = await rig.store.calls.filter { $0 == "saveCloses" }
    XCTAssertEqual(tries.count, 1, "no report ran, so no retry")

    await rig.store.fail("saveCloses", nil)
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)
    let saves = await rig.store.closesSaves
    XCTAssertEqual(saves.map { Set($0.closed.keys) }, [[permission]])
    let health = await rig.engine.health
    XCTAssertEqual(health, .ok)
  }

  func testANetworkErrorOnTheClosesRecordEndsThePass() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    await rig.store.fail("saveCloses", .network)
    rig.bosun.reply("phone report", RelayFixture.ok(try RelayFixture.reportData(dropping: [permission])))
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)
    let macSaves = await rig.store.macSaves
    XCTAssertEqual(macSaves.count, 1, "the pass ended: no second call into a network that is down")
    let health = await rig.engine.health
    XCTAssertEqual(health, .offline)
  }

  func testARestartDoesNotSaveAgain() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    rig.bosun.reply("phone report", RelayFixture.ok(try RelayFixture.reportData(dropping: [permission])))
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)

    let again = rig.restarted()
    again.bosun.reply("phone report", RelayFixture.ok(try RelayFixture.reportData(dropping: [permission])))
    again.clock.advance(31)
    await again.engine.tick(watchFired: false)
    let saves = await again.store.closesSaves
    XCTAssertEqual(saves.count, 1)
  }

  func testAnUpgradedRelaySavesWhatItClosedOnce() async throws {
    // An ask closed before this build, not in the sample report (an ask it lists is open again).
    let earlier = "toolu-0000:4241:session-a"
    var old = RelayState()
    old.closed = [earlier: RelayFixture.start.addingTimeInterval(-60)]
    old.deployment = "acme-laptop"
    let rig = RelayRig(state: old)
    await rig.engine.tick(watchFired: false)
    let saves = await rig.store.closesSaves
    XCTAssertEqual(saves.map { Set($0.closed.keys) }, [[earlier]], "a state file from before Closes")
  }
}
