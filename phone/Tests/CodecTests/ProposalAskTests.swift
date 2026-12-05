// An orchestrator proposal on the phone (docs/design/phone-relay.md, "Proposals on the phone", step 2): the relay
// knows the kind `proposal`, an answerable one is an approval behind Face ID that says Reject, and its subtitle
// travels in the Ask record.
import XCTest

@testable import BosunCodec

final class ProposalAskTests: XCTestCase {
  private func proposals() throws -> [ReportAsk] {
    let url = try XCTUnwrap(
      Bundle.module.url(forResource: "Fixtures/phone-report-proposal", withExtension: "json"))
    return try RelayReport.decode(Data(contentsOf: url)).asks.filter { $0.id.hasPrefix("proposal:") }
  }

  /// The fixture's answerable proposal with `fields` changed, in the fixture's own report.
  private func reportAsk(_ fields: [String: Any]) throws -> ReportAsk {
    let url = try XCTUnwrap(
      Bundle.module.url(forResource: "Fixtures/phone-report-proposal", withExtension: "json"))
    var report = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
    let asks = try XCTUnwrap(report["asks"] as? [[String: Any]])
    var ask = try XCTUnwrap(asks.last)
    ask.merge(fields) { _, new in new }
    report["asks"] = [ask]
    return try XCTUnwrap(RelayReport.decode(JSONSerialization.data(withJSONObject: report)).asks.first)
  }

  func testTheRelayKnowsTheKind() throws {
    XCTAssertEqual(try proposals().map(\.kind), [.proposal, .proposal, .proposal])
  }

  func testAnAnswerableProposalIsAnApprovalBehindFaceID() throws {
    let answerable = try proposals().filter { !$0.atMac }
    XCTAssertEqual(answerable.count, 2)
    for proposal in answerable {
      XCTAssertEqual(proposal.category, AskCategory.decideAuth)
      XCTAssertEqual([proposal.yes, proposal.no], ["Approve", "Reject"])
      XCTAssertEqual(proposal.record(deployment: "acme-laptop").options, [])
    }
  }

  func testAProposalThePhoneMayNotAnswerStaysAtTheMac() throws {
    let first = try XCTUnwrap(proposals().first)
    XCTAssertTrue(first.atMac)
  }

  func testOnlyAnswerableWithTheFaceIDCategoryIsAnswered() throws {
    let noFaceID = try reportAsk([
      "answerable": true, "category": AskCategory.decide, "yes": "Approve", "no": "Reject",
    ])
    XCTAssertTrue(noFaceID.atMac)
    let notAnswerable = try reportAsk(["answerable": false, "category": AskCategory.decideAuth])
    XCTAssertTrue(notAnswerable.atMac)
    let unsaid = try reportAsk(["answerable": NSNull(), "category": AskCategory.decideAuth])
    XCTAssertTrue(unsaid.atMac, "an answerable bosun did not say reads as false")
  }

  func testTheSubtitleRidesTheRecord() throws {
    let ready = try XCTUnwrap(proposals().first { $0.category == AskCategory.decideAuth })
    let ask = ready.record(deployment: "acme-laptop")
    XCTAssertEqual(ask.subtitle, "GitHub PR \u{00B7} mark ready \u{00B7} acme/exporter#103")
    XCTAssertEqual(RecordCodec.ask(RecordCodec.record(ask))?.subtitle, ask.subtitle)
  }

  func testNoSubtitleWritesNoField() throws {
    let ask = try reportAsk(["subtitle": "  "]).record(deployment: "acme-laptop")
    XCTAssertEqual(ask.subtitle, "")
    XCTAssertNil(RecordCodec.record(ask)["subtitle"])
  }

  func testTheSubtitleIsOneShortLine() {
    XCTAssertEqual(Subtitle.clean(" GitHub PR \u{00B7}\n merge "), "GitHub PR \u{00B7} merge")
    XCTAssertEqual(Subtitle.clean(String(repeating: "a", count: 500)).count, Subtitle.limit)
    XCTAssertEqual(Subtitle.clean(nil), "")
  }

  func testAProposalSaysReject() throws {
    let proposal = try reportAsk(["answerable": true, "category": AskCategory.decideAuth])
      .record(deployment: "acme-laptop")
    XCTAssertTrue(proposal.isProposal)
    XCTAssertEqual(CardActions.denyLabel(proposal), "Reject")
    var window = proposal
    window.askId = "ask-1"
    XCTAssertFalse(window.isProposal)
    XCTAssertEqual(CardActions.denyLabel(window), "Deny")
  }

  func testAProposalsNotificationOffersOnlyApproveAndReject() {
    let id = "proposal:abc:0123456789abcdef"
    XCTAssertEqual(
      NotificationCategory.of(askId: id, category: AskCategory.decideAuth), NotificationCategory.proposal)
    XCTAssertEqual(NotificationCategory.of(askId: id, category: AskCategory.atMac), AskCategory.atMac)
    XCTAssertEqual(
      NotificationCategory.of(askId: "ask-1", category: AskCategory.decideAuth), AskCategory.decideAuth)
  }
}
