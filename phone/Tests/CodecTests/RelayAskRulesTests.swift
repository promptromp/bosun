import XCTest

@testable import BosunCodec

/// Fail closed: what a report's ask becomes when it carries too few options or no category, and the phone's
/// two rules kept by the relay too: a locked answer and an answer to an at-the-Mac ask never run.
final class RelayAskRulesTests: XCTestCase {
  private func ask(_ fields: [String: Any]) throws -> ReportAsk {
    var object: [String: Any] = [
      "id": "toolu-0009:1:s", "window": "acme-api", "since": "2026-12-04T09:20:30Z",
    ]
    object.merge(fields) { _, new in new }
    return try JSONDecoder().decode(ReportAsk.self, from: JSONSerialization.data(withJSONObject: object))
  }

  func testAQuestionWithFewerThanTwoOptionsIsAtTheMac() throws {
    for options in [[], ["Only one"], ["Only one", "  "]] {
      let question = try ask(["kind": "question", "options": options, "category": "ASK_CHOICE"])
      let record = question.record(deployment: "acme-laptop")
      XCTAssertEqual(record.category, AskCategory.atMac, "\(options)")
      XCTAssertEqual(record.options, [])
      XCTAssertNil(record.recommended)
      XCTAssertTrue(question.atMac)
    }
  }

  func testAMissingCategoryComesFromTheKind() throws {
    XCTAssertEqual(try ask(["kind": "permission"]).record(deployment: "d").category, AskCategory.decideAuth)
    let choice = try ask(["kind": "question", "options": ["CSV", "JSON"], "recommended": 2])
    XCTAssertEqual(choice.record(deployment: "d").category, AskCategory.choice)
    XCTAssertEqual(try ask(["kind": "dialog"]).record(deployment: "d").category, AskCategory.atMac)
  }

  func testAGivenCategoryIsKept() throws {
    let permission = try ask(["kind": "permission", "category": "ASK_DECIDE"])
    XCTAssertEqual(permission.record(deployment: "d").category, AskCategory.decide)
    XCTAssertFalse(permission.atMac)
    XCTAssertTrue(try ask(["kind": "permission", "category": "ASK_AT_MAC"]).atMac)
  }

  // MARK: Refused answers

  private func seen(_ name: String, ask: String, locked: Bool = false, at seconds: Double) -> SeenAnswer {
    let answer = Answer(
      id: name, askId: ask, text: "CSV", via: ChoiceVia.inApp(1), at: Date(timeIntervalSince1970: 0),
      locked: locked, source: "phone")
    return SeenAnswer(recordName: name, answer: answer, createdAt: Date(timeIntervalSince1970: seconds))
  }

  func testALockedAnswerIsRefusedAndALaterOneRuns() throws {
    let ask = try RelayAnswerArgsTests.ask(["CSV", "JSON"], id: "ask-1")
    let result = RelayAnswers.jobs(
      [seen("r1", ask: "ask-1", locked: true, at: 1), seen("r2", ask: "ask-1", at: 2)], open: [ask],
      RelayState())
    XCTAssertEqual(result.refused.map(\.recordName), ["r1"])
    XCTAssertEqual(result.jobs.map(\.recordName), ["r2"], "a refusal uses up only that Answer")
    XCTAssertEqual(result.handled, [])
  }

  func testAnAnswerToAnAtTheMacAskIsRefused() throws {
    let dialog = try RelayAnswerArgsTests.ask([], kind: "dialog", id: "ask-dialog")
    let thin = try RelayAnswerArgsTests.ask(["Only one"], id: "ask-thin")
    let result = RelayAnswers.jobs(
      [seen("r1", ask: "ask-dialog", at: 1), seen("r2", ask: "ask-thin", at: 2)], open: [dialog, thin],
      RelayState())
    XCTAssertEqual(result.refused.map(\.recordName), ["r1", "r2"])
    XCTAssertEqual(result.jobs, [])
  }
}
