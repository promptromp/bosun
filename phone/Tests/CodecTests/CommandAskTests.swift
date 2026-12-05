// A long Bash command on the phone (docs/design/phone-relay.md, "Long commands"): bosun's report sends it as an ask of
// kind `command` with the whole command, at the Mac for every path but the request's own view, where Approve and Reject
// go behind Face ID. The record carries the command; the relay runs only an answer from that view.
import CloudKit
import XCTest

@testable import BosunCodec

final class CommandAskTests: XCTestCase {
  private func sample() throws -> [String: Any] {
    let url = try XCTUnwrap(
      Bundle.module.url(forResource: "Fixtures/phone-report-command", withExtension: "json"))
    return try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
  }

  /// The fixture's command ask, with `fields` changed.
  private func reportAsk(_ fields: [String: Any] = [:]) throws -> ReportAsk {
    var report = try sample()
    var ask = try XCTUnwrap((report["asks"] as? [[String: Any]])?.first)
    ask.merge(fields) { _, new in new }
    report["asks"] = [ask]
    return try XCTUnwrap(RelayReport.decode(JSONSerialization.data(withJSONObject: report)).asks.first)
  }

  private func answer(
    via: String, text: String = "approve", locked: Bool = false, ask: String
  ) -> SeenAnswer {
    SeenAnswer(
      recordName: "a-\(via)",
      answer: Answer(
        id: "a", askId: ask, text: text, via: via, at: Date(timeIntervalSince1970: 0), locked: locked,
        source: "phone"),
      createdAt: Date(timeIntervalSince1970: 1))
  }

  func testTheRelayKnowsTheKindAndKeepsTheWholeCommand() throws {
    let ask = try reportAsk()
    XCTAssertEqual(ask.kind, .command)
    XCTAssertTrue(ask.command.hasSuffix("| sort -n | head -20"))
    XCTAssertGreaterThan(ask.command.count, ask.body.count)
    XCTAssertTrue(ask.atMac, "no notification, card or Siri answers it")
    XCTAssertTrue(ask.answerableCommand)
  }

  func testTheRecordCarriesTheCommandAndStaysAtTheMac() throws {
    let report = try reportAsk()
    let ask = report.record(deployment: "acme-laptop")
    XCTAssertEqual(ask.command, report.command)
    XCTAssertEqual(ask.category, AskCategory.atMac)
    XCTAssertTrue(ask.needsMac)
    XCTAssertTrue(ask.isCommand)
    XCTAssertEqual(ask.options, [])
    let record = RecordCodec.record(ask, zone: AsksZone.id)
    XCTAssertEqual(record["command"] as? String, report.command)
    XCTAssertEqual(RecordCodec.ask(record), ask)
    let decoded = try JSONLines.decoder().decode(Ask.self, from: JSONLines.encoder().encode(ask))
    XCTAssertEqual(decoded.command, report.command, "the phone's caches keep it")
  }

  func testOnlyAnAnswerableCommandUpToTheLimitIsCarried() throws {
    for fields: [String: Any] in [
      ["answerable": false], ["answerable": NSNull()], ["command": ""],
      ["command": String(repeating: "x", count: CommandAsk.limit + 1)], ["kind": "dialog"],
    ] {
      let ask = try reportAsk(fields)
      XCTAssertFalse(ask.answerableCommand, "\(fields)")
      XCTAssertEqual(ask.record(deployment: "m").command, "", "\(fields)")
      XCTAssertFalse(ask.record(deployment: "m").isCommand, "\(fields)")
      XCTAssertTrue(ask.atMac)
    }
    let longest = try reportAsk(["command": String(repeating: "x", count: CommandAsk.limit)])
    XCTAssertTrue(longest.answerableCommand)
  }

  func testAnUnknownCategoryOrAnAnswerableFlagNeverMakesItAnsweredElsewhere() throws {
    let ask = try reportAsk(["category": AskCategory.decideAuth])
    XCTAssertEqual(ask.category, AskCategory.atMac)
  }

  func testTheRelayRunsOnlyAnAnswerFromTheRequestView() throws {
    let ask = try reportAsk()
    let approved = RelayAnswers.jobs([answer(via: CommandAsk.via, ask: ask.id)], open: [ask], RelayState())
    XCTAssertEqual(
      approved.jobs, [AnswerJob(askId: ask.id, recordName: "a-\(CommandAsk.via)", args: .choice("Yes"))])
    let rejected = RelayAnswers.jobs(
      [answer(via: CommandAsk.via, text: "deny", ask: ask.id)], open: [ask], RelayState())
    XCTAssertEqual(rejected.jobs.map(\.args), [.choice("No")])
    for via in ["in-app", "live-approve", "notification-approve", "siri", "in-app-voice"] {
      let plan = RelayAnswers.jobs([answer(via: via, ask: ask.id)], open: [ask], RelayState())
      XCTAssertEqual(plan.jobs, [], via)
      XCTAssertEqual(plan.refused.count, 1, via)
    }
    let locked = RelayAnswers.jobs(
      [answer(via: CommandAsk.via, locked: true, ask: ask.id)], open: [ask], RelayState())
    XCTAssertEqual(locked.jobs, [])
  }

  func testTheRelayNamesTheAnswerRecord() throws {
    let ask = try reportAsk()
    let job = AnswerJob(askId: ask.id, recordName: "answer-7", args: .choice("Yes"))
    XCTAssertEqual(
      RelayEngine.answerCommand(job).args,
      ["phone", "answer", ask.id, "--choice", "Yes", "--answer", "answer-7"])
    let typed = RelayEngine.answerCommand(AnswerJob(askId: ask.id, recordName: "answer-8", args: .text("no")))
    XCTAssertEqual(typed.args, ["phone", "answer", ask.id, "--text", "-", "--answer", "answer-8"])
    XCTAssertEqual(typed.input, "no")
  }

  func testTheViewsAnswerIsRefusedForAnyOtherAskAtTheMac() throws {
    let dialog = try reportAsk(["kind": "dialog"])
    let plan = RelayAnswers.jobs([answer(via: CommandAsk.via, ask: dialog.id)], open: [dialog], RelayState())
    XCTAssertEqual(plan.jobs, [])
    XCTAssertEqual(plan.refused.count, 1)
  }

  func testWaitingOffersReviewNotAnswers() throws {
    let ask = try reportAsk().record(deployment: "acme-laptop")
    XCTAssertEqual(CardActions.of(ask).main, .review)
    XCTAssertNil(CardActions.of(ask).second)
    XCTAssertEqual(
      WhatHappens.of(ask)?.text, "Runs this command in acme-api's folder, once.", "the Mac's effect first")
    let unsaid = try reportAsk(["effect": ""]).record(deployment: "acme-laptop")
    XCTAssertEqual(WhatHappens.of(unsaid)?.text, WhatHappens.command)
    let card = CardState.waiting(ask, by: "app", at: Date(timeIntervalSince1970: 0))
    XCTAssertTrue(card.atMac, "the card offers no answer")
    XCTAssertTrue(card.review)
    XCTAssertEqual(CardLink.parse(try XCTUnwrap(CardLink.review(askId: ask.askId)))?.target, .review)
  }
}
