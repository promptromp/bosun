import XCTest

@testable import BosunCodec

/// The engine's commands, its sweep and how it takes the store's errors.
final class RelayEngineCommandTests: XCTestCase {
  private func command(
    _ action: CommandAction, _ args: [String: String] = [:], age: TimeInterval = 60
  ) -> (Command, createdAt: Date) {
    RelayFixture.command(action, args, age: age)
  }

  func testMessageCommandPassesInput() async throws {
    let rig = RelayRig()
    let message = command(.message, ["window": "acme-api", "text": "rerun the invoice export"])
    await rig.store.setCommands([message])
    await rig.engine.tick(watchFired: false)

    let call = try XCTUnwrap(rig.bosun.calls("send").first)
    XCTAssertEqual(call.args, ["send", "--no-item", "acme-api", "-"])
    XCTAssertEqual(call.input, "rerun the invoice export")
    XCTAssertEqual(call.timeout, 120)
    let claimed = await rig.store.claimed
    XCTAssertEqual(claimed, [message.0.commandId])
    let finishedList = await rig.store.finished
    let finished = try XCTUnwrap(finishedList.first)
    XCTAssertEqual(finished.state, .done)
    XCTAssertEqual(finished.result, "ok")
    XCTAssertEqual(finished.finishedAt, rig.clock.now())
    let events = await rig.store.events
    XCTAssertEqual(events.map(\.name), ["relay-command"])
    XCTAssertEqual(events.first?.detail, "\(message.0.commandId) ok")
  }

  func testAMessageABusyAgentQueuedFinishesAsQueued() async throws {
    let rig = RelayRig()
    let stdout = "2026-12-06 11:11:25 [send] delivered to bosun:orch (queued: ...)\ndelivery: queued\n"
    rig.bosun.reply("send", RunResult(exit: 0, stdout: Data(stdout.utf8), lastErrorLine: ""))
    let message = command(.message, ["window": "orch", "text": "go with option b"])
    await rig.store.setCommands([message])
    await rig.engine.tick(watchFired: false)

    let finishedList = await rig.store.finished
    let finished = try XCTUnwrap(finishedList.first)
    XCTAssertEqual(
      finished.state, .done, "final as soon as bosun send returns, not when the agent's turn ends")
    XCTAssertEqual(finished.result, "queued")
    let events = await rig.store.events
    XCTAssertEqual(events.first?.detail, "\(message.0.commandId) queued")
  }

  func testOnlyAMessagesOwnLastLineSaysQueued() {
    func result(_ text: String) -> RunResult {
      RunResult(exit: 0, stdout: Data(text.utf8), lastErrorLine: "")
    }
    XCTAssertEqual(CommandResult.success(.message, result("delivery: taken\n")), "ok")
    XCTAssertEqual(CommandResult.success(.message, result("")), "ok", "an older bosun says nothing: ok")
    XCTAssertEqual(
      CommandResult.success(.message, result("delivery: queued\nsomething after\n")), "ok",
      "only the last line")
    XCTAssertEqual(CommandResult.success(.refresh, result("delivery: queued\n")), "ok", "only for a message")
  }

  func testAFailedCommandSendsTheExitsMeaningNeverStandardError() async throws {
    let rig = RelayRig()
    let screen = "SCREEN-TEXT: the acme invoices draft"
    rig.bosun.reply("refresh", RunResult(exit: 3, stdout: Data(), lastErrorLine: "Traceback: \(screen)"))
    await rig.store.setCommands([command(.refresh)])
    await rig.engine.tick(watchFired: false)

    let finishedList = await rig.store.finished
    let finished = try XCTUnwrap(finishedList.first)
    XCTAssertEqual(finished.state, .failed)
    XCTAssertEqual(finished.result, "a window is waiting for you or being typed in; try again later (exit 3)")
    let events = await rig.store.events
    XCTAssertFalse(events.contains { $0.detail.contains(screen) })
  }

  func testUpdateStartsDetached() async throws {
    let rig = RelayRig()
    await rig.store.setCommands([command(.update)])
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.bosun.detached, [["update", "--yes"]])
    XCTAssertEqual(rig.bosun.calls("update").count, 0)
    let finishedList = await rig.store.finished
    let finished = try XCTUnwrap(finishedList.first)
    XCTAssertEqual(finished.state, .done)
    XCTAssertEqual(finished.result, "update started")

