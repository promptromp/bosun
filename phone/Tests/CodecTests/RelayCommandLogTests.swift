import XCTest

@testable import BosunCodec

/// The relay's log of its commands: requested, claimed and finished, one line each, never a message's text.
final class RelayCommandLogTests: XCTestCase {
  func testAMessageLogsWhenItWasRequestedClaimedAndFinished() async throws {
    let rig = RelayRig()
    let text = "rerun the invoice export"
    let message = RelayFixture.command(.message, ["window": "acme-api", "text": text], age: 95)
    await rig.store.setCommands([message])
    await rig.engine.tick(watchFired: false)

    let id = message.0.commandId
    let at = ISO.format(RelayFixture.start)
    XCTAssertEqual(
      rig.log.lines,
      [
        "\(at) command \(id) message: requested \(ISO.format(message.createdAt)), claimed 95 s later",
        "\(at) command \(id) message: done (ok), 0 s after the claim",
      ])
    XCTAssertFalse(rig.log.lines.joined().contains(text), "never the message's text")
  }

  func testAnExpiredCommandLogsThatItNeverRan() async throws {
    let rig = RelayRig()
    let old = RelayFixture.command(.refresh, age: 3_700)
    await rig.store.setCommands([old])
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(
      rig.log.lines,
      [
        "\(ISO.format(RelayFixture.start)) command \(old.0.commandId) refresh: requested "
          + "\(ISO.format(old.createdAt)), expired without running (older than an hour)"
      ])
  }

  func testAClaimAnotherPollerWonLogsNothing() async throws {
    let rig = RelayRig()
    await rig.store.setClaimWins(false)
    await rig.store.setCommands([RelayFixture.command(.refresh)])
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.log.lines, [])
  }

  func testAFinishThatReachesICloudLateSaysWhen() async throws {
    let rig = RelayRig()
    let message = RelayFixture.command(.refresh)
    await rig.store.setCommands([message])
    await rig.store.fail("finish", .other("zone busy"))
    await rig.engine.tick(watchFired: false)
    var commands: [String] { rig.log.lines.filter { $0.contains(" command ") } }
    XCTAssertEqual(commands.count, 2, "claimed and finished; a failed finish adds no command line")

    await rig.store.fail("finish", nil)
    rig.clock.advance(30)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(
      commands.last,
      "\(ISO.format(RelayFixture.start.addingTimeInterval(30))) command \(message.0.commandId) refresh: "
        + "its outcome reached iCloud 30 s after bosun ended")
    XCTAssertEqual(commands.count, 3)
  }

  func testTheTimeBosunTookIsCountedFromTheClaim() {
    let command = RelayFixture.command(.refresh).0
    let claimed = RelayFixture.start
    XCTAssertEqual(
      CommandLog.finished(
        command, (.failed, "exit 3"), claimed: claimed, at: claimed.addingTimeInterval(41.6)),
      "\(ISO.format(claimed.addingTimeInterval(41.6))) command \(command.commandId) refresh: failed (exit 3), "
        + "42 s after the claim")
  }
}
