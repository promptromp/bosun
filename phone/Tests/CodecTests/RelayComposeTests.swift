import XCTest

@testable import BosunCodec

/// A compose through the relay: the command line, the args on standard input, late after an hour, expired after a day,
/// bosun's answer as the result, and a cancelled record or a lost claim never run.
final class RelayComposeTests: XCTestCase {
  private let args = ["text": "add a total row", "hint": "task"]
  private let filed =
    #"{"exit":0,"item":"task:2026-12-04/kyg4gd","state":"accepted","repeat":false,"error":null}"#

  private func run(age: TimeInterval, reply: String? = nil) async throws -> (RelayRig, BosunCall?) {
    let rig = RelayRig()
    if let reply { rig.bosun.reply("phone compose", RelayFixture.ok(Data(reply.utf8))) }
    await rig.store.setCommands([RelayFixture.command(.compose, args, age: age)])
    await rig.engine.tick(watchFired: false)
    return (rig, rig.bosun.calls("phone compose").first)
  }

  func testAComposeOnTime() async throws {
    let (rig, call) = try await run(age: 60, reply: filed)
    let made = try XCTUnwrap(call)
    XCTAssertEqual(made.args, ["phone", "compose", "--command", "cmd-1796380000-a1b2c3", "--json"])
    XCTAssertEqual(made.input, #"{"hint":"task","text":"add a total row"}"#)
    XCTAssertEqual(made.timeout, 120)
    let finishedList = await rig.store.finished
    let finished = try XCTUnwrap(finishedList.first)
    XCTAssertEqual(finished.state, .done)
    XCTAssertEqual(finished.result, "filed task:2026-12-04/kyg4gd accepted")
    let events = await rig.store.events
    XCTAssertEqual(events.first?.detail, "1796380000-a1b2c3 filed task:2026-12-04/kyg4gd accepted")
  }

  func testAComposeAfterAnHourRunsLate() async throws {
    let (_, exactly) = try await run(age: 3600)
    XCTAssertEqual(exactly?.args.last, "--json", "exactly an hour is on time")
    let (_, call) = try await run(age: 3601)
    XCTAssertEqual(
      call?.args, ["phone", "compose", "--command", "cmd-1796380000-a1b2c3", "--json", "--late"])
    let (_, day) = try await run(age: 86_400)
    XCTAssertEqual(day?.args.last, "--late")
  }

  func testAComposeAfterADayExpires() async throws {
    let (rig, call) = try await run(age: 86_401)
    XCTAssertNil(call)
    let finishedList = await rig.store.finished
    let finished = try XCTUnwrap(finishedList.first)
    XCTAssertEqual(finished.state, .expired)
    XCTAssertEqual(finished.result, "older than a day")
    let claimed = await rig.store.claimed
    XCTAssertEqual(claimed, [], "finished without a claim")
  }

  func testAFailedComposeSaysTheExitsMeaning() async throws {
    let rig = RelayRig()
    let out = #"{"exit":4,"item":null,"state":null,"repeat":false,"error":"the acme draft words"}"#
    rig.bosun.reply("phone compose", RunResult(exit: 4, stdout: Data(out.utf8), lastErrorLine: "acme draft"))
    await rig.store.setCommands([RelayFixture.command(.compose, args)])
    await rig.engine.tick(watchFired: false)
    let finishedList = await rig.store.finished
    let finished = try XCTUnwrap(finishedList.first)
    XCTAssertEqual(finished.state, .failed)
    XCTAssertEqual(finished.result, "bosun refused the text (exit 4)")
  }

  func testARefusedComposeNeverRuns() async throws {
    let rig = RelayRig()
    await rig.store.setCommands([RelayFixture.command(.compose, ["text": "/clear"])])
    await rig.engine.tick(watchFired: false)
    XCTAssertTrue(rig.bosun.calls("phone compose").isEmpty)
    let finishedList = await rig.store.finished
    let finished = try XCTUnwrap(finishedList.first)
    XCTAssertEqual(finished.state, .failed)
    XCTAssertEqual(finished.result, "it can't start with /")
  }

  func testACancelledComposeIsPassedOver() async throws {
    let rig = RelayRig()
    var cancelled = RelayFixture.command(.compose, args)
    cancelled.0.state = .cancelled
    await rig.store.setCommands([cancelled])
    await rig.engine.tick(watchFired: false)
    XCTAssertTrue(rig.bosun.calls("phone compose").isEmpty)
    let finished = await rig.store.finished
    XCTAssertEqual(finished, [], "nothing to finish: the phone took it back")
  }

  func testAClaimThePhonesCancelWonRunsNothing() async throws {
    let rig = RelayRig()
    await rig.store.setClaimWins(false)
    await rig.store.setCommands([RelayFixture.command(.compose, args)])
    await rig.engine.tick(watchFired: false)
    XCTAssertTrue(rig.bosun.calls("phone compose").isEmpty)
    let finished = await rig.store.finished
    XCTAssertEqual(finished, [])
  }
}
