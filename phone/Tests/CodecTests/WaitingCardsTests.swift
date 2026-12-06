import XCTest

@testable import BosunCodec

/// What a Waiting card shows: its "what happens" line, its buttons, its fold and its short age.
final class WaitingCardsTests: XCTestCase {
  let when = Date(timeIntervalSince1970: 1_790_000_000)

  func ask(
    body: String = "b", options: [String] = [], recommended: Int? = nil, effect: String = "",
    category: String = AskCategory.decide
  ) -> Ask {
    Ask(
      askId: "ask-1", title: "Merge?", body: body, variant: .active, window: "w",
      category: category, sentAt: when, options: options, recommended: recommended,
      effect: effect)
  }

  func testWhatHappensOrder() {
    XCTAssertEqual(
      WhatHappens.of(ask(effect: "Merges the invoice-exporter PR.")),
      WhatHappens(text: "Merges the invoice-exporter PR.", clamped: false))
    // A recommendation is named on the row itself (Recommendation), so it adds no line here.
    XCTAssertNil(WhatHappens.of(ask(options: ["Squash", "Rebase"], recommended: 2)))
    XCTAssertEqual(
      WhatHappens.of(ask(body: "  Line one\nLine two\nLine three \n")),
      WhatHappens(text: "Line one\nLine two\nLine three", clamped: true))
    XCTAssertNil(WhatHappens.of(ask(body: "")))
    XCTAssertNil(WhatHappens.of(ask(body: "  ")))
  }

  func testCardRecapIsTheFirstLineOfAProposalOrDecision() {
    func request(_ askId: String, _ body: String) -> Ask {
      Ask(
        askId: askId, title: "Merge?", body: body, variant: .active, window: "w",
        category: AskCategory.decide, sentAt: when, effect: "Approve lets bosun make it.")
    }
    let recap = "What: merge PR 7, green.\nIf no answer: it waits.\n\nOn mypr:acme/web#7. Approve runs this"
    XCTAssertEqual(CardRecap.line(request("proposal:mypr:acme/web#7:1", recap)), "What: merge PR 7, green.")
    XCTAssertEqual(
      CardRecap.line(request("decision:task:x/1:1", "\n  Two ways; 6b is one file.\n")),
      "Two ways; 6b is one file.")
    XCTAssertNil(CardRecap.line(request("ask-1", recap)), "an agent's own request")
    XCTAssertNil(CardRecap.line(request("proposal:x:1", "  \n ")))
  }

  func testAtMacWhatHappens() {
    let line = "Answer it at the Mac. bosun never answers this one for you."
    XCTAssertEqual(
      WhatHappens.of(ask(category: AskCategory.atMac)), WhatHappens(text: line, clamped: false))
    // The line replaces the body, whatever the request wrote.
    XCTAssertEqual(WhatHappens.of(ask(body: "", category: AskCategory.atMac))?.text, line)
    // The Mac's own effect still wins.
    XCTAssertEqual(
      WhatHappens.of(ask(effect: "Trusts this folder.", category: AskCategory.atMac))?.text,
      "Trusts this folder.")
  }

  func testAtMacHasNoAnswerButtons() {
    let atMac = CardActions.of(ask(category: AskCategory.atMac))
    XCTAssertEqual(atMac.main, .atMac)
    XCTAssertNil(atMac.second)
    // Whatever options an at-the-Mac request carries, none is offered.
    let withOptions = CardActions.of(
      ask(options: ["Squash", "Rebase"], recommended: 2, category: AskCategory.atMac))
    XCTAssertEqual(withOptions.main, .atMac)
    XCTAssertNil(withOptions.second)
    XCTAssertTrue(ask(category: AskCategory.atMac).needsMac)
    XCTAssertFalse(ask().needsMac)
  }

  func testBlankEffectFallsBack() {
    XCTAssertNil(WhatHappens.of(ask(options: ["Squash", "Rebase"], recommended: 2, effect: "  ")))
    XCTAssertEqual(WhatHappens.of(ask(body: "b", effect: "  "))?.text, "b")
  }

  func testAChoiceWithNothingElseShowsItsBody() {
    XCTAssertEqual(
      WhatHappens.of(ask(body: "Pick one\nmore", options: ["Squash", "Rebase"])),
      WhatHappens(text: "Pick one\nmore", clamped: true))
    XCTAssertNil(WhatHappens.of(ask(body: " ", options: ["Squash", "Rebase"])))
  }

  func testLongEffectIsCutLikeTheRecord() {
    let long = String(repeating: "x", count: 400)
    XCTAssertEqual(WhatHappens.of(ask(effect: long))?.text, Effect.clean(long))
  }

  func testActions() {
    let approval = CardActions.of(ask())
    XCTAssertEqual(approval.main, .approve)
    XCTAssertEqual(approval.second, .deny)
    let picked = CardActions.of(ask(options: ["Squash", "Rebase"], recommended: 2))
    XCTAssertEqual(picked.main, .recommended(label: "Rebase", option: 2))
    XCTAssertEqual(picked.second, .choose)
    let open = CardActions.of(ask(options: ["Squash", "Rebase"]))
    XCTAssertEqual(open.main, .choose)
    XCTAssertNil(open.second)
  }

  func testOtherIsOfferedOnAProposalOnly() throws {
    XCTAssertFalse(CardActions.offersOther(ask()), "an ordinary approval takes no note")
    let proposal = DemoData.proposal(now: when)
    XCTAssertTrue(CardActions.offersOther(proposal))
    XCTAssertTrue(CardActions.offersOther(askId: proposal.askId))
    XCTAssertFalse(CardActions.offersOther(askId: "ask-1"))
    XCTAssertEqual(CardActions.otherLabel, "Other…")
    // The Lock Screen card's link opens the proposal's page with the box open.
    let link = try XCTUnwrap(CardLink.other(askId: proposal.askId))
    XCTAssertEqual(CardLink.parse(link)?.target, .other)
    XCTAssertEqual(CardLink.parse(link)?.askId, proposal.askId)
    XCTAssertNil(CardLink.voiceAskId(link))
  }

  func testFold() {
    XCTAssertEqual(WaitingFold.visible(2, unfolded: false), 2)
    XCTAssertEqual(WaitingFold.visible(3, unfolded: false), 3)
    XCTAssertEqual(WaitingFold.visible(4, unfolded: false), 2)
    XCTAssertEqual(WaitingFold.hidden(4, unfolded: false), 2)
    XCTAssertEqual(WaitingFold.visible(4, unfolded: true), 4)
    XCTAssertEqual(WaitingFold.hidden(4, unfolded: true), 0)
    XCTAssertEqual(WaitingFold.hidden(3, unfolded: false), 0)
  }

  func testShortDuration() {
    func text(_ seconds: TimeInterval) -> String {
      ShortDuration.text(since: when, now: when.addingTimeInterval(seconds))
    }
    XCTAssertEqual(text(30), "now")
    XCTAssertEqual(text(4 * 60), "4 min")
    XCTAssertEqual(text(59 * 60), "59 min")
    XCTAssertEqual(text(2 * 3600 + 5 * 60), "2 h")
    XCTAssertEqual(text(26 * 3600), "1 d")
    XCTAssertEqual(text(-10), "now")
  }
}
