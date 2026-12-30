import XCTest

@testable import BosunCodec

/// A notice asks nothing, so as the newest request it hides none the phone can answer: Siri and the Lock Screen card
/// go to the newest of those, and to the notice only when there is none (task:2026-12-30/rnkgy5).
final class NoticeNewestTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)

  func ask(_ id: String, _ offset: TimeInterval, atMac: Bool = false, window: String = "api") -> Ask {
    Ask(
      askId: id, title: "T \(id)", body: "b", variant: .active, window: window,
      category: atMac ? AskCategory.atMac : AskCategory.decide, sentAt: now.addingTimeInterval(offset),
      deployment: "home")
  }

  func notice(_ offset: TimeInterval) -> Ask { ask("notice:api:1", offset, atMac: true) }
  func card(_ ask: Ask) -> CardState { .waiting(ask, by: "nse", at: now) }
  func next(_ card: CardState?, _ known: [Ask], answered: [String: String] = [:]) -> CardState? {
    CardPlan.next(card, known: known, answered: answered, by: "x", at: now)
  }

  // MARK: The rule

  func testANoticeGivesWayToTheNewestRequestThatTakesAnAnswer() {
    let asks = [ask("old", 0), ask("new", 5), ask("unlock", 8, atMac: true), notice(10)]
    XCTAssertEqual(NewestRequest.pick(asks)?.askId, "new", "past the one only the Mac answers too")
    XCTAssertEqual(NewestRequest.pick([ask("unlock", 8, atMac: true), notice(10)])?.askId, "notice:api:1")
    XCTAssertEqual(NewestRequest.pick([notice(10)])?.askId, "notice:api:1")
    XCTAssertNil(NewestRequest.pick([]))
  }

  func testWithoutANoticeAtTheTopTheNewestIsAsBefore() {
    XCTAssertEqual(
      NewestRequest.pick([ask("a", 0), notice(2), ask("unlock", 8, atMac: true)])?.askId, "unlock")
    XCTAssertEqual(NewestRequest.pick([notice(2), ask("a", 5)])?.askId, "a")
  }

  func testOneWhoseAnswerWaitsToBeSentTakesNoOther() {
    var sending = ask("sending", 5)
    sending.unsent = "approve"
    XCTAssertEqual(NewestRequest.pick([ask("a", 0), sending, notice(10)])?.askId, "a")
  }

  // MARK: The card

  func testANoticeThatArrivesDoesNotTakeTheCardFromARequestToAnswer() {
    XCTAssertEqual(card(ask("a", 0)).decide(notice(10)), .notice, "the card's own request")
    let answered = card(ask("b", 5)).answered("approve", by: "button", at: now)
    XCTAssertEqual(answered.decide(notice(10), known: [ask("a", 0)]), .notice, "another that waits")
    XCTAssertEqual(answered.decide(notice(10), known: [notice(10)]), .show, "none waits")
    XCTAssertEqual(CardState.idle(by: "x", at: now).decide(notice(10)), .show)
    XCTAssertEqual(card(notice(10)).decide(notice(10)), .same)
  }

  func testARequestToAnswerTakesTheCardFromANewerNotice() {
    XCTAssertEqual(card(notice(10)).decide(ask("late", 0)), .show, "pushes may come in either order")
    XCTAssertEqual(card(notice(10)).decide(ask("unlock", 0, atMac: true)), .older)
    XCTAssertEqual(
      next(card(notice(10)), [notice(10), ask("a", 0)])?.askId, "a", "a card drawn before the update")
  }

  func testTheCardOfARequestAtTheMacGivesWayOnlyUnderANotice() {
    let unlock = ask("unlock", 5, atMac: true)
    XCTAssertEqual(next(card(unlock), [ask("a", 0), unlock, notice(10)])?.askId, "a")
    XCTAssertNil(next(card(unlock), [ask("a", 0), unlock]), "as before")
  }

  /// The one that mattered most: Approve on the card was refused as overtaken when a notice came after its request.
  func testAButtonOnTheCardIsNotRefusedForANotice() {
    let waiting = ask("a", 0)
    for known in [[waiting, notice(10)], [notice(10)]] {
      XCTAssertEqual(
        CardFreshness.check(card(waiting), known: known, answered: [], sameDeployment: true), .fresh)
    }
    let newer = [waiting, ask("b", 5), notice(10)]
    XCTAssertEqual(
      CardFreshness.check(card(waiting), known: newer, answered: [], sameDeployment: true),
      .newer(ask("b", 5)), "a newer request still overtakes it")
  }

  func testANewCardAndNextComeToTheNoticeLast() {
    let all = [ask("a", 0), ask("b", 5), notice(10)]
    XCTAssertEqual(next(nil, all)?.askId, "b")
    XCTAssertEqual(CardPlan.nextWaiting(card(ask("b", 5)), known: all, by: "next", at: now).askId, "a")
    XCTAssertEqual(
      CardPlan.nextWaiting(card(ask("a", 0)), known: [notice(10)], by: "next", at: now).askId, "notice:api:1")
  }

  /// A swiped card means "not now" for the request it showed: a notice after it starts none while that one waits.
  func testASwipedCardStaysAwayForANoticeWhileItsRequestWaits() {
    func starts(_ known: [Ask], through: TimeInterval) -> String? {
      CardResume.ask(
        on: true, cardLive: false, known: known, shownThrough: now.addingTimeInterval(through))?.askId
    }
    XCTAssertNil(starts([ask("a", 0), notice(10)], through: 0))
    XCTAssertEqual(starts([ask("a", 0), ask("b", 5), notice(10)], through: 0), "b")
    XCTAssertEqual(starts([notice(10)], through: 0), "notice:api:1", "alone, it still tells")
    XCTAssertNil(starts([notice(10)], through: 10), "and only once")
  }

  // MARK: A message Siri sends

  func testAMessageGoesToARequestThatStillWaits() {
    let all = [ask("answered", 5), ask("a", 0, window: "web"), notice(10)]
    let pick = { (names: [String]) in
      RecipientMatch.pick(names: names, asks: all, waits: { $0.askId != "answered" }).ask?.askId
    }
    XCTAssertEqual(pick(["bosun"]), "a", "never one already answered")
    XCTAssertEqual(pick(["api"]), "notice:api:1", "the window named has nothing to answer")
    XCTAssertEqual(
      RecipientMatch.pick(names: ["bosun"], asks: [ask("answered", 5)], waits: { _ in false }).ask?.askId,
      "answered", "without a notice, as before")
  }

  /// A card not yet brought up to date: its request was answered or closed since, so it holds off no notice.
  func testACardWhoseRequestIsGoneHoldsOffNoNotice() {
    let stale = card(ask("a", 0))
    XCTAssertEqual(stale.decide(notice(10), known: [notice(10)]), .notice, "it still waits")
    XCTAssertEqual(stale.decide(notice(10), known: [notice(10)], ownWaits: false), .show)
    XCTAssertEqual(stale.decide(notice(10), known: [ask("b", 5)], ownWaits: false), .notice, "another waits")
  }

  /// bosun sends a notice from the orchestrator's window, as it does every proposal, so a reply to an announced
  /// proposal finds the notice as its conversation's latest.
  func testAReplyInANoticesConversationGoesToTheRequestInIt() {
    let elsewhere = ask("web", 8, window: "web")
    var otherMac = ask("work", 7)
    otherMac.deployment = "work"
    let known = [ask("answered", 5), ask("a", 0), elsewhere, otherMac, notice(10)]
    func reply(to latest: Ask, _ known: [Ask]) -> String {
      RecipientMatch.reply(to: latest, known: known, waits: { $0.askId != "answered" }).askId
    }
    XCTAssertEqual(reply(to: notice(10), known), "a", "never another conversation's, nor an answered one")
    XCTAssertEqual(reply(to: notice(10), [elsewhere]), "notice:api:1", "which refuses it")
    XCTAssertEqual(reply(to: ask("answered", 5), known), "answered", "without a notice, as before")
  }
}

