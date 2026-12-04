import XCTest

@testable import BosunCodec

/// The card's state, its links, and which state it shows.
final class CardStateTests: XCTestCase {
  let when = Date(timeIntervalSince1970: 1_790_000_000.25)

  func testCardStateFromAnAskAndAnswered() {
    let ask = Ask(
      askId: "a1", title: String(repeating: "t", count: 100), body: String(repeating: "b", count: 300),
      variant: .active, window: "ci", category: AskCategory.decide, sentAt: when, deployment: "work")
    let cardState = CardState.waiting(ask, by: "nse", at: when)
    XCTAssertEqual(cardState.state, .waiting)
    XCTAssertEqual(cardState.title.count, CardState.titleLimit)
    XCTAssertEqual(cardState.body.count, CardState.bodyLimit)
    XCTAssertTrue(cardState.body.hasSuffix("…"))
    XCTAssertEqual(cardState.deployment, "work")
    XCTAssertEqual(cardState.updatedBy, "nse")

    let later = when.addingTimeInterval(5)
    let done = cardState.answered("approve", by: "button", at: later)
    XCTAssertEqual(done.state, .answered)
    XCTAssertEqual(done.answer, "approve")
    XCTAssertEqual(done.askId, "a1")
    XCTAssertEqual(done.updatedAt, later)
    XCTAssertEqual(done.ask?.askId, "a1")
    XCTAssertEqual(done.ask?.deployment, "work")
    XCTAssertNil(CardState.idle(by: "app", at: when).ask)

    let data = try? JSONEncoder().encode(done)
    XCTAssertEqual(data.flatMap { try? JSONDecoder().decode(CardState.self, from: $0) }, done)
  }

  func testAnAtMacRequestKeepsItsKindOnTheCard() throws {
    let ask = Ask(
      askId: "a2", title: "Trust this folder?", body: "", variant: .active, window: "docs",
      category: AskCategory.atMac, sentAt: when, deployment: "work")
    let card = CardState.waiting(ask, by: "nse", at: when)
    XCTAssertTrue(card.atMac)
    XCTAssertEqual(card.ask?.category, AskCategory.atMac)
    XCTAssertEqual(card.answered("approve", by: "x", at: when).ask?.category, AskCategory.atMac)
    let plain = CardState.waiting(
      Ask(
        askId: "a3", title: "t", body: "", variant: .active, window: "w", category: AskCategory.decide,
        sentAt: when), by: "nse", at: when)
    XCTAssertFalse(plain.atMac)
    // A card stored before the field existed decodes as an ordinary one.
    var object = try XCTUnwrap(
      JSONSerialization.jsonObject(with: JSONEncoder().encode(card)) as? [String: Any])
    object.removeValue(forKey: "atMac")
    let old = try JSONDecoder().decode(CardState.self, from: JSONSerialization.data(withJSONObject: object))
    XCTAssertFalse(old.atMac)
    XCTAssertEqual(try JSONDecoder().decode(CardState.self, from: JSONEncoder().encode(card)), card)
  }

  func testCardShowsOnlyANewerDifferentAsk() {
    func ask(_ id: String, _ offset: TimeInterval) -> Ask {
      Ask(
        askId: id, title: "t", body: "b", variant: .active, window: "w", category: AskCategory.decide,
        sentAt: when.addingTimeInterval(offset))
    }
    let cardState = CardState.waiting(ask("a", 0), by: "nse", at: when)
    XCTAssertEqual(cardState.decide(ask("a", 0)), .same, "the same push through the other path")
    XCTAssertEqual(cardState.decide(ask("old", -10)), .older)
    XCTAssertEqual(cardState.decide(ask("b", 1)), .show)
    XCTAssertEqual(CardState.idle(by: "app", at: when).decide(ask("old", -10)), .show)
  }

  func testCardVoiceLinkRoundTrips() throws {
    let url = try XCTUnwrap(CardLink.voice(askId: "ask-1 x"))
    XCTAssertEqual(url.scheme, "bosunpoc")
    XCTAssertEqual(CardLink.voiceAskId(url), "ask-1 x")
    XCTAssertNil(CardLink.voiceAskId(try XCTUnwrap(URL(string: "https://example.com/voice?askId=1"))))
    XCTAssertEqual(CardSwitches(), CardSwitches(nse: true, bg: true))
  }

