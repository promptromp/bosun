import XCTest

@testable import BosunCodec

/// An id that can't name an iCloud record never reaches CloudKit: an ask is dropped with one line, a Mac whose id
/// can't is misconfigured, and nothing is saved or polled for it.
final class RelayEngineRecordNameTests: XCTestCase {
  private let permission = "toolu-0001:4242:session-a"
  private let question = "toolu-0002:4243:session-b"

  private func report(askIds: [String: String] = [:], macId: String? = nil) throws -> Data {
    var root = try XCTUnwrap(
      try JSONSerialization.jsonObject(with: RelayFixture.reportData()) as? [String: Any])
    var asks = try XCTUnwrap(root["asks"] as? [[String: Any]])
    for index in asks.indices {
      if let id = asks[index]["id"] as? String, let replaced = askIds[id] { asks[index]["id"] = replaced }
    }
    root["asks"] = asks
    if let macId {
      var mac = try XCTUnwrap(root["mac"] as? [String: Any])
      mac["id"] = macId
      root["mac"] = mac
    }
    return try JSONSerialization.data(withJSONObject: root)
  }

  func testAnAskWhoseIdCantNameARecordIsDropped() async throws {
    let rig = RelayRig()
    let bad = "_" + permission
    rig.bosun.reply("phone report", RelayFixture.ok(try report(askIds: [permission: bad])))
    await rig.engine.tick(watchFired: false)

    let saved = await rig.store.asks
    XCTAssertEqual(Set(saved.keys), [question], "the pass goes on with the other asks")
    XCTAssertNil(rig.states.current.sent[bad])
    let snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.lastError, "an ask id can't name an iCloud record")
    let macSaves = await rig.store.macSaves
    XCTAssertEqual(macSaves.count, 1, "the Mac record is still saved")
  }

  func testAMacIdThatCantNameARecordIsMisconfigured() async throws {
    let rig = RelayRig()
    rig.bosun.reply("phone report", RelayFixture.ok(try report(macId: "Büro-Mac")))
    await rig.engine.tick(watchFired: false)

    let snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.health, .misconfigured)
    XCTAssertEqual(
      snapshot.lastError, "this Mac's id can't name an iCloud record: use letters, digits, - and _")
    let calls = await rig.store.calls
    XCTAssertFalse(calls.contains("saveNewAsk"), "no ask is saved for this Mac")
    XCTAssertFalse(calls.contains("saveMac"))
    XCTAssertFalse(calls.contains("requestedCommands"), "commands aren't polled")
    XCTAssertNil(rig.states.current.deployment, "the bad id is never kept")

    rig.bosun.reply("phone report", RelayFixture.ok(try report(macId: "acme-laptop")))
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)
    let fixed = await rig.engine.snapshot
    XCTAssertEqual(fixed.health, .ok)
    let saves = await rig.store.macSaves
    XCTAssertEqual(saves.map(\.deployment), ["acme-laptop"])
  }

  func testAFallbackMacIdThatCantNameARecordPollsNothing() async throws {
    let clock = FakeClock()
    let states = FakeStates()
    let store = FakeStore()
    let bosun = FakeBosun(states: states)
    bosun.reply("phone report", RunResult(exit: 1, stdout: Data(), lastErrorLine: "boom"))
    let engine = RelayEngine(
      store: store, bosun: bosun, clock: clock, states: states, deploymentFallback: "_acme", build: "dev",
      inbox: FakeInbox())
    await engine.tick(watchFired: false)

    let calls = await store.calls
    XCTAssertFalse(calls.contains("requestedCommands"))
    let health = await engine.health
    XCTAssertEqual(health, .misconfigured)
  }
}
