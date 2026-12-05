// Other… on a proposal (docs/design/phone-relay.md, "Other…: your own words about a proposal"): the relay runs my
// words as `bosun phone answer <id> --text - --answer <record>`, at the Mac too, never as the proposal's outcome,
// and refuses any other text to a proposal.
import XCTest

@testable import BosunCodec

final class ProposalNoteTests: XCTestCase {
  private func proposals() throws -> [ReportAsk] {
    let url = try XCTUnwrap(
      Bundle.module.url(forResource: "Fixtures/phone-report-proposal", withExtension: "json"))
    return try RelayReport.decode(Data(contentsOf: url)).asks.filter { Proposal.isProposal($0.id) }
  }

  private func answerable() throws -> ReportAsk { try XCTUnwrap(proposals().first { !$0.atMac }) }
  private func atMac() throws -> ReportAsk { try XCTUnwrap(proposals().first { $0.atMac }) }

  private func seen(
    _ name: String, _ text: String, ask: String, via: String = ProposalNote.via, locked: Bool = false,
    at seconds: TimeInterval = 0
  ) -> SeenAnswer {
    let answer = Answer(
      id: name, askId: ask, text: text, via: via, at: Date(timeIntervalSince1970: seconds), locked: locked,
      source: "phone")
    return SeenAnswer(recordName: name, answer: answer, createdAt: Date(timeIntervalSince1970: seconds))
  }

  func testWordsAboutAProposalAreANoteJob() throws {
    let ask = try answerable()
    let result = RelayAnswers.jobs(
      [seen("n1", "  approve, but squash it first \n", ask: ask.id)], open: [ask], RelayState())
    XCTAssertEqual(
      result.jobs,
      [AnswerJob(askId: ask.id, recordName: "n1", args: .text("approve, but squash it first"), note: true)])
    XCTAssertEqual(result.refused, [])
  }

  func testAProposalAtTheMacTakesWordsToo() throws {
    let ask = try atMac()
    let result = RelayAnswers.jobs([seen("n1", "not before Monday", ask: ask.id)], open: [ask], RelayState())
    XCTAssertEqual(result.jobs.map(\.note), [true])
  }

  func testANoteLeavesTheProposalOpenForItsApprove() throws {
    let ask = try answerable()
    let note = seen("n1", "reject because of the date", ask: ask.id, at: 1)
    let approve = seen("a1", "approve", ask: ask.id, via: "in-app", at: 2)
    let both = RelayAnswers.jobs([note, approve], open: [ask], RelayState())
    XCTAssertEqual(both.jobs.map(\.recordName), ["n1", "a1"])
    XCTAssertEqual(both.jobs.map(\.args), [.text("reject because of the date"), .choice("Approve")])
    var state = RelayState()
    state.handledAnswers = ["n1"]
    XCTAssertEqual(RelayAnswers.jobs([note, approve], open: [ask], state).jobs.map(\.recordName), ["a1"])
  }

  func testOtherTextToAProposalIsRefused() throws {
    let ask = try answerable()
    let result = RelayAnswers.jobs(
      [seen("t1", "go ahead with it", ask: ask.id, via: "in-app")], open: [ask], RelayState())
    XCTAssertEqual(result.jobs, [])
    XCTAssertEqual(result.refused.map(\.recordName), ["t1"])
  }

  func testEmptyLongOrLockedWordsAreRefused() throws {
    let ask = try answerable()
    let result = RelayAnswers.jobs(
      [
        seen("e", "   ", ask: ask.id),
        seen("l", String(repeating: "x", count: ProposalNote.limit + 1), ask: ask.id),
        seen("k", "from the Lock Screen", ask: ask.id, locked: true),
      ], open: [ask], RelayState())
    XCTAssertEqual(result.jobs, [])
    XCTAssertEqual(Set(result.refused.map(\.recordName)), ["e", "l", "k"])
  }

