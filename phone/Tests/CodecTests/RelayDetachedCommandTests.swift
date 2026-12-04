import XCTest

@testable import BosunCodec

/// A command whose bosun run can outlast the relay's 120 s budget is started detached, as `update` is: today that
/// is `update` and a stop that lets windows finish (`bosun quit --let-finish` waits up to 10 minutes).
final class RelayDetachedCommandTests: XCTestCase {
  private func command(_ action: CommandAction, _ args: [String: String] = [:]) -> Command {
    Command(
      commandId: "c1", deployment: "acme-laptop", action: action, args: args, requestedAt: RelayFixture.start)
  }

  func testWhichCommandsAreDetached() {
    XCTAssertTrue(CommandTable.detached(command(.update)))
    XCTAssertTrue(CommandTable.detached(command(.stop, ["letFinish": "true"])))
    XCTAssertFalse(CommandTable.detached(command(.stop, ["letFinish": "false"])))
    XCTAssertFalse(CommandTable.detached(command(.refresh)))
    XCTAssertFalse(CommandTable.detached(command(.start)))
    XCTAssertFalse(CommandTable.detached(command(.schedule, ["BOSUN_DAYS": "MTWRF"])))
    XCTAssertFalse(CommandTable.detached(command(.message, ["window": "acme-api", "text": "hi"])))
  }

  func testStopLettingWindowsFinishStartsDetached() async throws {
    let rig = RelayRig()
    await rig.store.setCommands([RelayFixture.command(.stop, ["letFinish": "true"])])
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.bosun.detached, [["quit", "--let-finish"]])
    XCTAssertEqual(rig.bosun.calls("quit").count, 0, "never run under the 120 s budget")
    let finished = await rig.store.finished
    XCTAssertEqual(finished.map(\.state), [.done])
    XCTAssertEqual(finished.map(\.result), ["stop started"])

    let stuck = RelayRig()
    stuck.bosun.detachedStarts(false)
    await stuck.store.setCommands([RelayFixture.command(.stop, ["letFinish": "true"])])
    await stuck.engine.tick(watchFired: false)
    let notStarted = await stuck.store.finished
    XCTAssertEqual(notStarted.map(\.state), [.failed])
    XCTAssertEqual(notStarted.map(\.result), ["stop didn't start"])
  }

  func testStopNowStillRunsAndWaits() async throws {
    let rig = RelayRig()
    await rig.store.setCommands([RelayFixture.command(.stop, ["letFinish": "false"])])
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.bosun.detached, [])
    XCTAssertEqual(rig.bosun.calls("quit").map(\.args), [["quit", "--stop-now"]])
  }
}