  func testCardFreshnessCatchesAStaleAsk() {
    func ask(_ id: String, _ offset: TimeInterval, _ deployment: String = "home") -> Ask {
      Ask(
        askId: id, title: "t", body: "b", variant: .active, window: "w", category: AskCategory.decide,
        sentAt: when.addingTimeInterval(offset), deployment: deployment)
    }
    let card = CardState.waiting(ask("old", 0), by: "app", at: when)
    XCTAssertEqual(
      CardFreshness.check(card, known: [ask("old", 0)], answered: [], sameDeployment: true), .fresh)
    XCTAssertEqual(
      CardFreshness.check(card, known: [ask("new", 5)], answered: [], sameDeployment: true),
      .newer(ask("new", 5)))
    XCTAssertEqual(
      CardFreshness.check(card, known: [ask("work", 5, "work")], answered: [], sameDeployment: true),
      .fresh, "a button press: only the card's deployment counts")
    XCTAssertEqual(
      CardFreshness.check(card, known: [ask("work", 5, "work")], answered: [], sameDeployment: false),
      .newer(ask("work", 5, "work")), "a refresh: any deployment's")
    XCTAssertEqual(
      CardFreshness.check(card, known: [ask("older", -5)], answered: ["old"], sameDeployment: true),
      .answered)
    XCTAssertEqual(
      CardFreshness.check(
        card, known: [ask("a", 3), ask("b", 9), ask("c", 6)], answered: ["old"],
        sameDeployment: true), .newer(ask("b", 9)), "newer wins over answered")
    let idle = CardState.idle(by: "app", at: when)
    XCTAssertEqual(
      CardFreshness.check(idle, known: [ask("x", -100)], answered: [], sameDeployment: false),
      .newer(ask("x", -100)))
    XCTAssertEqual(CardFreshness.check(idle, known: [], answered: [], sameDeployment: false), .fresh)
  }

  func testAnAnsweredAskNeverShowsAsWaiting() {
    func ask(_ id: String, _ offset: TimeInterval) -> Ask {
      Ask(
        askId: id, title: "Merge PR #15?", body: "b", variant: .active, window: "orchestrator",
        category: AskCategory.decide, sentAt: when.addingTimeInterval(offset), deployment: "home")
    }
    let later = when.addingTimeInterval(30)
    // Build 14's sequence: the launch refresh shows the new ask, the answer is recorded,
    // then the response refresh runs.
    let old = CardState.waiting(ask("local-old", -60), by: "app", at: when)
    let launch = CardPlan.next(old, known: [ask("c5537d", 0)], answered: [:], by: "launch", at: when)
    XCTAssertEqual(launch?.askId, "c5537d")
    XCTAssertEqual(launch?.state, .waiting)
    let answered = ["c5537d": "approve"]
    let response = CardPlan.next(
      launch, known: [ask("c5537d", 0)], answered: answered, by: "response", at: later)
    XCTAssertEqual(response?.state, .answered)
    XCTAssertEqual(response?.answer, "approve")
    XCTAssertNil(
      CardPlan.next(response, known: [ask("c5537d", 0)], answered: answered, by: "x", at: later),
      "already answered: left alone")
    // The answer recorded before the launch refresh: shown answered at once.
    XCTAssertEqual(
      CardPlan.next(old, known: [ask("c5537d", 0)], answered: answered, by: "launch", at: when)?.state,
      .answered)
    // Start (a new card) and a reported state that lags behind what this process set.
    let started = CardPlan.next(
      nil, known: [ask("a", -5), ask("c5537d", 0)], answered: answered, by: "app", at: later)
    XCTAssertEqual(started?.askId, "c5537d")
    XCTAssertEqual(started?.state, .answered)
    XCTAssertEqual(CardPlan.next(nil, known: [], answered: [:], by: "app", at: when)?.state, .idle)
    let stale = old
    XCTAssertEqual(CardPlan.current(reported: stale, remembered: launch), launch, "the later one wins")
    XCTAssertEqual(CardPlan.current(reported: response!, remembered: launch), response)
    XCTAssertEqual(CardPlan.current(reported: stale, remembered: nil), stale)
  }
}
