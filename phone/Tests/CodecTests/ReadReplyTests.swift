import XCTest

@testable import BosunCodec

final class ReadReplyTests: XCTestCase {
  let cal: Calendar = {
    var calendar = Calendar(identifier: .gregorian)
    calendar.timeZone = TimeZone(identifier: "Europe/Berlin")!
    return calendar
  }()
  let gb = Locale(identifier: "en_GB")

  func at(_ hour: Int, _ minute: Int, day: Int = 14) -> Date {
    cal.date(from: DateComponents(year: 2026, month: 12, day: day, hour: hour, minute: minute))!
  }

  var now: Date { at(14, 32) }

  func ask(deployment: String = Deployment.fallback) -> Ask {
    Ask(
      askId: "a1", title: "T", body: "B", variant: .active, window: "orchestrator",
      category: AskCategory.decideAuth, sentAt: now, deployment: deployment)
  }

  func snooze(_ id: String, until: Date) -> SnoozeEntry {
    SnoozeEntry(askId: id, deployment: Deployment.fallback, sentAt: now, until: until)
  }

  func text(latest: Ask? = nil, snoozed: [SnoozeEntry] = [], fetched: Bool = true) -> String {
    ReadReply.text(
      latest: latest, snoozed: snoozed, fetched: fetched, now: now, calendar: cal, locale: gb)
  }

  let problem = "There was a problem getting bosun's latest activity."

  func testLatestIsReadWithOrWithoutDeployment() {
    XCTAssertEqual(text(latest: ask()), "T. B")
    XCTAssertEqual(text(latest: ask(deployment: "work-laptop")), "From work-laptop: T. B")
  }

  func testCachedAskIsStillReadWhenTheFetchFailed() {
    XCTAssertEqual(text(latest: ask(), fetched: false), "T. B")
  }

  func testNothingWhenCloudKitAnswered() {
    XCTAssertEqual(text(), "bosun has nothing for you.")
  }

  func testNothingNewWhenOnlySnoozedRemain() {
    let entries = [snooze("b", until: at(18, 0)), snooze("c", until: at(17, 0))]
    XCTAssertEqual(text(snoozed: entries), "Nothing new. 2 snoozed, the next back at 17:00.")
  }

  func testProblemWithNothingSnoozed() {
    XCTAssertEqual(text(fetched: false), "\(problem) Try again in a moment.")
  }

  func testProblemWithSnoozed() {
    let two = [snooze("b", until: at(18, 0)), snooze("c", until: at(17, 0))]
    XCTAssertEqual(
      text(snoozed: two, fetched: false), "\(problem) 2 snoozed, the next back at 17:00.")
    XCTAssertEqual(
      text(snoozed: [snooze("b", until: at(17, 0))], fetched: false),
      "\(problem) 1 snoozed, back at 17:00.")
    XCTAssertEqual(
      text(snoozed: [snooze("b", until: at(9, 0, day: 15))], fetched: false),
      "\(problem) 1 snoozed, back tomorrow at 09:00.")
  }

  func testAFailedFetchNeverSaysNothingWaits() {
    XCTAssertNotEqual(text(fetched: false), "bosun has nothing for you.")
    XCTAssertFalse(
      text(snoozed: [snooze("b", until: at(17, 0))], fetched: false).contains("Nothing new"))
  }
}
