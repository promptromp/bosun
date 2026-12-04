import XCTest

@testable import BosunCodec

final class RelayAnswersTests: XCTestCase {
  private func report() throws -> RelayReport {
    let url = try XCTUnwrap(Bundle.module.url(forResource: "Fixtures/phone-report", withExtension: "json"))
    return try RelayReport.decode(Data(contentsOf: url))
  }

  private func permission() throws -> ReportAsk { try report().asks[0] }
  private func question() throws -> ReportAsk { try report().asks[1] }

  private func answer(_ text: String, ask: String) -> Answer {
    Answer(
      id: "a-\(text)", askId: ask, text: text, via: "in-app-voice", at: Date(timeIntervalSince1970: 0),
      locked: false, source: "phone")
  }

  private func seen(_ name: String, _ text: String, ask: String, at seconds: TimeInterval) -> SeenAnswer {
    SeenAnswer(
      recordName: name, answer: answer(text, ask: ask), createdAt: Date(timeIntervalSince1970: seconds))
  }

  func testEarliestByCreationWins() throws {
    let ask = try permission()
    let later = seen("b", "deny", ask: ask.id, at: 20)
    let earlier = seen("a", "approve", ask: ask.id, at: 10)
    let result = RelayAnswers.jobs([later, earlier], open: [ask], RelayState())
    XCTAssertEqual(result.jobs, [AnswerJob(askId: ask.id, recordName: "a", args: .choice("Yes"))])
    XCTAssertEqual(result.handled, [])
  }

  func testTiesBreakByRecordName() throws {
    let ask = try permission()
    let result = RelayAnswers.jobs(
      [seen("y", "deny", ask: ask.id, at: 5), seen("x", "approve", ask: ask.id, at: 5)], open: [ask],
      RelayState())
    XCTAssertEqual(result.jobs.map(\.recordName), ["x"])
  }

  func testApproveMapsToYesLabel() throws {
    let ask = try permission()
    XCTAssertEqual(RelayAnswers.args(answer("  Approve ", ask: ask.id), for: ask), .choice("Yes"))
  }

  func testDenyMapsToNoLabel() throws {
    let ask = try permission()
    XCTAssertEqual(RelayAnswers.args(answer("DENY", ask: ask.id), for: ask), .choice("No"))
  }

  func testApproveWithoutYesIsNotSpecial() throws {
    let ask = try question()
    XCTAssertNil(ask.yes)
    XCTAssertEqual(RelayAnswers.args(answer("approve", ask: ask.id), for: ask), .text("approve"))
  }

  func testSpokenChoiceMatchesOption() throws {
    let ask = try question()
    XCTAssertEqual(
      RelayAnswers.args(answer("the second one", ask: ask.id), for: ask), .choice(ask.options[1]))
    XCTAssertEqual(RelayAnswers.args(answer(ask.options[2], ask: ask.id), for: ask), .choice(ask.options[2]))
  }

  func testFreeTextIsText() throws {
    let ask = try question()
    XCTAssertEqual(
      RelayAnswers.args(answer("hold off until Monday", ask: ask.id), for: ask),
      .text("hold off until Monday"))
  }

  func testEmptyAnswerIsEmptyText() throws {
    let ask = try question()
    XCTAssertEqual(RelayAnswers.args(answer("  \n", ask: ask.id), for: ask), .text(""))
  }

  func testAnswerForClosedAskIsHandledNotRun() throws {
    let ask = try permission()
    let result = RelayAnswers.jobs([seen("a", "approve", ask: "gone-ask", at: 1)], open: [ask], RelayState())
    XCTAssertEqual(result.jobs, [])
    XCTAssertEqual(result.handled, ["a"])
  }

  func testHandledAnswersAreSkipped() throws {
    let ask = try permission()
    var state = RelayState()
    state.handledAnswers = ["a"]
    let result = RelayAnswers.jobs([seen("a", "approve", ask: ask.id, at: 1)], open: [ask], state)
    XCTAssertEqual(result.jobs, [])
    XCTAssertEqual(result.handled, [])
  }

  func testLosersWaitWhileTheAskIsStillWaiting() throws {
    let ask = try permission()
    let result = RelayAnswers.jobs(
      [seen("a", "approve", ask: ask.id, at: 1), seen("b", "deny", ask: ask.id, at: 2)], open: [ask],
      RelayState())
    XCTAssertEqual(result.jobs.map(\.recordName), ["a"])
    XCTAssertEqual(result.handled, [])
  }

  func testExitCodes() {
    XCTAssertEqual(RelayAnswers.outcome(exit: 0), .typed)
    XCTAssertEqual(RelayAnswers.outcome(exit: 1), .nothingTyped)
    XCTAssertEqual(RelayAnswers.outcome(exit: 3), .gone)
    XCTAssertEqual(RelayAnswers.outcome(exit: 4), .refused)
    XCTAssertEqual(RelayAnswers.outcome(exit: 2), .unknown)
    XCTAssertEqual(RelayAnswers.outcome(exit: nil), .unknown)
  }

  func testNothingTypedAllowsALaterAnswer() throws {
    let ask = try permission()
    var state = RelayState()
    state.handledAnswers = ["a"]
    state.answered[ask.id] = .nothingTyped
    let result = RelayAnswers.jobs(
      [seen("a", "approve", ask: ask.id, at: 1), seen("b", "deny", ask: ask.id, at: 2)], open: [ask], state)
    XCTAssertEqual(result.jobs.map(\.recordName), ["b"])
  }

  func testAnsweringIsDone() throws {
    let ask = try permission()
    var state = RelayState()
    state.answered[ask.id] = .answering
    XCTAssertTrue(RelayAnswers.isDone(.answering))
    let result = RelayAnswers.jobs([seen("a", "approve", ask: ask.id, at: 1)], open: [ask], state)
    XCTAssertEqual(result.jobs, [])
    XCTAssertEqual(result.handled, ["a"])
  }

  func testIsDone() {
    for done in [AnswerOutcome.typed, .gone, .refused, .unknown, .answering] {
      XCTAssertTrue(RelayAnswers.isDone(done))
    }
    XCTAssertFalse(RelayAnswers.isDone(.nothingTyped))
  }
}
