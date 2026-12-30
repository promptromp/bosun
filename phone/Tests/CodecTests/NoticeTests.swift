import XCTest

@testable import BosunCodec

/// bosun's notice of an approval in the wrong window, from the report's own sample: it informs, offers no answer and
/// never says it needs the Mac, while every other request at the Mac still does.
final class NoticeTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)

  /// The first ask of a report's sample, as the record the phone reads.
  func sample(_ name: String) throws -> Ask {
    let url = try XCTUnwrap(Bundle.module.url(forResource: "Fixtures/\(name)", withExtension: "json"))
    let report = try RelayReport.decode(Data(contentsOf: url))
    return try XCTUnwrap(report.asks.first).record(deployment: "acme-laptop")
  }

  func testTheSampleIsANoticeAndStillTakesNoAnswer() throws {
    let notice = try sample("phone-report-notice")
    XCTAssertTrue(notice.isNotice)
    XCTAssertTrue(notice.needsMac, "what refuses every answer")
    XCTAssertFalse(notice.takesAnswer)
    let actions = CardActions.of(notice)
    XCTAssertEqual(actions.main, .notice)
    XCTAssertNil(actions.second)
    XCTAssertFalse(CardActions.offersOther(notice))
    XCTAssertNil(Recommendation.of(notice))
  }

  func testItsCardSaysAllOfItsWordsAndNothingOfTheMac() throws {
    var notice = try sample("phone-report-notice")
    let words =
      "Your \"Approved all\" went to the acme-api window and approved nothing. 9 items still wait: answer them here "
      + "or in the orchestrator."
    XCTAssertEqual(WhatHappens.of(notice), WhatHappens(text: words, clamped: false))
    notice.body = " "
    XCTAssertEqual(WhatHappens.of(notice)?.text, notice.effect, "the short form")
    notice.effect = ""
    XCTAssertNil(WhatHappens.of(notice), "never the line that sends you to the Mac")
    for text in [Notice.label, Notice.pageLine] { XCTAssertFalse(text.contains("Mac"), text) }
  }

  func testWhateverItCarriesItOffersNoAnswer() {
    let notice = Ask(
      askId: "notice:api:1", title: "T", body: "b", variant: .active, window: "w",
      category: AskCategory.atMac, sentAt: now, options: ["A", "B"], recommended: 1, command: "ls")
    XCTAssertEqual(CardActions.of(notice).main, .notice)
    XCTAssertNil(CardActions.of(notice).second)
  }

  func testTheLockScreenCardKnowsItByItsId() throws {
    let state = CardState.waiting(try sample("phone-report-notice"), by: "nse", at: now)
    XCTAssertTrue(Notice.isNotice(state.askId))
    XCTAssertTrue(state.atMac)
  }

  func testSiriReadsItWithoutTheMacAndActsOnNothing() throws {
    let notice = try sample("phone-report-notice")
    let read = ReadReply.text(
      latest: notice, snoozed: [], fetched: true, now: now, calendar: .current,
      locale: Locale(identifier: "en_US"))
    XCTAssertTrue(read.hasSuffix("answer them here or in the orchestrator."), read)
    XCTAssertEqual(
      VoiceAct.refusal(.approve, latest: notice, snoozed: 0, fetched: true),
      "bosun's latest is only a notice, so nothing was approved.")
    for action in [VoiceAct.Action.answer, .reply] {
      XCTAssertEqual(
        VoiceAct.refusal(action, latest: notice, snoozed: 0, fetched: true),
        "bosun's latest is only a notice, so your answer wasn't sent.")
    }
  }

  func testOnlyATapOnANoticeOpensTheWaitingList() {
    XCTAssertTrue(Notice.opensWaiting(askId: "notice:acme-api:3752e5471b0c7751", opened: true))
    XCTAssertFalse(Notice.opensWaiting(askId: "notice:acme-api:3752e5471b0c7751", opened: false), "cleared")
    for other in ["proposal:mypr:acme/web#7:1", "unlock:task:1", "ask-1", "unknown", "", "a-notice:x"] {
      XCTAssertFalse(Notice.opensWaiting(askId: other, opened: true), other)
    }
  }

  func testTheOtherRequestsAtTheMacAreAsBefore() throws {
    let unlock = try sample("phone-report-unlock")
    XCTAssertFalse(unlock.isNotice)
    XCTAssertEqual(CardActions.of(unlock).main, .atMac)
    XCTAssertEqual(WhatHappens.of(unlock)?.text, unlock.effect)
    var dialog = unlock
    dialog.effect = ""
    XCTAssertEqual(WhatHappens.of(dialog)?.text, WhatHappens.atMac)
    XCTAssertEqual(
      VoiceAct.refusal(.approve, latest: unlock, snoozed: 0, fetched: true),
      "That request needs you at the Mac, so nothing was approved.")
    var missed = DemoData.asks(now: now)[0]
    missed.missed = "gone"
    XCTAssertEqual(CardActions.of(missed).main, .atMac)
    XCTAssertEqual(WhatHappens.of(missed)?.text, AnswerMiss.line("gone"))
  }
}