    let stuck = RelayRig()
    stuck.bosun.detachedStarts(false)
    await stuck.store.setCommands([command(.update)])
    await stuck.engine.tick(watchFired: false)
    let notStarted = await stuck.store.finished
    XCTAssertEqual(notStarted.map(\.state), [.failed])
    XCTAssertEqual(notStarted.map(\.result), ["update didn't start"])
  }

  func testExpiredCommandNeverRuns() async throws {
    let rig = RelayRig()
    // The phone's clock says it is fresh; iCloud's creation date says two hours old, and that decides.
    var expired = command(.refresh, age: 0)
    expired.createdAt = RelayFixture.start.addingTimeInterval(-7200)
    await rig.store.setCommands([expired])
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.bosun.calls("refresh").count, 0)
    let claims = await rig.store.calls.filter { $0 == "claim" }
    XCTAssertEqual(claims, [])
    let finishedList = await rig.store.finished
    let finished = try XCTUnwrap(finishedList.first)
    XCTAssertEqual(finished.state, .expired)
  }

  func testClaimLostSkips() async throws {
    let rig = RelayRig()
    await rig.store.setCommands([command(.refresh)])
    await rig.store.setClaimWins(false)
    await rig.engine.tick(watchFired: false)

    let claims = await rig.store.calls.filter { $0 == "claim" }
    XCTAssertEqual(claims.count, 1)
    XCTAssertEqual(rig.bosun.calls("refresh").count, 0)
    let finished = await rig.store.finished
    XCTAssertEqual(finished, [])
  }

  // MARK: The sweep and store errors

  func testSweepCutoffAndLimit() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    let sweeps = await rig.store.sweeps
    XCTAssertEqual(sweeps, [Sweep(olderThan: RelayFixture.start.addingTimeInterval(-7 * 86_400), limit: 200)])
    XCTAssertEqual(rig.states.current.sweptAt, RelayFixture.start)

    let again = rig.restarted()
    await again.engine.tick(watchFired: false)
    let after = await again.store.sweeps
    XCTAssertEqual(after.count, 1, "a restart doesn't sweep again the same day")
  }

  func testThrottlePausesEverything() async throws {
    let rig = RelayRig()
    await rig.store.fail("saveNewAsk", .throttled(retryAfter: 60))
    await rig.engine.tick(watchFired: false)
    let snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.health, .throttled)
    XCTAssertEqual(snapshot.pausedUntil, RelayFixture.start.addingTimeInterval(60))
    let storeCalls = await rig.store.calls
    XCTAssertEqual(storeCalls, ["saveNewAsk"], "a throttle ends the pass")

    // Ticks 9 s apart, under the 10 s gap that would make everything due anyway.
    await rig.store.fail("saveNewAsk", nil)
    for _ in 1...6 {
      rig.clock.advance(9)
      await rig.engine.tick(watchFired: true)
      let lastTick = await rig.engine.schedule.lastTick
      XCTAssertEqual(lastTick, rig.clock.now(), "a paused tick still counts as a tick")
    }
    let pausedCalls = await rig.store.calls
    XCTAssertEqual(pausedCalls, storeCalls, "nothing until +60 s")
    XCTAssertEqual(rig.bosun.calls.count, 1)

    rig.clock.advance(9)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.bosun.calls.count, 2)
    let resumed = await rig.store.calls
    XCTAssertTrue(resumed.contains("requestedCommands"), "work the throttle skipped runs as soon as it ends")
    XCTAssertTrue(resumed.contains("sweep"))
    let health = await rig.engine.health
    XCTAssertEqual(health, .ok)
  }

  func testNetworkErrorBacksOff() async throws {
    let rig = RelayRig()
    await rig.store.fail("saveNewAsk", .network)
    await rig.engine.tick(watchFired: false)
    let health = await rig.engine.health
    XCTAssertEqual(health, .offline)
    await rig.store.fail("saveNewAsk", nil)
    let failedCalls = await rig.store.calls

    rig.clock.advance(4)
    await rig.engine.tick(watchFired: true)
    let waiting = await rig.store.calls
    XCTAssertEqual(waiting, failedCalls, "nothing before the 5 s backoff, a watch event included")

    rig.clock.advance(1)
    await rig.engine.tick(watchFired: true)
    XCTAssertEqual(rig.bosun.calls("phone report").count, 2)
    let recovered = await rig.engine.health
    XCTAssertEqual(recovered, .ok)
  }

  func testNoAccountIsAStateNotAnExit() async throws {
    let rig = RelayRig()
    await rig.store.fail("saveNewAsk", .noAccount)
    await rig.engine.tick(watchFired: false)
    let snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.health, .noAccount)
    XCTAssertNotNil(snapshot.lastError)
    XCTAssertNil(snapshot.lastGoodPoll)

    await rig.store.fail("saveNewAsk", nil)
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)
    let after = await rig.engine.snapshot
    XCTAssertEqual(after.health, .ok)
    XCTAssertEqual(after.lastGoodPoll, rig.clock.now())
    XCTAssertEqual(after.build, "20261204.1200")
  }
}
