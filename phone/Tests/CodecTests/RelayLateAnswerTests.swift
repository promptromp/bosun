import XCTest

@testable import BosunCodec

/// task:2026-12-14/yfcxr4: a phone answer to a request its Mac closed a moment before used to be dropped without a
/// word, and the phone said "Answered". The relay now reads answers to requests closed in the last `lateWindow`,
/// records each as `late` (never run), lists it in the Mac record's `missed`, and saves the Closes record again after
/// that, so the phone wakes and reads it.
final class RelayLateAnswerTests: XCTestCase {
  private let permission = "toolu-0001:4242:session-a"
  private let question = "toolu-0002:4243:session-b"
  private let start = Date(timeIntervalSince1970: 1_800_000_000)

  private func seen(_ name: String, ask: String, at seconds: TimeInterval) -> SeenAnswer {
    let answer = Answer(
      id: name, askId: ask, text: "approve", via: "live-approve", at: RelayFixture.start, locked: false,
      source: "phone", deployment: "acme-laptop")
    return SeenAnswer(
      recordName: name, answer: answer, createdAt: RelayFixture.start.addingTimeInterval(seconds))
  }

  // MARK: Which requests are still read

  func testOnlyRecentClosesWithNoAnswerRunAreWatched() {
    var state = RelayState()
    state.closed = [
      "recent": start, "old": start.addingTimeInterval(-RelayAsks.lateWindow - 1), "typed": start,
    ]
    state.answered = ["typed": .typed]
    XCTAssertEqual(RelayAsks.lateWatch(state, now: start.addingTimeInterval(1)), ["recent"])
  }

  func testAReopenedRequestDropsItsLateAnswer() throws {
    var state = RelayState()
    state.closed = [permission: start]
    state.answered = [permission: .late, question: .gone]
    state.lateInMac = [permission]
    state.lateSaved = [permission]
    let report = try RelayFixture.report()  // lists both asks: open again
    RelayAsks.closing(report, &state, now: start)
    XCTAssertNil(state.answered[permission], "a new answer may run")
    XCTAssertEqual(state.answered[question], .gone, "other outcomes stay")
    XCTAssertEqual(state.lateInMac, [])
    XCTAssertEqual(state.lateSaved, [])
  }

  func testTheLateClosesSaveIsDueOnlyOnceTheMacRecordHoldsIt() {
    var state = RelayState()
    XCTAssertFalse(RelayAsks.lateClosesDue(state))
    state.lateInMac = ["a"]
    XCTAssertTrue(RelayAsks.lateClosesDue(state))
    state.lateSaved = ["a"]
    XCTAssertFalse(RelayAsks.lateClosesDue(state))
  }

  func testTheLateOutcomeIsListedAsMissedWhileClosed() {
    var state = RelayState()
    state.closed = ["a": start]
    state.answered = ["a": .late, "b": .late]
    XCTAssertEqual(RelayAsks.missed(state, open: []), ["a": "late"], "b is neither open nor closed")
  }

  func testTheStateFileKeepsIt() throws {
    var state = RelayState()
    state.answered = ["a": .late]
    state.lateInMac = ["a"]
    state.lateSaved = ["a"]
    let read = try XCTUnwrap(RelayState.read(RelayState.encode(state)))
    XCTAssertEqual(read, state)
  }

  // MARK: The plan

  func testTheFirstAnswerToARecentCloseIsLateTheRestHandled() throws {
    let report = try RelayFixture.report()
    let open = report.asks.filter { $0.id == question }
    let plan = RelayAnswers.jobs(
      [
        seen("a2", ask: permission, at: 20), seen("a1", ask: permission, at: 10),
        seen("x", ask: "other", at: 5),
      ],
      open: open, RelayState(), closed: [permission])
    XCTAssertEqual(plan.late.map(\.recordName), ["a1"])
    XCTAssertEqual(Set(plan.handled), ["a2", "x"], "a later one, and one to a request not watched")
    XCTAssertEqual(plan.jobs, [])
  }

  func testAnAnswerHandledWhileOpenIsNeverLateAfterTheClose() throws {
    // Refused (or typed) while the ask was open: its record is handled, so the close that follows finds no late one.
    var state = RelayState()
    state.handledAnswers = ["a1"]
    let plan = RelayAnswers.jobs(
      [seen("a1", ask: permission, at: 10)], open: [], state, closed: [permission])
    XCTAssertTrue(plan.late.isEmpty)
    XCTAssertEqual(plan.handled, [])
  }

  func testWordsAboutAProposalAreNeverLate() {
    let id = Proposal.idPrefix + "abc"
    let note = Answer(
      id: "n", askId: id, text: "not yet", via: ProposalNote.via, at: start, locked: false, source: "phone")
    let plan = RelayAnswers.jobs(
      [SeenAnswer(recordName: "n", answer: note, createdAt: start)], open: [], RelayState(), closed: [id])
    XCTAssertTrue(plan.late.isEmpty)
    XCTAssertEqual(plan.handled, ["n"])
  }

  // MARK: The engine

  func testALateAnswerIsNeverRunAndWakesThePhoneAfterTheMacRecord() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    // The Mac answers the permission: the next report no longer lists it.
    rig.bosun.reply("phone report", RelayFixture.ok(try RelayFixture.reportData(dropping: [permission])))
    rig.clock.advance(2)
    await rig.engine.tick(watchFired: true)
    XCTAssertNotNil(rig.states.current.closed[permission])
    let closesBefore = await rig.store.closesSaves.count

    // Then the phone's answer to it comes.
    await rig.store.setAnswers([seen("ans-1", ask: permission, at: 10)])
    rig.clock.advance(6)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.bosun.calls("phone answer").count, 0, "never run")
    XCTAssertEqual(rig.states.current.answered[permission], .late)
    XCTAssertTrue(rig.states.current.handledAnswers.contains("ans-1"))
    let events = await rig.store.events
    XCTAssertTrue(events.contains { $0.detail == "\(permission) late" })

    rig.clock.advance(2)
    await rig.engine.tick(watchFired: false)
    let saves = await rig.store.macSaves
    let status = try XCTUnwrap(
      try JSONSerialization.jsonObject(with: try XCTUnwrap(saves.last).status) as? [String: Any])
    XCTAssertEqual(status["missed"] as? [String: String], [permission: "late"])
    let closes = await rig.store.closesSaves
    XCTAssertEqual(closes.count, closesBefore + 1, "the Closes record again, to wake the phone")
    let calls = await rig.store.calls
    XCTAssertLessThan(
      try XCTUnwrap(calls.lastIndex(of: "saveMac")), try XCTUnwrap(calls.lastIndex(of: "saveCloses")),
      "after the Mac record, which the phone then reads")
    XCTAssertEqual(rig.states.current.lateSaved, [permission])

    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)
    let again = await rig.store.closesSaves.count
    XCTAssertEqual(again, closesBefore + 1, "once")
  }

  func testAnAnswerPastTheWindowIsNotRead() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    rig.bosun.reply("phone report", RelayFixture.ok(try RelayFixture.reportData(dropping: [permission])))
    rig.clock.advance(2)
    await rig.engine.tick(watchFired: true)
    rig.clock.advance(RelayAsks.lateWindow + 1)
    await rig.store.setAnswers([seen("ans-1", ask: permission, at: 10)])
    await rig.engine.tick(watchFired: false)
    let queries = await rig.store.answerQueries
    XCTAssertFalse(queries.last?.contains(permission) ?? false)
    XCTAssertNil(rig.states.current.answered[permission])
  }
}
