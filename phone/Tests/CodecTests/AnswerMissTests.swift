import XCTest

@testable import BosunCodec

/// A phone answer that didn't reach its window: the Mac record's `missed`, Waiting, the card's line, History's
/// line and the watch after an answer.
final class AnswerMissTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)
  var started: Date { now.addingTimeInterval(-10 * 86_400) }

  func ask(_ id: String, at: Date? = nil, deployment: String = "home") -> Ask {
    Ask(
      askId: id, title: "T \(id)", body: "b", variant: .active, window: "orchestrator",
      category: AskCategory.choice, sentAt: at ?? now.addingTimeInterval(-60), deployment: deployment,
      options: ["Yes", "No"], recommended: 1)
  }

  func entry(_ id: String, _ outcome: Outcome) -> HistoryEntry {
    HistoryEntry(askId: id, deployment: "home", window: "orchestrator", title: "T", at: now, outcome: outcome)
  }

  func records(
    history: [HistoryEntry] = [], answered: Set<String> = [], closed: [String: String] = [:],
    missed: [String: String] = [:]
  ) -> WaitingRecords {
    WaitingRecords(history: history, answered: answered, closed: closed, missed: missed)
  }

  func split(_ asks: [Ask], _ records: WaitingRecords) -> (waiting: [Ask], add: [HistoryEntry]) {
    WaitingRule.split(asks: asks, records: records, historyStartedAt: started, now: now)
  }

  func isGone(_ ask: Ask, _ records: WaitingRecords) -> Bool {
    WaitingRule.isGone(
      askId: ask.askId, deployment: ask.deployment, sentAt: ask.sentAt, records: records, now: now)
  }

  let answered = Outcome.answered(text: "Yes", via: "in-app-option-1")

  // MARK: The Mac record

  func testStatusReadsMissed() {
    let status = MacStatus.decode(#"{"missed": {"a": "gone", "b": "refused"}, "windows": ["api"]}"#)
    XCTAssertEqual(status.missed, ["a": "gone", "b": "refused"])
    XCTAssertEqual(MacStatus.decode(#"{"windows": ["api"]}"#).missed, [:], "an older relay writes none")
    let wrong = MacStatus.decode(#"{"missed": ["a"], "windows": ["api"]}"#)
    XCTAssertEqual(wrong.missed, [:], "the wrong shape reads as none")
    XCTAssertEqual(wrong.windows, ["api"], "and the rest is kept")
    XCTAssertEqual(MacStatus.decode(status.json).missed, ["a": "gone", "b": "refused"], "it round-trips")
  }

  func testMissedMapKeysEachEntryByItsMac() {
    var first = MacStatus()
    first.missed = ["x": "gone"]
    var second = MacStatus()
    second.missed = ["x": "refused", "y": "unknown"]
    let macs = [
      MacRecord(deployment: "Home", reportedAt: now, status: first),
      MacRecord(deployment: "Work", reportedAt: now, status: second),
    ]
    XCTAssertEqual(
      MacRows.missedMap(macs), ["Home|x": "gone", "Work|x": "refused", "Work|y": "unknown"])
  }

  // MARK: Waiting

  func testAMissedAnswerComesBackAsARequestAtTheMac() {
    let request = ask("a")
    let records = records(
      history: [entry("a", answered)], answered: ["a"], missed: ["home|a": "gone"])
    let result = split([request], records)
    XCTAssertEqual(result.waiting.map(\.askId), ["a"])
    XCTAssertEqual(result.waiting.first?.missed, "gone")
    XCTAssertEqual(result.waiting.first?.needsMac, true, "no reader offers an answer to it again")
    XCTAssertEqual(result.waiting.first?.category, AskCategory.choice, "its own category is kept")
    XCTAssertTrue(result.add.isEmpty)
    XCTAssertFalse(isGone(request, records))
  }

  func testAMissComesBackWithoutHistoryOrAnAnswerHere() {
    // Answered from another device, or before History: the relay types no other answer to it either way.
    let request = ask("a")
    let records = records(missed: ["home|a": "nothingTyped"])
    XCTAssertEqual(split([request], records).waiting.first?.missed, "nothingTyped")
    XCTAssertFalse(isGone(request, records))
  }

  func testAMissClosedOnItsMacLeavesWaiting() {
    let request = ask("a")
    let records = records(
      history: [entry("a", answered)], answered: ["a"], closed: ["home|a": "home"],
      missed: ["home|a": "gone"])
    let result = split([request], records)
    XCTAssertTrue(result.waiting.isEmpty)
    XCTAssertTrue(result.add.isEmpty, "History already has the answer: the first outcome wins")
    XCTAssertTrue(isGone(request, records))
  }

  func testADismissedRequestStaysGoneDespiteAMiss() {
    let request = ask("a")
    let records = records(history: [entry("a", .dismissed)], missed: ["home|a": "gone"])
    XCTAssertTrue(split([request], records).waiting.isEmpty)
    XCTAssertTrue(isGone(request, records))
  }

  func testAMissOlderThanADayLeavesWaiting() {
    let request = ask("a", at: now.addingTimeInterval(-WaitingRule.maxAge - 60))
    let records = records(history: [entry("a", answered)], answered: ["a"], missed: ["home|a": "gone"])
    XCTAssertTrue(split([request], records).waiting.isEmpty)
    XCTAssertTrue(isGone(request, records))
  }

  func testAMissOnAnotherMacDoesNotApply() {
    let request = ask("a")
    let records = records(answered: ["a"], missed: ["work|a": "gone"])
    XCTAssertTrue(split([request], records).waiting.isEmpty)
    XCTAssertTrue(isGone(request, records))
    let fresh = split([ask("b")], self.records(missed: ["work|b": "gone"]))
    XCTAssertNil(fresh.waiting.first?.missed, "a request waiting anyway carries no miss of another Mac")
  }

  // MARK: The words

  func testTheCardSaysWhyAndWhereToAnswer() throws {
    let request = try XCTUnwrap(
      split([ask("a")], records(answered: ["a"], missed: ["home|a": "gone"])).waiting.first)
    XCTAssertEqual(
      WhatHappens.of(request),
      WhatHappens(
        text: "Didn't reach the window: bosun couldn't see this request on screen, so it stopped. "
          + "Check it at the Mac.",
        clamped: false))
    XCTAssertEqual(CardActions.of(request).main, .atMac)
  }

  func testEachMissHasItsReasonAndAction() {
    XCTAssertEqual(
      AnswerMiss.line("refused"), "Didn't reach the window: bosun refused the answer. Answer it at the Mac.")
    XCTAssertEqual(
      AnswerMiss.line("nothingTyped"),
      "Didn't reach the window: bosun was busy and typed nothing. Answer it at the Mac.")
    XCTAssertEqual(
      AnswerMiss.line("unknown"),
      "bosun couldn't tell whether the answer reached the window. Check it at the Mac.")
    XCTAssertEqual(
      AnswerMiss.line("partial"), AnswerMiss.line("unknown"), "a later relay's word reads as unknown")
  }

  func testHistorySaysAnAnswerDidNotReachTheWindow() {
    let missed = ["home|a": "refused"]
    XCTAssertEqual(
      AnswerMiss.historyLine(entry("a", answered), missed: missed),
      "Didn't reach the window: bosun refused the answer.")
    XCTAssertNil(AnswerMiss.historyLine(entry("a", .dismissed), missed: missed), "only an answer can miss")
    XCTAssertNil(AnswerMiss.historyLine(entry("b", answered), missed: missed))
  }

  // MARK: The Lock Screen card

  /// This phone's answer stays recorded, but the request is back at the Mac: a new card shows it waiting there, and a
  /// card that said it was answered goes back to waiting there.
  func testTheCardShowsAMissedRequestAtTheMacNotAnswered() throws {
    let request = try XCTUnwrap(
      split([ask("a")], records(answered: ["a"], missed: ["home|a": "gone"])).waiting.first)
    let answered = ["a": "Yes"]
    let started = try XCTUnwrap(CardPlan.next(nil, known: [request], answered: answered, by: "app", at: now))
    XCTAssertEqual(started.state, .waiting)
    XCTAssertTrue(started.atMac)
    let earlier = now.addingTimeInterval(-30)
    let card = CardState.waiting(ask("a"), by: "button", at: earlier).answered(
      "Yes", by: "button", at: earlier)
    let moved = try XCTUnwrap(CardPlan.next(card, known: [request], answered: answered, by: "app", at: now))
    XCTAssertEqual(moved.state, .waiting)
    XCTAssertTrue(moved.atMac)
    XCTAssertNil(
      CardPlan.next(moved, known: [request], answered: answered, by: "app", at: now), "and stays there")
  }

  // MARK: After an answer

  func testTheWatchStopsOnceTheMacClosedTheRequestOrMissedIt() {
    func mac(closed: [String] = [], missed: [String: String] = [:]) -> [MacRecord] {
      var status = MacStatus()
      status.closed = closed
      status.missed = missed
      return [MacRecord(deployment: "Home", reportedAt: now, status: status)]
    }
    XCTAssertFalse(AnswerWatch.settled(askId: "a", deployment: "Home", macs: mac()))
    XCTAssertTrue(AnswerWatch.settled(askId: "a", deployment: "Home", macs: mac(closed: ["a"])))
    XCTAssertTrue(AnswerWatch.settled(askId: "a", deployment: "Home", macs: mac(missed: ["a": "gone"])))
    XCTAssertFalse(
      AnswerWatch.settled(askId: "a", deployment: "Work", macs: mac(closed: ["a"])), "another Mac's list")
    XCTAssertEqual(
      AnswerWatch.delays.reduce(0, +), 90, "about a minute and a half of reads, then the app's own")
    XCTAssertEqual(AnswerWatch.delays, AnswerWatch.delays.sorted(), "each wait at least as long as the last")
  }

  // MARK: Demo

  func testTheDemoCanMissAnAnswer() {
    let asks = DemoData.asks(now: now)
    let macs = DemoData.withMiss(DemoData.macs(now: now), askId: "ask-demo-approve", asks: asks)
    let home = macs.first { $0.deployment == "Home" }
    XCTAssertEqual(home?.status.missed, ["ask-demo-approve": "gone"])
    XCTAssertEqual(macs.filter { !$0.status.missed.isEmpty }.count, 1)
    XCTAssertEqual(
      DemoData.withMiss(DemoData.macs(now: now), askId: "nope", asks: asks), DemoData.macs(now: now))
  }
}
