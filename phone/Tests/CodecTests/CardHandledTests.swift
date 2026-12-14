import XCTest

@testable import BosunCodec

/// task:2026-12-14/yfcxr4: a card button on a request handled elsewhere says where it went, never nothing; and a card
/// that says "Answered" for an answer that came after the Mac closed the request says it was handled there.
final class CardHandledTests: XCTestCase {
  let when = Date(timeIntervalSince1970: 1_790_000_000)

  func ask(_ id: String = "ask-1", _ offset: TimeInterval = 0) -> Ask {
    Ask(
      askId: id, title: "Merge?", body: "b", variant: .active, window: "w", category: AskCategory.decide,
      sentAt: when.addingTimeInterval(offset), deployment: "home")
  }

  func records(
    history: [HistoryEntry] = [], answered: Set<String> = [], closed: [String: String] = [:]
  ) -> WaitingRecords {
    WaitingRecords(history: history, answered: answered, closed: closed)
  }

  func entry(_ outcome: Outcome, _ id: String = "ask-1") -> HistoryEntry {
    HistoryEntry(askId: id, deployment: "home", window: "w", title: "Merge?", at: when, outcome: outcome)
  }

  func place(_ records: WaitingRecords, now: TimeInterval = 60) -> CardHandled.Place? {
    CardHandled.place(
      askId: "ask-1", deployment: "home", sentAt: when, records: records, now: when.addingTimeInterval(now))
  }

  // MARK: Where the request went

  func testAStillWaitingRequestHasNoPlace() {
    XCTAssertNil(place(records()))
  }

  func testClosedAtItsMac() {
    let closed = [ClosedKey.key(deployment: "home", askId: "ask-1"): "home"]
    XCTAssertEqual(place(records(closed: closed)), .mac)
    XCTAssertEqual(
      place(records(history: [entry(.closedOnMac(deployment: "home"))])), .mac, "as History files it too")
    XCTAssertEqual(
      place(records(history: [entry(.dismissed)], closed: closed)), .mac, "the Mac's word comes first")
  }

  func testAnsweredOrDismissedOnThisPhone() {
    XCTAssertEqual(place(records(history: [entry(.answered(text: "approve", via: "app"))])), .answered)
    XCTAssertEqual(place(records(answered: ["ask-1"])), .answered)
    XCTAssertEqual(place(records(history: [entry(.dismissed)])), .dismissed)
  }

  func testExpired() {
    XCTAssertEqual(place(records(), now: WaitingRule.maxAge + 1), .expired)
    XCTAssertEqual(place(records(history: [entry(.ended)])), .expired)
  }

  func testAnotherMacsCloseIsNotThisRequests() {
    XCTAssertNil(place(records(closed: [ClosedKey.key(deployment: "work", askId: "ask-1"): "work"])))
  }

  func testEveryLineFitsTheCard() {
    for place in [CardHandled.Place.mac, .answered, .dismissed, .expired] {
      let line = CardHandled.line(place)
      XCTAssertLessThanOrEqual(line.count, 32, line)
      XCTAssertEqual(CardState.truncate(line, CardState.answerLimit), line)
    }
  }

  // MARK: The card

  func testTheHandledCardSaysWhereAndOffersNext() {
    let card = CardState.waiting(ask(), by: "nse", at: when)
    let handled = card.handled(CardHandled.line(.mac), by: "button-stale", at: when, more: 2)
    XCTAssertEqual(handled.state, .answered, "the answered layout: no Approve, Next when others wait")
    XCTAssertTrue(handled.elsewhere)
    XCTAssertFalse(handled.unsent)
    XCTAssertEqual(handled.more, 2)
    XCTAssertEqual(handled.askId, "ask-1")
    XCTAssertEqual(CardHandled.answerLine(handled), "Already handled at the Mac")
  }

  func testAnAnswerAfterwardsIsNoLongerElsewhere() {
    let handled = CardState.waiting(ask(), by: "nse", at: when).handled("x", by: "b", at: when, more: 0)
    let answered = handled.answered("approve", by: "app", at: when)
    XCTAssertFalse(answered.elsewhere)
    XCTAssertEqual(CardHandled.answerLine(answered), "Answered: approve")
  }

