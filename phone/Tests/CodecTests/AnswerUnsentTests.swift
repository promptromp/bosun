import XCTest

@testable import BosunCodec

/// An answer given on this phone and still in its outbox (task:2026-12-12/mnqp5c): the request stays in Waiting,
/// "Not sent yet", takes no second answer, and the card says so until the answer is sent.
final class AnswerUnsentTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)
  var started: Date { now.addingTimeInterval(-10 * 86_400) }

  func ask(_ id: String, at: Date? = nil, unsent: String? = nil) -> Ask {
    var ask = Ask(
      askId: id, title: "T \(id)", body: "b", variant: .active, window: "orchestrator",
      category: AskCategory.decide, sentAt: at ?? now.addingTimeInterval(-60), deployment: "home")
    ask.unsent = unsent
    return ask
  }

  func entry(_ id: String, _ outcome: Outcome) -> HistoryEntry {
    HistoryEntry(askId: id, deployment: "home", window: "orchestrator", title: "T", at: now, outcome: outcome)
  }

  let approved = Outcome.answered(text: "approve", via: "in-app-approve")

  func records(
    history: [HistoryEntry] = [], closed: [String: String] = [:], unsent: [String: String] = [:]
  ) -> WaitingRecords {
    WaitingRecords(history: history, answered: ["a"], closed: closed, unsent: unsent)
  }

  func split(_ asks: [Ask], _ records: WaitingRecords) -> (waiting: [Ask], add: [HistoryEntry]) {
    WaitingRule.split(asks: asks, records: records, historyStartedAt: started, now: now)
  }

  func isGone(_ ask: Ask, _ records: WaitingRecords) -> Bool {
    WaitingRule.isGone(
      askId: ask.askId, deployment: ask.deployment, sentAt: ask.sentAt, records: records, now: now)
  }

  // MARK: Waiting

  func testAnUnsentAnswerKeepsItsRequestWaiting() {
    let unsent = records(history: [entry("a", approved)], unsent: ["a": "approve"])
    let result = split([ask("a")], unsent)
    XCTAssertEqual(result.waiting.map(\.askId), ["a"])
    XCTAssertEqual(result.waiting.first?.unsent, "approve")
    XCTAssertFalse(isGone(ask("a"), unsent))
    XCTAssertEqual(split([ask("a")], records(history: [entry("a", approved)])).waiting, [], "sent, it leaves")
    XCTAssertTrue(isGone(ask("a"), records(history: [entry("a", approved)])))
  }

  func testAnUnsentAnswerWithNoHistoryYetStillWaits() {
    XCTAssertEqual(split([ask("a")], records(unsent: ["a": "deny"])).waiting.first?.unsent, "deny")
  }

  func testClosedByItsMacExpiredOrDismissedBeatsUnsent() {
    let closed = records(closed: ["home|a": "home"], unsent: ["a": "approve"])
    XCTAssertEqual(split([ask("a")], closed).waiting, [], "the Mac closed it: nothing left to send it to")
    XCTAssertTrue(isGone(ask("a"), closed))
    let old = ask("a", at: now.addingTimeInterval(-WaitingRule.maxAge - 60))
    XCTAssertEqual(split([old], records(unsent: ["a": "approve"])).waiting, [], "expired")
    let dismissed = records(history: [entry("a", .dismissed)], unsent: ["a": "approve"])
    XCTAssertEqual(split([ask("a")], dismissed).waiting, [], "dismissed on this phone")
  }

  func testAnUnsentRequestTakesNoOtherAnswer() {
    let waiting = ask("a", unsent: "approve")
    XCTAssertFalse(waiting.takesAnswer)
    XCTAssertTrue(ask("a").takesAnswer)
    XCTAssertEqual(CardActions.of(waiting).main, .unsent)
    XCTAssertNil(CardActions.of(waiting).second)
    XCTAssertFalse(CardActions.offersOther(waiting))
    XCTAssertNil(Recommendation.of(waiting))
    XCTAssertEqual(WhatHappens.of(waiting)?.text, AnswerUnsent.line("approve"))
  }

  func testUnsentIsNeverStoredOrSent() throws {
    let encoded = try JSONEncoder().encode(ask("a", unsent: "approve"))
    XCTAssertFalse(try XCTUnwrap(String(bytes: encoded, encoding: .utf8)).contains("unsent"))
    XCTAssertNil(try JSONDecoder().decode(Ask.self, from: encoded).unsent)
  }

  // MARK: The outbox

  func answer(_ id: String, _ askId: String, _ text: String, at: TimeInterval) -> Outgoing {
    answer(id, askId, text, at: at, via: "in-app-approve")
  }

  func answer(_ id: String, _ askId: String, _ text: String, at: TimeInterval, via: String) -> Outgoing {
    .answer(
      Answer(
        id: id, askId: askId, text: text, via: via, at: now.addingTimeInterval(at), locked: false,
        source: "app"))
  }

  func event(_ id: String, at: TimeInterval) -> Outgoing {
    .event(Event(id: id, name: "e", detail: "", at: now.addingTimeInterval(at), source: "app", locked: false))
  }

  func testUnsentReadsTheOutboxsAnswers() {
    let pending = [
      answer("r2", "a", "deny", at: 2), answer("r1", "a", "approve", at: 1), event("e1", at: 0),
      answer("r3", "b", "a note", at: 3, via: ProposalNote.via), answer("r4", "none", "hi", at: 4),
      answer("r5", "unknown", "hi", at: 5), answer("r6", "", "hi", at: 6),
    ]
    XCTAssertEqual(
      OutboxRule.unsent(pending), ["a": "deny"], "the last queued wins; notes and no-request ids skip")
    XCTAssertEqual(OutboxRule.unsent([]), [:])
  }

  func testARetrySendsAnswersFirstEachOldestFirst() {
    let pending = [
      event("e2", at: 2), answer("r2", "b", "x", at: 3), event("e1", at: 0), answer("r1", "a", "y", at: 1),
    ]
    XCTAssertEqual(OutboxRule.order(pending).map(\.recordName), ["r1", "r2", "e1", "e2"])
    XCTAssertEqual(OutboxRule.order(pending, excluding: ["r1", "e1"]).map(\.recordName), ["r2", "e2"])
  }

  // MARK: The card

  func testTheCardSaysNotSentYetThenAnswered() {
    let card = CardState.waiting(ask("a"), by: "app", at: now)
    let unsentKnown = [ask("a", unsent: "approve"), ask("b")]
    let marked = CardPlan.next(card, known: unsentKnown, answered: ["a": "approve"], by: "app", at: now)
    XCTAssertEqual(marked?.state, .answered)
    XCTAssertEqual(marked?.unsent, true)
    XCTAssertEqual(marked?.more, 1, "the unsent request itself is not counted")
    guard let marked else { return XCTFail("no card") }
    let later = now.addingTimeInterval(5)
    let sent = CardPlan.next(marked, known: [ask("b")], answered: ["a": "approve"], by: "app", at: later)
    XCTAssertEqual(sent?.unsent, false, "sent: Answered")
    XCTAssertEqual(sent?.state, .answered)
    XCTAssertNil(
      CardPlan.next(marked, known: unsentKnown, answered: ["a": "approve"], by: "app", at: later),
      "nothing changed: no update")
  }

  func testTheCardNeverShowsAnUnsentRequestAsWaiting() {
    let unsentKnown = [
      ask("a", at: now.addingTimeInterval(-10), unsent: "approve"), ask("b", at: now.addingTimeInterval(-90)),
    ]
    let start = CardPlan.next(nil, known: unsentKnown, answered: ["a": "approve"], by: "app", at: now)
    XCTAssertEqual(start?.askId, "b", "the newest is unsent: the card starts with the one waiting on you")
    let onlyUnsent = CardPlan.next(
      nil, known: [ask("a", unsent: "approve")], answered: ["a": "approve"], by: "app", at: now)
    XCTAssertEqual(onlyUnsent?.state, .idle)
    let card = CardState.waiting(ask("c"), by: "app", at: now)
    XCTAssertEqual(CardPlan.nextWaiting(card, known: unsentKnown, by: "app", at: now).askId, "b")
    XCTAssertEqual(CardPlan.more(for: card, known: unsentKnown), 1)
  }

  func testACardFromBeforeReadsAsSent() throws {
    var card = CardState.waiting(ask("a"), by: "app", at: now).answered("approve", by: "app", at: now)
    XCTAssertFalse(card.unsent)
    card.unsent = true
    let data = try JSONEncoder().encode(card)
    XCTAssertEqual(try JSONDecoder().decode(CardState.self, from: data).unsent, true, "it round-trips")
    var object = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
    object.removeValue(forKey: "unsent")
    let older = try JSONSerialization.data(withJSONObject: object)
    XCTAssertEqual(try JSONDecoder().decode(CardState.self, from: older).unsent, false)
  }

  // MARK: Words

  func testWords() {
    XCTAssertEqual(AnswerUnsent.cardLine("approve", unsent: true), "Not sent yet: approve")
    XCTAssertEqual(AnswerUnsent.cardLine("approve", unsent: false), "Answered: approve")
    XCTAssertTrue(AnswerUnsent.line(String(repeating: "x", count: 200)).contains("…"))
    XCTAssertNotNil(AnswerUnsent.historyLine(entry("a", approved), unsent: ["a": "approve"]))
    XCTAssertNil(AnswerUnsent.historyLine(entry("a", approved), unsent: [:]))
    XCTAssertNil(AnswerUnsent.historyLine(entry("a", .dismissed), unsent: ["a": "approve"]))
  }
}
