import XCTest

@testable import BosunCodec

/// task:2026-12-14/6km46j: a request handled elsewhere says what settled it (the answer, where, when), as bosun's Mac
/// status lists it (`settled`), on the card and in History.
final class SettledAskTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)  // 2026-09-21 14:13:20 UTC
  var calendar: Calendar {
    var calendar = Calendar(identifier: .gregorian)
    calendar.timeZone = TimeZone(identifier: "UTC") ?? .gmt
    return calendar
  }
  let locale = Locale(identifier: "en_GB")
  var words: TimeWords { TimeWords(calendar: calendar, locale: locale) }

  func settled(
    _ answer: String = "Approved", place: String = "mac", ago: TimeInterval = 600, choice: Bool = false,
    ask: String = "ask-1"
  ) -> SettledAsk {
    SettledAsk(ask: ask, answer: answer, place: place, at: now.addingTimeInterval(-ago), choice: choice)
  }

  func line(_ settled: SettledAsk) -> String {
    SettledText.line(settled, now: now, words: words)
  }

  /// The sample bosun writes (Fixtures/phone-report-decision.json, tools/contract_samples.py).
  func testTheDecisionSampleSaysWhatSettledTheEarlierRequests() throws {
    let url = try XCTUnwrap(
      Bundle.module.url(forResource: "Fixtures/phone-report-decision", withExtension: "json"))
    let report = try RelayReport.decode(Data(contentsOf: url))
    let status = MacStatus.decode(try XCTUnwrap(String(bytes: report.mac.status, encoding: .utf8)))
    XCTAssertEqual(status.settled.count, 2)
    let choice = try XCTUnwrap(status.settled.first { $0.choice })
    XCTAssertEqual(choice.answer, "6b: total first, round once")
    XCTAssertEqual(choice.place, "mac")
    XCTAssertTrue(choice.ask.hasPrefix("decision:"))
    let rejected = try XCTUnwrap(status.settled.first { !$0.choice })
    XCTAssertEqual(rejected.answer, "Rejected")
    XCTAssertEqual(rejected.place, SettledAsk.phone)
    XCTAssertEqual(rejected.at, ISO.parse("2026-12-04T09:24:30Z"))
  }

  /// The relay passes `settled` through with the rest of bosun's status: it patches only its own fields.
  func testTheRelaysPatchKeepsSettled() throws {
    let status = Data(
      #"{"version":1,"settled":[{"ask":"a","answer":"Approved","where":"mac","at":"2026-12-04T09:00:00Z"}]}"#
        .utf8)
    let patched = try MacStatusPatch.patched(status, closed: ["a"], missed: [:])
    let decoded = MacStatus.decode(try XCTUnwrap(String(bytes: patched, encoding: .utf8)))
    XCTAssertEqual(decoded.settled.map(\.ask), ["a"])
    XCTAssertEqual(decoded.closed, ["a"])
  }

  /// An older bosun sends none; a malformed entry is skipped, the others and the rest of the status kept.
  func testMissingOrMalformedEntriesReadAsNone() {
    XCTAssertEqual(MacStatus.decode(#"{"version":1,"running":true}"#).settled, [])
    let json = #"""
      {"version":1,"running":true,"settled":[{"ask":"a"},{"ask":"b","answer":"Done","where":"mac",
      "at":"2026-12-04T09:00:00Z","choice":"yes"},3]}
      """#
    let status = MacStatus.decode(json)
    XCTAssertEqual(status.running, true)
    XCTAssertEqual(status.settled.map(\.ask), ["b"])
    XCTAssertEqual(status.settled.first?.choice, false)
  }

  func testTheSettledMapIsKeyedByMacAndRequest() {
    var home = MacStatus()
    home.settled = [settled(ask: "x")]
    let macs = [MacRecord(deployment: " Home ", reportedAt: now, status: home)]
    XCTAssertEqual(
      MacRows.settledMap(macs)[ClosedKey.key(deployment: "Home", askId: "x")]?.answer, "Approved")
  }

  func testTheLineSaysWhatWhereAndWhen() {
    XCTAssertEqual(line(settled()), "Approved at the Mac, 14:03")
    XCTAssertEqual(line(settled("Rejected", place: "phone")), "Rejected on another device, 14:03")
    XCTAssertEqual(
      line(settled("6b: round once", choice: true)), "Answered at the Mac, 14:03: 6b: round once")
    // A place a later bosun adds reads as the Mac.
    XCTAssertEqual(line(settled(place: "watch")), "Approved at the Mac, 14:03")
  }

  func testAnEarlierDayIsNamed() {
    XCTAssertEqual(line(settled(ago: 20 * 3_600)), "Approved at the Mac, yesterday 18:13")
    // The day as the locale writes it (its month's abbreviation differs between OS versions).
    let older = line(settled(ago: 3 * 86_400))
    XCTAssertTrue(older.hasPrefix("Approved at the Mac, 18 ") && older.contains("2026"), older)
  }

  /// The card cuts the line to its answer limit, the answer last, so where and when always show.
  func testAHandledCardKeepsWhereAndWhenOfALongAnswer() {
    let long = String(repeating: "a long option ", count: 8)
    let text = line(settled(long, choice: true))
    let card = CardState.idle(by: "t", at: now).handled(text, by: "t", at: now, more: 0)
    XCTAssertTrue(card.answer.hasPrefix("Answered at the Mac, 14:03: a long"), card.answer)
    XCTAssertLessThanOrEqual(card.answer.count, CardState.answerLimit)
  }

  func testTheCardsLineUsesItOnlyForTheMac() {
    let found = settled()
    XCTAssertEqual(CardHandled.line(.mac, settled: nil, now: now), CardHandled.line(.mac))
    XCTAssertEqual(CardHandled.line(.expired, settled: found, now: now), CardHandled.line(.expired))
    XCTAssertTrue(CardHandled.line(.mac, settled: found, now: now).hasPrefix("Approved at the Mac, "))
  }

  /// A late answer's card says what settled the request at the Mac.
  func testALateAnswerSaysWhatSettledIt() throws {
    let ask = Ask(
      askId: "ask-1", title: "Merge?", body: "b", variant: .active, window: "w", category: AskCategory.decide,
      sentAt: now, deployment: "home")
    let card = CardState.waiting(ask, by: "t", at: now).answered("approve", by: "t", at: now)
    let key = ClosedKey.key(deployment: "home", askId: "ask-1")
    let handled = try XCTUnwrap(
      CardHandled.late(
        card, missed: [key: CardHandled.lateWord], settled: [key: settled("Rejected")], more: 0, by: "t",
        at: now))
    XCTAssertTrue(handled.elsewhere)
    XCTAssertTrue(handled.answer.hasPrefix("Rejected at the Mac, "), handled.answer)
  }

  func testHistorySaysItOnlyForARequestNotAnsweredHere() {
    let key = ClosedKey.key(deployment: "home", askId: "ask-1")
    let map = [key: settled()]
    func entry(_ outcome: Outcome) -> HistoryEntry {
      HistoryEntry(
        askId: "ask-1", deployment: "home", window: "w", title: "Merge?", at: now, outcome: outcome)
    }
    func history(_ outcome: Outcome) -> String? {
      SettledText.historyLine(
        entry(outcome), settled: map, now: now, words: words)
    }
    XCTAssertEqual(history(.closedOnMac(deployment: "home")), "Approved at the Mac, 14:03")
    XCTAssertEqual(history(.ended), "Approved at the Mac, 14:03")
    XCTAssertNil(history(.answered(text: "approve", via: "action-approve")))
    XCTAssertNil(history(.dismissed))
    XCTAssertNil(history(.expired))
    XCTAssertNil(
      SettledText.historyLine(
        entry(.closedOnMac(deployment: "home")), settled: [:], now: now,
        words: words))
  }
}