  func testTheAnsweredLineIsUnchanged() {
    let card = CardState.waiting(ask(), by: "nse", at: when)
    XCTAssertEqual(CardHandled.answerLine(card.answered("approve", by: "b", at: when)), "Answered: approve")
    XCTAssertEqual(
      CardHandled.answerLine(card.answered("approve", by: "b", at: when, unsent: true)),
      AnswerUnsent.cardLine("approve", unsent: true))
  }

  func testTheFlagCodesAndAnOlderStateDecodesWithout() throws {
    let handled = CardState.waiting(ask(), by: "nse", at: when).handled("x", by: "b", at: when, more: 1)
    XCTAssertTrue(try JSONDecoder().decode(CardState.self, from: JSONEncoder().encode(handled)).elsewhere)
    let json = """
      {"askId":"ask-1","window":"w","deployment":"home","title":"Merge?","body":"b","sentAt":0,
       "state":"answered","answer":"approve","updatedBy":"button","updatedAt":0,"options":[],"more":1}
      """
    XCTAssertFalse(try JSONDecoder().decode(CardState.self, from: Data(json.utf8)).elsewhere)
  }

  func testARefreshKeepsTheHandledCard() {
    // The plan leaves it: no newer request, the more count still right.
    let handled = CardState.waiting(ask(), by: "nse", at: when).handled("x", by: "b", at: when, more: 1)
    XCTAssertNil(CardPlan.next(handled, known: [ask("ask-0", -60)], answered: [:], by: "bg", at: when))
    let recounted = CardPlan.next(handled, known: [], answered: [:], by: "bg", at: when)
    XCTAssertEqual(recounted?.elsewhere, true, "a recount keeps it handled")
    XCTAssertEqual(recounted?.more, 0)
  }

  // MARK: A late answer

  func testALateAnswerTurnsAnsweredIntoHandled() throws {
    let card = CardState.waiting(ask(), by: "nse", at: when).answered("approve", by: "button", at: when)
    let missed = [ClosedKey.key(deployment: "home", askId: "ask-1"): CardHandled.lateWord]
    let handled = try XCTUnwrap(CardHandled.late(card, missed: missed, more: 1, by: "closes", at: when))
    XCTAssertTrue(handled.elsewhere)
    XCTAssertEqual(handled.answer, "Already handled at the Mac")
    XCTAssertEqual(handled.more, 1)
    XCTAssertNil(CardHandled.late(handled, missed: missed, more: 1, by: "closes", at: when), "once")
  }

  func testOtherWordsAndCardsAreLeftAlone() {
    let waiting = CardState.waiting(ask(), by: "nse", at: when)
    let answered = waiting.answered("approve", by: "button", at: when)
    let key = ClosedKey.key(deployment: "home", askId: "ask-1")
    XCTAssertNil(CardHandled.late(answered, missed: [key: "gone"], more: 0, by: "b", at: when))
    XCTAssertNil(CardHandled.late(answered, missed: [:], more: 0, by: "b", at: when))
    XCTAssertNil(CardHandled.late(waiting, missed: [key: CardHandled.lateWord], more: 0, by: "b", at: when))
  }

  func testTheLateWordInHistory() {
    XCTAssertEqual(
      AnswerMiss.reason(CardHandled.lateWord),
      "Not used: it was already handled at the Mac when your answer came.")
    XCTAssertEqual(
      AnswerMiss.line(CardHandled.lateWord), AnswerMiss.reason(CardHandled.lateWord), "nothing to do")
  }

  func testALateAnswerNeverBringsTheRequestBack() {
    // The request is closed at its Mac, so a late word does not put it back in Waiting (`WaitingRule.miss`).
    let key = ClosedKey.key(deployment: "home", askId: "ask-1")
    let records = WaitingRecords(
      history: [entry(.answered(text: "approve", via: "live-approve"))], answered: ["ask-1"],
      closed: [key: "home"],
      missed: [key: CardHandled.lateWord])
    XCTAssertNil(
      WaitingRule.miss(
        askId: "ask-1", deployment: "home", sentAt: when, records: records, now: when.addingTimeInterval(60)))
  }
}
