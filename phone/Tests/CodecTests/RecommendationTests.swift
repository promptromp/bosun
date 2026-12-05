// A choice request with a recommendation on Waiting (option A, docs/design/apps-look.md): the button says only
// "Use recommended", and the row carries which option, with More opening the rest.
import XCTest

@testable import BosunCodec

final class RecommendationTests: XCTestCase {
  private let long = "Roll back the invoice-exporter release and reopen its ticket in review"

  private func ask(
    _ options: [String], recommended: Int?, body: String = "Three customers are affected.",
    effect: String = ""
  ) -> Ask {
    Ask(
      askId: "a1", title: "How should I handle the failed export?", body: body, variant: .active,
      window: "orchestrator", category: AskCategory.choice, sentAt: Date(timeIntervalSince1970: 0),
      options: options, recommended: recommended, effect: effect)
  }

  func testTheRowCarriesTheRecommendedOptionInFull() {
    let rec = Recommendation.of(ask(["Retry now", long, "Skip these customers"], recommended: 2))
    XCTAssertEqual(rec?.label, long)
  }

  func testMoreListsTheOtherOptionsInTheirOrder() {
    let rec = Recommendation.of(ask(["Retry now", long, "Skip these customers"], recommended: 2))
    XCTAssertEqual(rec?.others, ["Retry now", "Skip these customers"])
  }

  func testMoreShowsTheRequestsOwnWords() {
    let rec = Recommendation.of(ask(["A", "B"], recommended: 1, body: "  Three customers are affected.\n"))
    XCTAssertEqual(rec?.detail, "Three customers are affected.")
  }

  func testTheDetailLeavesOutTheRecommendedLineBosunAddsToANotification() {
    let body = Choice.body("Three customers are affected.", options: ["A", "B"], recommended: 2)
    let detail = Recommendation.of(ask(["A", "B"], recommended: 2, body: body))?.detail
    XCTAssertEqual(detail, "Three customers are affected.")
    let only = Choice.body("", options: ["A", "B"], recommended: 2)
    XCTAssertEqual(Recommendation.of(ask(["A", "B"], recommended: 2, body: only))?.detail, "")
  }

  func testNoRecommendationWithoutOne() {
    XCTAssertNil(Recommendation.of(ask(["A", "B"], recommended: nil)))
  }

  func testNoRecommendationOnARequestOnlyTheMacCanAnswer() {
    var atMac = ask(["A", "B"], recommended: 1)
    atMac.category = AskCategory.atMac
    XCTAssertTrue(atMac.needsMac)
    XCTAssertNil(Recommendation.of(atMac))
  }

  func testTheButtonSaysOnlyUseRecommended() {
    XCTAssertEqual(CardActions.useRecommended, "Use recommended")
    let actions = CardActions.of(ask(["Retry now", long], recommended: 2))
    XCTAssertEqual(actions.main, .recommended(label: long, option: 2))
    XCTAssertEqual(actions.second, .choose)
  }

  func testTheWhatHappensLineNoLongerRepeatsTheRecommendation() {
    // The row names the option itself, so the line under the title is only the Mac's effect, when it sent one.
    XCTAssertNil(WhatHappens.of(ask(["A", "B"], recommended: 1)))
    let effect = WhatHappens.of(ask(["A", "B"], recommended: 1, effect: "Deploys to staging."))
    XCTAssertEqual(effect?.text, "Deploys to staging.")
  }

  func testAChoiceWithoutARecommendationKeepsItsBody() {
    XCTAssertEqual(WhatHappens.of(ask(["A", "B"], recommended: nil))?.text, "Three customers are affected.")
  }

  func testWhatVoiceOverReadsNamesTheOption() {
    let rec = Recommendation.of(ask(["Retry now", long], recommended: 2))
    XCTAssertEqual(rec?.spoken, "Recommended: \(long)")
  }
}