  func testTheRowSaysWhatIWroteAndTheNotesFollowWaiting() {
    XCTAssertEqual(ProposalNote.wroteLine("approve,\n  but squash"), "You wrote: approve, but squash")
    let long = ProposalNote.wroteLine(String(repeating: "a", count: 300))
    XCTAssertEqual(long.count, "You wrote: ".count + ProposalNote.shownOnRow)
    XCTAssertTrue(long.hasSuffix("…"))
    let kept = ProposalNote.kept(
      ["gone": "x", "p:1": "old"], open: ["p:1", "p:2"], adding: "new", for: "p:1")
    XCTAssertEqual(kept, ["p:1": "new"])
  }

  func testTheViaMakesANoteOnlyOnAProposal() throws {
    let note = seen("n", "words", ask: "toolu-0001:4242:session-a").answer
    XCTAssertFalse(ProposalNote.isNote(note))
  }

  func testANoteRunsWithItsRecord() {
    let job = AnswerJob(askId: "proposal:a:b", recordName: "rec-1", args: .text("words"), note: true)
    let command = RelayEngine.answerCommand(job)
    XCTAssertEqual(command.args, ["phone", "answer", "proposal:a:b", "--text", "-", "--answer", "rec-1"])
    XCTAssertEqual(command.input, "words")
    let plain = AnswerJob(askId: "proposal:a:b", recordName: "rec-2", args: .choice("Approve"))
    XCTAssertEqual(
      RelayEngine.answerCommand(plain).args,
      ["phone", "answer", "proposal:a:b", "--choice", "Approve", "--answer", "rec-2"])
  }
}

final class ProposalNoteEngineTests: XCTestCase {
  /// A note runs with its record, leaves the proposal's outcome unset, and the Approve after it still runs.
  func testANoteNeverSettlesTheProposal() async throws {
    let url = try XCTUnwrap(
      Bundle.module.url(forResource: "Fixtures/phone-report-proposal", withExtension: "json"))
    var root = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
    let asks = try XCTUnwrap(root["asks"] as? [[String: Any]])
    root["asks"] = asks.map { ask in ask.merging(["held": false]) { _, new in new } }  // sent at once
    let report = try JSONSerialization.data(withJSONObject: root)
    let ask = try XCTUnwrap(RelayReport.decode(report).asks.first { Proposal.isProposal($0.id) && !$0.atMac })
    let rig = RelayRig()
    rig.bosun.reply("phone report", RelayFixture.ok(report))
    await rig.engine.tick(watchFired: false)
    let note = Answer(
      id: "n1", askId: ask.id, text: "approve, but squash it", via: ProposalNote.via, at: RelayFixture.start,
      locked: false, source: "phone", deployment: "acme-laptop")
    await rig.store.setAnswers([SeenAnswer(recordName: "n1", answer: note, createdAt: RelayFixture.start)])
    await rig.engine.tick(watchFired: false)

    let call = try XCTUnwrap(rig.bosun.calls("phone answer").first)
    XCTAssertEqual(call.args, ["phone", "answer", ask.id, "--text", "-", "--answer", "n1"])
    XCTAssertNil(rig.states.current.answered[ask.id], "the proposal still waits for Approve or Reject")
    XCTAssertTrue(rig.states.current.handledAnswers.contains("n1"))

    var approve = note
    approve.id = "a1"
    approve.text = "approve"
    approve.via = "in-app"
    await rig.store.setAnswers([
      SeenAnswer(recordName: "n1", answer: note, createdAt: RelayFixture.start),
      SeenAnswer(recordName: "a1", answer: approve, createdAt: RelayFixture.start.addingTimeInterval(1)),
    ])
    rig.clock.advance(6)
    await rig.engine.tick(watchFired: false)
    let calls = rig.bosun.calls("phone answer").map(\.args)
    XCTAssertEqual(calls.map { $0.prefix(5).last }, ["-", "Approve"], "the note, then the Approve")
    XCTAssertEqual(calls.map(\.last), ["n1", "a1"])
  }
}