/// How a closed notice reads (task:2026-12-30/09rm3v): bosun closes it once an item it counts was answered, on the
/// phone or at the Mac, so nothing says it was closed on the Mac.
final class NoticeClosedTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)
  let id = "notice:api:1"

  /// The path a closed notice takes: the report no longer lists it, the relay closes it, and Waiting files it.
  func testAClosedNoticeIsFiledAsClosedByItsMac() throws {
    let url = try XCTUnwrap(
      Bundle.module.url(forResource: "Fixtures/phone-report-notice", withExtension: "json"))
    let data = try Data(contentsOf: url)
    let report = try RelayReport.decode(data)
    let sent = try XCTUnwrap(report.asks.first)
    var state = RelayState()
    state.sent[sent.id] = now
    var object = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
    object["asks"] = []
    let without = try RelayReport.decode(JSONSerialization.data(withJSONObject: object))
    RelayAsks.closing(without, &state, now: now)
    XCTAssertNotNil(state.closed[sent.id])
    var ask = sent.record(deployment: "home")
    ask.sentAt = now
    let records = WaitingRecords(
      history: [], answered: [], closed: [ClosedKey.key(deployment: "home", askId: ask.askId): "home"])
    let split = WaitingRule.split(asks: [ask], records: records, historyStartedAt: now, now: now)
    XCTAssertEqual(split.add.map(\.outcome), [.closedOnMac(deployment: "home")])
  }

  func testItReadsAsNoLongerNeededWhereverItWasSettled() {
    XCTAssertEqual(Notice.outcome(id, .closedOnMac(deployment: "home")), "no longer needed")
    XCTAssertEqual(Notice.outcome(id, .ended), "no longer needed", "nothing to have answered here")
  }

  func testEveryOtherOutcomeKeepsItsWords() {
    XCTAssertNil(Notice.outcome(id, .dismissed))
    XCTAssertNil(Notice.outcome(id, .expired))
    XCTAssertNil(Notice.outcome("ask-1", .closedOnMac(deployment: "home")))
    XCTAssertNil(Notice.outcome("ask-1", .ended))
  }
}
