import XCTest

@testable import BosunCodec

/// The relay's log of how iCloud answers it (task:2026-12-14/z2fag9): each error once until a fully good poll,
/// each throttle's wait, each change of health with how long the one before lasted, every line with its time.
final class RelayHealthLogTests: XCTestCase {
  private func at(_ seconds: TimeInterval) -> String {
    ISO.format(RelayFixture.start.addingTimeInterval(seconds))
  }

  func testOfflineIsOneLineAndTheReturnSaysHowLongItLasted() async throws {
    let rig = RelayRig()
    await rig.store.failAll(.network)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(
      rig.log.lines,
      [
        "\(at(0)) health offline (was ok for 0 s): saving an ask: no network; "
          + "trying again after 5, 10, 20, 40, then every 60 s"
      ])

    // Still offline at the next tries, whatever call meets it: nothing new.
    for wait in [5.0, 10, 20] {
      rig.clock.advance(wait)
      await rig.engine.tick(watchFired: false)
    }
    XCTAssertEqual(rig.log.lines.count, 1, "offline is one line, not one a try: \(rig.log.lines)")

    await rig.store.failAll(nil)
    rig.clock.advance(40)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.log.lines.last, "\(at(75)) health ok (was offline for 75 s)")
  }

  func testAThrottleLogsItsWaitAndWhenWorkResumes() async throws {
    let rig = RelayRig()
    await rig.store.fail("saveNewAsk", .throttled(retryAfter: 30))
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(
      rig.log.lines,
      [
        "\(at(0)) iCloud asked to wait 30 s: nothing runs until \(at(30))",
        "\(at(0)) health throttled (was ok for 0 s): saving an ask: iCloud asked to wait 30 s",
      ])

    await rig.store.fail("saveNewAsk", nil)
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.log.lines.last, "\(at(31)) health ok (was throttled for 31 s)")
  }

  func testARefusedWriteIsLoggedOnceUntilAFullyGoodPass() async throws {
    let rig = RelayRig()
    let later = try XCTUnwrap(RelayFixture.report().asks.first?.id)
    rig.bosun.reply("phone report", RelayFixture.ok(try RelayFixture.reportData(dropping: [later])))
    await rig.store.fail("saveNewAsk", .other("quota"))
    await rig.engine.tick(watchFired: false)
    rig.clock.advance(30)
    await rig.engine.tick(watchFired: false)
    let refused = "error: saving an ask: iCloud refused it"
    XCTAssertEqual(rig.log.lines.filter { $0.hasSuffix(refused) }.count, 1, "\(rig.log.lines)")

    await rig.store.fail("saveNewAsk", nil)
    rig.clock.advance(30)
    await rig.engine.tick(watchFired: false)
    let good = await rig.engine.lastGoodPoll
    XCTAssertEqual(good, rig.clock.now(), "the pass was fully good")

    // The ask left out comes, and is refused the same way: its error is news again.
    rig.bosun.reply("phone report", RelayFixture.ok(try RelayFixture.reportData()))
    await rig.store.fail("saveNewAsk", .other("quota"))
    rig.clock.advance(30)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.log.lines.filter { $0.hasSuffix(refused) }.count, 2, "\(rig.log.lines)")
  }

  func testNoErrorNoLine() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    rig.clock.advance(30)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.log.lines, [], "a healthy relay logs nothing of its polls")
  }

  func testTheShellsLinesCarryTheTime() {
    XCTAssertEqual(
      HealthLog.stamped("can't write status.json: No space left on device", at: RelayFixture.start),
      "bosun relay: \(at(0)) can't write status.json: No space left on device")
  }
}
