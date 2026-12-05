import XCTest

@testable import BosunCodec

/// How often the engine reports while an ask is held: every 10 s only while a hold has a cap (`heldUntil`).
final class RelayEngineHoldTests: XCTestCase {
  /// The sample's held ask is a dialog with no cap (`heldUntil` null): the report stays at every 30 s.
  func testAHoldWithNoCapKeepsThe30SecondReport() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    let holdEnds = await rig.engine.holdEnds
    XCTAssertNil(holdEnds)
    for _ in 0..<5 {  // ticks 5 s apart, as the relay's timer makes them (a longer gap counts as a wake)
      rig.clock.advance(5)
      await rig.engine.tick(watchFired: false)
    }
    XCTAssertEqual(rig.bosun.calls("phone report").count, 1, "none at 10 or 20 s")
    rig.clock.advance(5)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.bosun.calls("phone report").count, 2, "the next at 30 s")
  }

  /// A held ask whose cap ends in 25 s: a report every 10 s, and one right when the hold ends.
  func testACappedHoldReportsEvery10SecondsAndAtItsEnd() async throws {
    let rig = RelayRig()
    let end = RelayFixture.start.addingTimeInterval(25)
    let report = try RelayFixture.reportDataEditingAsks({
      if $0["held"] as? Bool == true { $0["heldUntil"] = ISO.format(end) }
    })
    rig.bosun.reply("phone report", RelayFixture.ok(report))
    await rig.engine.tick(watchFired: false)
    let holdEnds = await rig.engine.holdEnds
    XCTAssertEqual(holdEnds, end)
    for _ in 0..<4 {
      rig.clock.advance(5)
      await rig.engine.tick(watchFired: false)
    }
    XCTAssertEqual(rig.bosun.calls("phone report").count, 3, "at 0, 10 and 20 s")
    rig.clock.advance(5)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.bosun.calls("phone report").count, 4, "at 25 s, when the hold ends")
  }
}
