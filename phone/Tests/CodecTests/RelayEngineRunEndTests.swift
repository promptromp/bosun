import XCTest

@testable import BosunCodec

/// A bosun run that ended without an exit status says why (the runner's line), and an answer whose bosun never
/// started typed nothing.
final class RelayEngineRunEndTests: XCTestCase {
  private let permission = "toolu-0001:4242:session-a"

  private func notStarted() -> RunResult {
    RunResult(
      exit: nil, stdout: Data(), lastErrorLine: "couldn't start: No such file or directory", started: false)
  }

  func testAReportThatCouldntStartSaysSo() async throws {
    let rig = RelayRig()
    rig.bosun.reply("phone report", notStarted())
    await rig.engine.tick(watchFired: false)
    let snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.lastError, "bosun phone report: couldn't start: No such file or directory")
  }

  func testACommandKilledBySignalSaysSo() async throws {
    let rig = RelayRig()
    rig.bosun.reply("refresh", RunResult(exit: nil, stdout: Data(), lastErrorLine: "killed by signal 9"))
    await rig.store.setCommands([RelayFixture.command(.refresh)])
    await rig.engine.tick(watchFired: false)
    let finished = await rig.store.finished
    XCTAssertEqual(finished.map(\.result), ["killed by signal 9"])
  }

  func testAnAnswerWhoseBosunNeverStartedTypedNothing() async throws {
    let rig = RelayRig()
    rig.bosun.reply("phone answer", notStarted())
    await rig.engine.tick(watchFired: false)
    let answer = Answer(
      id: "ans-1", askId: permission, text: "approve", via: "action-approve", at: RelayFixture.start,
      locked: false, source: "phone", deployment: "acme-laptop")
    await rig.store.setAnswers([
      SeenAnswer(recordName: "ans-1", answer: answer, createdAt: RelayFixture.start.addingTimeInterval(10))
    ])
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.states.current.answered[permission], .nothingTyped, "so a later Answer may try again")
    let events = await rig.store.events
    XCTAssertEqual(events.map(\.detail), ["\(permission) nothingTyped"])
  }
}
