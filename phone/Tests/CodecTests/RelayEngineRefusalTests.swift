import XCTest

@testable import BosunCodec

/// The relay keeps the phone's rules itself: a locked answer, or one to an ask only the Mac can answer, is handled
/// and refused, and bosun never runs for it.
final class RelayEngineRefusalTests: XCTestCase {
  private let permission = "toolu-0001:4242:session-a"
  private let dialog = "wait-1796376300000:4244:session-c"

  private func seen(_ name: String, ask: String, locked: Bool = false, at seconds: Double) -> SeenAnswer {
    let answer = Answer(
      id: name, askId: ask, text: "approve", via: "action-approve", at: RelayFixture.start, locked: locked,
      source: "phone", deployment: "acme-laptop")
    return SeenAnswer(
      recordName: name, answer: answer, createdAt: RelayFixture.start.addingTimeInterval(seconds))
  }

  /// The sample report with its dialog no longer held, so it is sent and open.
  private func reportWithOpenDialog() throws -> Data {
    var root = try XCTUnwrap(
      try JSONSerialization.jsonObject(with: RelayFixture.reportData()) as? [String: Any])
    var asks = try XCTUnwrap(root["asks"] as? [[String: Any]])
    for index in asks.indices { asks[index]["held"] = false }
    root["asks"] = asks
    return try JSONSerialization.data(withJSONObject: root)
  }

  func testALockedAnswerIsRefusedNeverRun() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    await rig.store.setAnswers([seen("ans-1", ask: permission, locked: true, at: 10)])
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.bosun.calls("phone answer").count, 0)
    XCTAssertTrue(rig.states.current.handledAnswers.contains("ans-1"))
    XCTAssertNil(rig.states.current.answered[permission], "only that Answer is used up")
    let events = await rig.store.events
    XCTAssertEqual(events.map(\.name), ["relay-answer"])
    XCTAssertEqual(events.map(\.detail), ["\(permission) refused"])

    await rig.store.setAnswers([
      seen("ans-1", ask: permission, locked: true, at: 10), seen("ans-2", ask: permission, at: 20),
    ])
    rig.clock.advance(6)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(
      rig.bosun.calls("phone answer").map(\.args),
      [["phone", "answer", permission, "--choice", "Yes", "--answer", "ans-2"]])
  }

  func testAnAnswerToADialogIsRefusedNeverRun() async throws {
    let rig = RelayRig()
    rig.bosun.reply("phone report", RelayFixture.ok(try reportWithOpenDialog()))
    await rig.engine.tick(watchFired: false)
    let sent = await rig.store.asks
    XCTAssertEqual(sent[dialog]?.category, AskCategory.atMac)
    await rig.store.setAnswers([seen("ans-1", ask: dialog, at: 10)])
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.bosun.calls("phone answer").count, 0)
    XCTAssertTrue(rig.states.current.handledAnswers.contains("ans-1"))
    let events = await rig.store.events
    XCTAssertEqual(events.map(\.detail), ["\(dialog) refused"])
  }
}
