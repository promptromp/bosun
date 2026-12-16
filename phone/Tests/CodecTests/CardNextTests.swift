import XCTest

@testable import BosunCodec

/// Build 48: after an answer the card keeps "Answered", says how many others wait, and offers Next.
final class CardNextTests: XCTestCase {
  let when = Date(timeIntervalSince1970: 1_790_000_000)

  func ask(_ id: String, _ offset: TimeInterval, _ deployment: String = "home") -> Ask {
    Ask(
      askId: id, title: "t \(id)", body: "b", variant: .active, window: "w", category: AskCategory.decide,
      sentAt: when.addingTimeInterval(offset), deployment: deployment)
  }

  func answeredCard(_ id: String, _ offset: TimeInterval, more: Int) -> CardState {
    CardState.waiting(ask(id, offset), by: "app", at: when).answered(
      "approve", by: "button", at: when, more: more)
  }

  func testABuild47StateWithoutMoreDecodesAsZero() throws {
    let json = """
      {"askId":"ask-1","window":"w","deployment":"home","title":"Merge?","body":"b","sentAt":0,
       "state":"answered","answer":"approve","updatedBy":"button","updatedAt":0,"options":[]}
      """
    let old = try JSONDecoder().decode(CardState.self, from: Data(json.utf8))
    XCTAssertEqual(old.more, 0)
    XCTAssertEqual(old.state, .answered)
    // And a new state keeps its count through the coding.
    let card = answeredCard("a", 0, more: 3)
    XCTAssertEqual(try JSONDecoder().decode(CardState.self, from: JSONEncoder().encode(card)).more, 3)
  }

  func testMoreCountsTheOtherWaitingRequests() {
    let card = answeredCard("a", 0, more: 0)
    XCTAssertEqual(CardPlan.more(for: card, known: [ask("b", -10), ask("c", -20)]), 2)
    XCTAssertEqual(CardPlan.more(for: card, known: [ask("a", 0), ask("b", -10)]), 1, "never the card's own")
    XCTAssertEqual(CardPlan.more(for: card, known: [ask("b", -10), ask("b", -10)]), 1, "each request once")
    XCTAssertEqual(CardPlan.more(for: card, known: []), 0)
  }

  func testNextWaitingIsTheNewestOtherRequestQuietlyAsWaiting() {
    let card = answeredCard("a", 0, more: 3)
    let next = CardPlan.nextWaiting(
      card, known: [ask("c", -30), ask("a", 0), ask("b", -10), ask("d", -40, "work")],
      by: "button-next", at: when.addingTimeInterval(5))
    XCTAssertEqual(next, CardState.waiting(ask("b", -10), by: "button-next", at: when.addingTimeInterval(5)))
    XCTAssertEqual(next.state, .waiting)
    XCTAssertEqual(next.more, 0, "more is for the answered phase only")
  }

  func testAWaitingCardWhoseRequestLeftWaitingMovesToTheNewestOlderOne() {
    // The card shows "a" waiting; its Mac closed it, so the waiting set has only older requests. The plan leaves
    // the card (nothing newer, nothing answered), and the refresh moves it on with nextWaiting rather than idle,
    // which a later refresh would replace with the newest known request anyway.
    let card = CardState.waiting(ask("a", 0), by: "app", at: when)
    let known = [ask("c", -20), ask("b", -10)]
    XCTAssertNil(CardPlan.next(card, known: known, answered: [:], by: "closes", at: when))
    let next = CardPlan.nextWaiting(card, known: known, by: "closes", at: when)
    XCTAssertEqual(next, CardState.waiting(ask("b", -10), by: "closes", at: when))
    let idle = CardState.idle(by: "closes", at: when)
    XCTAssertEqual(CardPlan.next(idle, known: known, answered: [:], by: "closes", at: when)?.askId, "b")
  }

  func testNextWaitingWithNoneLeftIsIdleOnTheCardsDeployment() {
    let card = answeredCard("a", 0, more: 1)
    let next = CardPlan.nextWaiting(card, known: [ask("a", 0)], by: "button-next", at: when)
    XCTAssertEqual(next, CardState.idle(by: "button-next", at: when, deployment: "home"))
  }

  func testMovingToAnsweredSetsMoreFromKnown() {
    // The card shows "a" waiting; "a" is answered, two others wait (known is the waiting set).
    let card = CardState.waiting(ask("a", 0), by: "app", at: when)
    let next = CardPlan.next(
      card, known: [ask("b", -10), ask("c", -20)], answered: ["a": "approve"], by: "app",
      at: when)
    XCTAssertEqual(next?.state, .answered)
    XCTAssertEqual(next?.more, 2)
    // A new card on an answered request counts too.
    let started = CardPlan.next(nil, known: [ask("b", -10)], answered: ["b": "deny"], by: "app", at: when)
    XCTAssertEqual(started?.state, .answered)
    XCTAssertEqual(started?.more, 0)
  }

