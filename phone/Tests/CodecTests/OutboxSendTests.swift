import XCTest

@testable import BosunCodec

/// A save of an outbox record: its timeout, what a failure says, a retry that stops early, and the Mac's note about
/// a failed retry (task:2026-12-15/x89grr).
final class OutboxSendTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)

  func answer(_ id: String, minutesAgo: Double = 1) -> Outgoing {
    .answer(
      Answer(
        id: id, askId: "ask-\(id)", text: "approve", via: "in-app",
        at: now.addingTimeInterval(-60 * minutesAgo),
        locked: false, source: "app", deployment: "home"))
  }

  // MARK: The mapping

  func testEachCodeBecomesItsKindAndKeepsTheCode() {
    let cases: [(Int, SendFailure.Kind)] = [
      (CloudErrorCode.networkUnavailable, .network), (CloudErrorCode.networkFailure, .network),
      (CloudErrorCode.serviceUnavailable, .throttled), (CloudErrorCode.requestRateLimited, .throttled),
      (CloudErrorCode.zoneBusy, .throttled), (CloudErrorCode.notAuthenticated, .noAccount),
      (CloudErrorCode.accountTemporarilyUnavailable, .noAccount), (CloudErrorCode.quotaExceeded, .quota),
      (CloudErrorCode.permissionFailure, .refused), (CloudErrorCode.invalidArguments, .refused),
      (9_999, .refused),
    ]
    for (code, kind) in cases {
      let failure = SendFailure.from(code: code, detail: "d")
      XCTAssertEqual(failure.kind, kind, "\(code)")
      XCTAssertEqual(failure.code, code)
    }
  }

  func testTheReasonIsOneSentenceWithoutTheDetail() {
    let all: [SendFailure] = [
      .timedOut(), .from(code: 4, detail: "secret record name"), .from(code: 7, detail: "x"),
      .from(code: 9, detail: "x"), .from(code: 25, detail: "x"), .from(code: 10, detail: "x"),
    ]
    for failure in all {
      XCTAssertFalse(failure.reason.contains("\n"))
      XCTAssertFalse(failure.reason.contains("secret"))
      XCTAssertTrue(failure.reason.hasSuffix("."), failure.reason)
    }
    XCTAssertEqual(SendFailure.from(code: 10, detail: "x").reason, "iCloud refused it (CloudKit error 10).")
    XCTAssertEqual(SendFailure.timedOut().reason, "iCloud didn't answer within 30 seconds.")
  }

  func testTags() {
    XCTAssertEqual(SendFailure.timedOut().tag, "timeout")
    XCTAssertEqual(SendFailure.from(code: 4, detail: "").tag, "network")
    XCTAssertEqual(SendFailure.from(code: 9, detail: "").tag, "no-account")
    XCTAssertEqual(SendFailure.from(code: 12, detail: "").tag, "ck-12")
  }

  func testOnlyARefusalOfThisRecordLetsARetryGoOn() {
    XCTAssertFalse(SendFailure.from(code: 12, detail: "").stopsRetry)
    for failure in [
      SendFailure.timedOut(), .from(code: 4, detail: ""), .from(code: 9, detail: ""),
      .from(code: 25, detail: ""),
    ] {
      XCTAssertTrue(failure.stopsRetry, failure.tag)
    }
  }

  func testALastFailureSurvivesBeingStored() throws {
    let last = LastSendFailure(failure: .from(code: 6, detail: "busy"), at: now)
    let data = try JSONEncoder().encode(last)
    XCTAssertEqual(try JSONDecoder().decode(LastSendFailure.self, from: data), last)
  }

  // MARK: The timeout

  func testASaveThatNeverReturnsFailsAtItsTimeout() async {
    let started = Date()
    let outcome = await OutboxSend.timed(0.2) {
      try? await Task.sleep(nanoseconds: 60_000_000_000)
      return .sent
    }
    XCTAssertEqual(outcome, .failed(.timedOut(after: 0.2)))
    XCTAssertLessThan(Date().timeIntervalSince(started), 5)
  }

  func testAQuickSaveKeepsItsOutcome() async {
    let sent = await OutboxSend.timed(5) { .sent }
    XCTAssertEqual(sent, .sent)
    let refused = SendFailure.from(code: 12, detail: "x")
    let failed = await OutboxSend.timed(5) { .failed(refused) }
    XCTAssertEqual(failed, .failed(refused))
  }

  // MARK: The retry

  func testARetrySendsEveryRecordWhenAllGo() async {
    let result = await OutboxSend.flush([answer("a"), answer("b")]) { _ in .sent }
    XCTAssertEqual(result, FlushResult(sent: 2, failed: 0, lastFailure: nil, stopped: false))
  }

  func testARetryStopsAtTheFirstTimeout() async {
    var tried: [String] = []
    let result = await OutboxSend.flush([answer("a"), answer("b"), answer("c")]) { outgoing in
      tried.append(outgoing.recordName)
      return .failed(.timedOut())
    }
    XCTAssertEqual(tried.count, 1, "one timeout, not one per record")
    XCTAssertEqual(result.failed, 1)
    XCTAssertTrue(result.stopped)
    XCTAssertEqual(result.lastFailure, .timedOut())
  }

  func testARetryGoesOnPastARecordICloudRefused() async {
    let refused = SendFailure.from(code: 12, detail: "x")
    let first = answer("a").recordName
    let result = await OutboxSend.flush([answer("a"), answer("b")]) {
      $0.recordName == first ? .failed(refused) : .sent
    }
    XCTAssertEqual(result, FlushResult(sent: 1, failed: 1, lastFailure: refused, stopped: false))
  }

  // MARK: In flight

  func testASaveOlderThanItsTimeoutNoLongerCountsAsInFlight() {
    let inFlight = ["fresh": now.addingTimeInterval(-5), "stale": now.addingTimeInterval(-600)]
    XCTAssertEqual(OutboxSend.busy(inFlight, now: now), ["fresh"])
    XCTAssertEqual(OutboxSend.busy([:], now: now), [])
  }

  // MARK: The Mac's note

  func testAFailedRetryIsNotedOncePerKindAnHour() {
    XCTAssertTrue(OutboxSend.notesFailure(tag: "timeout", now: now, last: [:]))
    let noted = ["timeout": now.addingTimeInterval(-600)]
    XCTAssertFalse(OutboxSend.notesFailure(tag: "timeout", now: now, last: noted))
    XCTAssertTrue(OutboxSend.notesFailure(tag: "network", now: now, last: noted), "another kind is news")
    XCTAssertTrue(OutboxSend.notesFailure(tag: "timeout", now: now.addingTimeInterval(3_000), last: noted))
  }

  // MARK: What the request says

  func testTheLineSaysSendingThenWhyItFailed() {
    XCTAssertEqual(
      AnswerUnsent.line("approve", attempt: .sending), "Sending your answer \u{201C}approve\u{201D} to bosun…"
    )
    let failed = AnswerUnsent.line("approve", attempt: .failed(.timedOut()))
    XCTAssertTrue(failed.contains("iCloud didn't answer within 30 seconds."), failed)
    XCTAssertTrue(failed.hasSuffix("Send now tries again."))
    XCTAssertEqual(AnswerUnsent.line("approve", attempt: nil), AnswerUnsent.line("approve"))
  }

  func testAnUnsentRequestCarriesTheTryAndItsLineSaysIt() {
    let ask = Ask(
      askId: "a", title: "T", body: "b", variant: .active, window: "orchestrator",
      category: AskCategory.decide,
      sentAt: now.addingTimeInterval(-60), deployment: "home")
    let records = WaitingRecords(
      history: [], answered: ["a"], closed: [:], unsent: ["a": "approve"], unsentTry: .failed(.timedOut()))
    let waiting = WaitingRule.split(
      asks: [ask], records: records, historyStartedAt: now.addingTimeInterval(-86_400), now: now
    ).waiting
    XCTAssertEqual(waiting.first?.unsentTry, .failed(.timedOut()))
    XCTAssertEqual(
      WhatHappens.of(waiting[0])?.text, AnswerUnsent.line("approve", attempt: .failed(.timedOut())))
  }
}
