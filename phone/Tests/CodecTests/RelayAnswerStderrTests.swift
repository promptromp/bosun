import XCTest

@testable import BosunCodec

/// `bosun phone answer` writes a traceback to its standard error when it crashes, and a traceback's last line can
/// hold the screen's text. The relay keeps only the exit code's meaning: that line reaches no record, no event and
/// not `lastError`, whatever the exit.
final class RelayAnswerStderrTests: XCTestCase {
  private let permission = "toolu-0001:4242:session-a"
  private let screen = "SCREEN-TEXT: rm -rf ~/acme-invoices"

  private func seen(_ name: String, ask: String) -> SeenAnswer {
    let answer = Answer(
      id: name, askId: ask, text: "approve", via: "card", at: RelayFixture.start, locked: false,
      source: "phone",
      deployment: "acme-laptop")
    return SeenAnswer(recordName: name, answer: answer, createdAt: RelayFixture.start.addingTimeInterval(10))
  }

  func testAnAnswersStandardErrorNeverLeavesTheMac() async throws {
    let cases: [(exit: Int32?, outcome: AnswerOutcome)] = [
      (0, .typed), (1, .nothingTyped), (3, .gone), (4, .refused), (2, .unknown), (70, .unknown),
      (nil, .unknown),
    ]
    for (exit, outcome) in cases {
      let rig = RelayRig()
      rig.bosun.reply(
        "phone answer", RunResult(exit: exit, stdout: Data(), lastErrorLine: "Traceback: \(screen)"))
      await rig.engine.tick(watchFired: false)
      await rig.store.setAnswers([seen("ans-1", ask: permission)])
      await rig.engine.tick(watchFired: false)

      let label = "exit \(exit.map(String.init) ?? "none")"
      XCTAssertEqual(rig.bosun.calls("phone answer").count, 1, label)
      XCTAssertEqual(rig.states.current.answered[permission], outcome, label)
      let events = await rig.store.events
      XCTAssertEqual(events.map(\.detail), ["\(permission) \(outcome.rawValue)"], label)
      let saved = await rig.store.macSaves.map { String(bytes: $0.status, encoding: .utf8) ?? "" }
      let asks = await rig.store.asks.values.map { "\($0)" }
      let finished = await rig.store.finished.map(\.result)
      for text in saved + asks + finished + events.map(\.detail) {
        XCTAssertFalse(text.contains(screen), "\(label): \(text)")
      }
      let snapshot = await rig.engine.snapshot
      XCTAssertFalse((snapshot.lastError ?? "").contains(screen), label)
    }
  }
}