  func testAnAnsweredCardsCountIsCorrectedWhenTheWaitingSetChanges() {
    let card = answeredCard("a", 0, more: 3)
    // Within `answeredKept`: the card still says it was answered (after it, it follows Waiting: the tests below).
    let later = when.addingTimeInterval(CardPlan.answeredKept - 1)
    // One request was dismissed in the app (or closed by its Mac, or expired): two are left.
    let fixed = CardPlan.next(
      card, known: [ask("b", -10), ask("c", -20)], answered: ["a": "approve"], by: "foreground",
      at: later)
    XCTAssertEqual(fixed?.more, 2)
    XCTAssertEqual(fixed?.askId, "a")
    XCTAssertEqual(fixed?.state, .answered)
    XCTAssertEqual(fixed?.answer, "approve")
    XCTAssertEqual(fixed?.updatedBy, "foreground", "a change is stamped")
    XCTAssertEqual(fixed?.updatedAt, later)
    // An older request fetched: the count grows.
    let grown = CardPlan.next(
      card, known: [ask("b", -10), ask("c", -20), ask("d", -30), ask("e", -40)],
      answered: ["a": "approve"], by: "bg", at: later)
    XCTAssertEqual(grown?.more, 4)
    // An answered card this phone has no answer for any more (`.fresh`) is counted the same way.
    XCTAssertEqual(CardPlan.next(card, known: [ask("b", -10)], answered: [:], by: "bg", at: later)?.more, 1)
  }

  func testAnAnsweredCardWhoseCountMatchesIsLeftAlone() {
    let card = answeredCard("a", 0, more: 2)
    XCTAssertNil(
      CardPlan.next(
        card, known: [ask("b", -10), ask("c", -20)], answered: ["a": "approve"], by: "x",
        at: when))
    XCTAssertNil(
      CardPlan.next(card, known: [ask("b", -10), ask("c", -20)], answered: [:], by: "x", at: when))
    // A waiting card is never recounted.
    let waiting = CardState.waiting(ask("a", 0), by: "app", at: when)
    XCTAssertNil(
      CardPlan.next(waiting, known: [ask("a", 0), ask("b", -10)], answered: [:], by: "x", at: when))
  }

  func testANewerRequestStillReplacesAnAnsweredCard() {
    let card = answeredCard("a", 0, more: 1)
    let next = CardPlan.next(
      card, known: [ask("b", -10), ask("new", 30)], answered: ["a": "approve"], by: "bg",
      at: when)
    XCTAssertEqual(next?.askId, "new")
    XCTAssertEqual(next?.state, .waiting)
    XCTAssertEqual(next?.more, 0)
  }

  // task:2026-12-16/tk4npc: the card follows Waiting, and drops an answered request the app no longer shows.
  func testAnAnsweredCardFollowsWaitingOnceItsTimeIsUp() {
    let card = answeredCard("a", 0, more: 2)
    let later = when.addingTimeInterval(CardPlan.answeredKept)
    let next = CardPlan.next(
      card, known: [ask("c", -20), ask("b", -10)], answered: ["a": "approve"], by: "list", at: later)
    XCTAssertEqual(next, CardState.waiting(ask("b", -10), by: "list", at: later), "the newest still waiting")
  }

  func testAnAnsweredCardWithNothingLeftGoesIdleAndStaysLive() {
    let card = answeredCard("a", 0, more: 0)
    let later = when.addingTimeInterval(CardPlan.answeredKept + 3600)
    let next = CardPlan.next(card, known: [], answered: ["a": "approve"], by: "foreground", at: later)
    XCTAssertEqual(next, CardState.idle(by: "foreground", at: later, deployment: "home"), "Nothing needs you")
    XCTAssertNil(
      CardPlan.next(card, known: [], answered: ["a": "approve"], by: "x", at: when), "just answered")
  }

  func testAHandledCardFollowsWaitingToo() {
    let card = answeredCard("a", 0, more: 0).handled("Answered at the Mac", by: "closes", at: when, more: 0)
    let later = when.addingTimeInterval(CardPlan.answeredKept)
    XCTAssertEqual(CardPlan.next(card, known: [], answered: [:], by: "list", at: later)?.state, .idle)
  }

  func testAnAnsweredCardWhoseRequestStillWaitsStays() {
    let later = when.addingTimeInterval(CardPlan.answeredKept * 10)
    // Not sent yet: the request is still in Waiting, and the card keeps saying so.
    var unsent = ask("a", 0)
    unsent.unsent = "approve"
    let notSent = CardState.waiting(ask("a", 0), by: "app", at: when).answered(
      "approve", by: "app", at: when, more: 0, unsent: true)
    XCTAssertNil(CardPlan.next(notSent, known: [unsent], answered: ["a": "approve"], by: "list", at: later))
    // Its answer missed: it waits at the Mac again, and the card shows it waiting there.
    var missed = ask("a", 0)
    missed.missed = "late"
    let back = CardPlan.next(
      answeredCard("a", 0, more: 0), known: [missed], answered: ["a": "approve"], by: "x", at: later)
    XCTAssertEqual(back?.askId, "a")
    XCTAssertEqual(back?.state, .waiting)
  }

  func testTheCountsText() {
    XCTAssertNil(CardText.more(0))
    XCTAssertNil(CardText.more(-1))
    XCTAssertEqual(CardText.more(1), "1 more waiting")
    XCTAssertEqual(CardText.more(3), "3 more waiting")
  }
}
