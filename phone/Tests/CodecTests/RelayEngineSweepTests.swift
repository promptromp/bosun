import XCTest

@testable import BosunCodec

/// The sweep follows its own day: a network error doesn't stamp it, so it doesn't slip a day, and it waits out the
/// backoff like everything else rather than running every tick while offline.
final class RelayEngineSweepTests: XCTestCase {
  func testANetworkErrorDoesNotStampTheSweep() async throws {
    let rig = RelayRig()
    await rig.store.fail("sweep", .network)
    await rig.engine.tick(watchFired: false)
    var lastSweep = await rig.engine.schedule.last[.sweep]
    XCTAssertNil(lastSweep)
    XCTAssertNil(rig.states.current.sweptAt)

    // Offline ticks a second apart: the sweep isn't tried again before the 5 s backoff.
    for _ in 1...4 {
      rig.clock.advance(1)
      await rig.engine.tick(watchFired: false)
    }
    var sweeps = await rig.store.calls.filter { $0 == "sweep" }
    XCTAssertEqual(sweeps.count, 1)

    await rig.store.fail("sweep", nil)
    rig.clock.advance(1)
    await rig.engine.tick(watchFired: false)
    sweeps = await rig.store.calls.filter { $0 == "sweep" }
    XCTAssertEqual(sweeps.count, 2)
    lastSweep = await rig.engine.schedule.last[.sweep]
    XCTAssertEqual(lastSweep, rig.clock.now())
    XCTAssertEqual(rig.states.current.sweptAt, rig.clock.now())
  }

  func testAWakeDoesNotSweepAgain() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    await rig.engine.woke()
    rig.clock.advance(60)
    await rig.engine.tick(watchFired: false)
    let sweeps = await rig.store.sweeps
    XCTAssertEqual(sweeps.count, 1)
  }
}
