import XCTest

@testable import BosunCodec

final class SnoozeTests: XCTestCase {
  let cal: Calendar = {
    var calendar = Calendar(identifier: .gregorian)
    calendar.timeZone = TimeZone(identifier: "Europe/Berlin")!
    return calendar
  }()
  let gb = Locale(identifier: "en_GB")

  func at(_ hour: Int, _ minute: Int, second: Int = 0, day: Int = 14) -> Date {
    cal.date(
      from: DateComponents(
        year: 2026, month: 12, day: day, hour: hour, minute: minute, second: second))!
  }

  func ask(_ id: String, sentAt: Date, deployment: String = "home") -> Ask {
    Ask(
      askId: id, title: "T \(id)", body: "b", variant: .active, window: "orchestrator",
      category: AskCategory.decideAuth, sentAt: sentAt, deployment: deployment)
  }

  func entry(_ id: String, sentAt: Date, until: Date) -> SnoozeEntry {
    SnoozeEntry(askId: id, deployment: "home", sentAt: sentAt, until: until)
  }

  func testUntil() {
    let now = at(14, 32)
    XCTAssertEqual(SnoozeRule.until(.hour, now: now, calendar: cal), at(15, 32))
    XCTAssertEqual(SnoozeRule.until(.evening, now: now, calendar: cal), at(18, 0))
    XCTAssertEqual(SnoozeRule.until(.morning, now: now, calendar: cal), at(9, 0, day: 15))
  }

  func testEveningAtTheBoundary() {
    XCTAssertEqual(SnoozeRule.until(.evening, now: at(17, 59), calendar: cal), at(18, 0))
    XCTAssertEqual(SnoozeRule.until(.evening, now: at(18, 0), calendar: cal), at(18, 0, day: 15))
  }

  func testMorningBeforeNine() {
    let now = at(7, 0)
    let until = SnoozeRule.until(.morning, now: now, calendar: cal)
    XCTAssertEqual(until, at(9, 0))
    XCTAssertEqual(
      SnoozeText.label(.morning, until: until, now: now, calendar: cal, locale: gb),
      "This morning (09:00)")
  }

  func testLabels() {
    let now = at(14, 32)
    func label(_ choice: SnoozeChoice, _ now: Date) -> String {
      let until = SnoozeRule.until(choice, now: now, calendar: cal)
      return SnoozeText.label(choice, until: until, now: now, calendar: cal, locale: gb)
    }
    XCTAssertEqual(label(.hour, now), "In an hour (15:32)")
    XCTAssertEqual(label(.evening, now), "This evening (18:00)")
    XCTAssertEqual(label(.evening, at(19, 0)), "Tomorrow evening (18:00)")
    XCTAssertEqual(label(.morning, now), "Tomorrow morning (09:00)")
  }

  func testOfferedLeavesOutChoicesPastTheExpiry() {
    let now = at(14, 32)
    let late = SnoozeRule.offered(
      sentAt: now.addingTimeInterval(-(23 * 3600 + 1800)), now: now, calendar: cal)
    XCTAssertTrue(late.isEmpty)
    XCTAssertEqual(
      SnoozeText.expires(
        sentAt: now.addingTimeInterval(-(23 * 3600 + 1800)), now: now, calendar: cal, locale: gb),
      "Expires at 15:02")
    let some = SnoozeRule.offered(sentAt: now.addingTimeInterval(-22 * 3600), now: now, calendar: cal)
    XCTAssertEqual(some.map(\.choice), [.hour])
    let all = SnoozeRule.offered(sentAt: now, now: now, calendar: cal)
    XCTAssertEqual(all.map(\.choice), [.hour, .evening, .morning])
    XCTAssertEqual(all.map(\.until), [at(15, 32), at(18, 0), at(9, 0, day: 15)])
  }

  func testSplitHidesOnlyRunningSnoozes() {
    let now = at(14, 32)
    let first = ask("a", sentAt: now.addingTimeInterval(-60))
    let second = ask("b", sentAt: now.addingTimeInterval(-120))
    let third = ask("c", sentAt: now.addingTimeInterval(-180))
    let entries = [
      entry("a", sentAt: first.sentAt, until: now.addingTimeInterval(3600)),
      entry("b", sentAt: second.sentAt, until: now.addingTimeInterval(-60)),
    ]
    let result = SnoozeRule.split([first, second, third], entries: entries, now: now)
    XCTAssertEqual(result.shown.map(\.askId), ["b", "c"])
    XCTAssertEqual(result.snoozed.map(\.askId), ["a"])
  }

  /// Siri's count and next return time come from the entries of the requests the phone knows, not all entries.
  func testRunningKeepsTheEntriesOfTheSnoozedRequestsOnly() {
    let now = at(14, 32)
    let known = ask("a", sentAt: now.addingTimeInterval(-60))
    let entries = [
      entry("a", sentAt: known.sentAt, until: at(15, 32)),
      entry("gone", sentAt: known.sentAt, until: at(14, 40)),
      entry("ended", sentAt: known.sentAt, until: at(14, 0)),
    ]
    XCTAssertEqual(
      SnoozeRule.running(for: [known], in: entries, now: now).map(\.askId), ["a"])
    XCTAssertEqual(
      SnoozeRule.running(for: [ask("ended", sentAt: known.sentAt)], in: entries, now: now), [])
    XCTAssertEqual(
      SnoozeRule.running(for: [ask("a", sentAt: known.sentAt, deployment: "work")], in: entries, now: now),
      [])
  }

