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

  func ask(deployment: String = Deployment.fallback, category: String = AskCategory.decideAuth) -> Ask {
    Ask(
      askId: "a1", title: "T", body: "B", variant: .active, window: "orchestrator",
      category: category, sentAt: now, deployment: deployment)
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

  func testAnAtMacRequestIsReadWithWhereToAnswerIt() {
    XCTAssertEqual(
      text(latest: ask(category: AskCategory.atMac)), "T. B It needs you at the Mac.")
    XCTAssertEqual(
      text(latest: ask(deployment: "work-laptop", category: AskCategory.atMac)),
      "From work-laptop: T. B It needs you at the Mac.")
  }

  func testAFailedFetchNeverSaysNothingWaits() {
    XCTAssertNotEqual(text(fetched: false), "bosun has nothing for you.")
    XCTAssertFalse(
      text(snoozed: [snooze("b", until: at(17, 0))], fetched: false).contains("Nothing new"))
  }

  // MARK: VoiceAct

  func refusal(
    _ action: VoiceAct.Action, latest: Ask? = nil, snoozed: Int = 0, fetched: Bool = true
  ) -> String? {
    VoiceAct.refusal(action, latest: latest, snoozed: snoozed, fetched: fetched)
  }

  func testAKnownRequestIsActedOnWhateverTheFetchSaid() {
    for action in [VoiceAct.Action.approve, .answer] {
      for fetched in [true, false] {
        XCTAssertNil(refusal(action, latest: ask(), snoozed: 2, fetched: fetched))
      }
    }
  }

  func testAnAtMacRequestRefusesBothActionsWhateverTheFetchSaid() {
    let latest = ask(category: AskCategory.atMac)
    for fetched in [true, false] {
      XCTAssertEqual(
        refusal(.approve, latest: latest, fetched: fetched),
        "That request needs you at the Mac, so nothing was approved.")
      XCTAssertEqual(
        refusal(.answer, latest: latest, snoozed: 2, fetched: fetched),
        "That request needs you at the Mac, so your answer wasn't sent.")
    }
  }

  func testAnAtMacRequestRefusesSirisMessageReply() {
    XCTAssertEqual(
      refusal(.reply, latest: ask(category: AskCategory.atMac)),
      "That request needs you at the Mac, so your answer wasn't sent.")
    // Any other request, or none, is replied to as before.
    XCTAssertNil(refusal(.reply, latest: ask()))
    XCTAssertNil(refusal(.reply, snoozed: 2, fetched: false))
  }

  func testAFailedFetchWithNothingKnownRefusesBothActions() {
    let approve =
      "There was a problem getting bosun's latest activity, so nothing was approved. Try again in a moment."
    let answer =
      "There was a problem getting bosun's latest activity, so your answer wasn't sent. Try again in a moment."
    for snoozed in [0, 3] {
      XCTAssertEqual(refusal(.approve, snoozed: snoozed, fetched: false), approve)
      XCTAssertEqual(refusal(.answer, snoozed: snoozed, fetched: false), answer)
    }
  }

  func testAnsweredFetchWithOnlySnoozedSaysSoUnchanged() {
    XCTAssertEqual(
      refusal(.approve, snoozed: 2), SnoozeText.approveNothing(snoozed: 2))
    XCTAssertEqual(
      refusal(.answer, snoozed: 2), SnoozeText.answerNothing(snoozed: 2))
  }

  func testAnsweredFetchWithNothingActsOnNoOpenAsk() {
    XCTAssertNil(refusal(.approve))
    XCTAssertNil(refusal(.answer))
  }

  func testAFailedFetchWithNothingKnownNeverActs() {
    for action in [VoiceAct.Action.approve, .answer] {
      for snoozed in 0...3 {
        XCTAssertNotNil(refusal(action, snoozed: snoozed, fetched: false))
      }
    }
  }
}