  func testHolds() {
    let now = at(14, 32)
    let entries = [
      entry("a", sentAt: at(13, 0), until: at(15, 32)),
      entry("b", sentAt: at(13, 0), until: at(14, 32)),
    ]
    XCTAssertTrue(SnoozeRule.holds(entries, askId: "a", deployment: "home", now: now))
    // An ended snooze, another request, and the same id on another Mac hold nothing.
    XCTAssertFalse(SnoozeRule.holds(entries, askId: "b", deployment: "home", now: now))
    XCTAssertFalse(SnoozeRule.holds(entries, askId: "c", deployment: "home", now: now))
    XCTAssertFalse(SnoozeRule.holds(entries, askId: "a", deployment: "work", now: now))
  }

  func testPruned() {
    let now = at(14, 32)
    let sent = now.addingTimeInterval(-3600)
    let later = now.addingTimeInterval(3600)
    let entries = [
      entry("hist", sentAt: sent, until: later),
      entry("ans", sentAt: sent, until: later),
      entry("closed", sentAt: sent, until: later),
      entry("old", sentAt: now.addingTimeInterval(-90_000), until: later),
      entry("ended", sentAt: sent, until: now),
      entry("running", sentAt: sent, until: later),
    ]
    let records = WaitingRecords(
      history: [
        HistoryEntry(
          askId: "hist", deployment: "home", window: "orchestrator", title: "T", at: now,
          outcome: .dismissed)
      ],
      answered: ["ans"], closed: [ClosedKey.key(deployment: "home", askId: "closed"): "home"])
    let result = SnoozeRule.pruned(entries, records: records, now: now)
    XCTAssertEqual(result.kept.map(\.askId), ["running"])
    XCTAssertEqual(Set(result.cancel), ["hist", "ans", "closed", "old"])
  }

  func testUntilIsAbsoluteAcrossZones() {
    var ny = Calendar(identifier: .gregorian)
    ny.timeZone = TimeZone(identifier: "America/New_York")!
    let until = at(18, 0)
    let now = at(14, 32)
    XCTAssertEqual(SnoozeText.until(until, now: now, calendar: ny, locale: gb), "until 12:00")
    XCTAssertEqual(until, at(18, 0))
  }

  func testUntilText() {
    let now = at(14, 32)
    XCTAssertEqual(SnoozeText.until(at(17, 0), now: now, calendar: cal, locale: gb), "until 17:00")
    XCTAssertEqual(
      SnoozeText.until(at(9, 0, day: 15), now: now, calendar: cal, locale: gb), "until tomorrow 09:00")
  }

  /// A 12-hour locale reads its own hour style (the space before AM may be a narrow no-break one).
  func testClockFollowsTheLocalesHourStyle() {
    let us = Locale(identifier: "en_US")
    func plain(_ text: String) -> String { text.replacingOccurrences(of: "\u{202F}", with: " ") }
    let now = at(14, 32)
    XCTAssertEqual(
      plain(SnoozeText.label(.evening, until: at(18, 0), now: now, calendar: cal, locale: us)),
      "This evening (6:00 PM)")
    XCTAssertEqual(
      plain(SnoozeText.label(.morning, until: at(9, 0, day: 15), now: now, calendar: cal, locale: us)),
      "Tomorrow morning (9:00 AM)")
    XCTAssertEqual(
      plain(SnoozeText.until(at(17, 5), now: now, calendar: cal, locale: us)), "until 5:05 PM")
    XCTAssertEqual(
      plain(AsOfText.text(at(14, 2), now: now, calendar: cal, locale: us)), "as of 2:02 PM")
  }

  func testAsOfSaysTheDayWhenItIsNotToday() {
    let now = at(10, 0)
    XCTAssertEqual(AsOfText.text(at(7, 2), now: now, calendar: cal, locale: gb), "as of 07:02")
    XCTAssertEqual(
      AsOfText.text(at(17, 42, day: 13), now: now, calendar: cal, locale: gb), "as of yesterday 17:42")
  }

  /// A snooze must end after now and before the request expires.
  func testValidUntil() {
    let now = at(14, 32)
    let sent = now.addingTimeInterval(-3600)
    let expiry = sent.addingTimeInterval(WaitingRule.maxAge)
    XCTAssertTrue(SnoozeRule.valid(until: now.addingTimeInterval(1), now: now, sentAt: sent))
    XCTAssertFalse(SnoozeRule.valid(until: now, now: now, sentAt: sent))
    XCTAssertFalse(SnoozeRule.valid(until: now.addingTimeInterval(-60), now: now, sentAt: sent))
    XCTAssertTrue(SnoozeRule.valid(until: expiry.addingTimeInterval(-1), now: now, sentAt: sent))
    XCTAssertFalse(SnoozeRule.valid(until: expiry, now: now, sentAt: sent))
  }

  func testSiriWords() {
    let now = at(14, 32)
    XCTAssertEqual(
      SnoozeText.readNothingNew(snoozed: 2, nextBack: at(17, 0), now: now, calendar: cal, locale: gb),
      "Nothing new. 2 snoozed, the next back at 17:00.")
    XCTAssertEqual(
      SnoozeText.readNothingNew(snoozed: 1, nextBack: at(17, 0), now: now, calendar: cal, locale: gb),
      "Nothing new. 1 snoozed, back at 17:00.")
    XCTAssertEqual(
      SnoozeText.readNothingNew(
        snoozed: 1, nextBack: at(9, 0, day: 15), now: now, calendar: cal, locale: gb),
      "Nothing new. 1 snoozed, back tomorrow at 09:00.")
    XCTAssertEqual(SnoozeText.approveNothing(snoozed: 2), "Nothing to approve. 2 snoozed.")
    XCTAssertEqual(SnoozeText.answerNothing(snoozed: 1), "Nothing to answer. 1 snoozed.")
  }
}
