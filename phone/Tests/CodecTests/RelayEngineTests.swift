import XCTest

@testable import BosunCodec

final class RelayEngineTests: XCTestCase {
  private let permission = "toolu-0001:4242:session-a"
  private let question = "toolu-0002:4243:session-b"
  private let held = "wait-1796376300000:4244:session-c"

  private func seen(_ name: String, _ text: String, ask: String, at seconds: TimeInterval) -> SeenAnswer {
    let answer = Answer(
      id: name, askId: ask, text: text, via: "card", at: RelayFixture.start, locked: false, source: "phone",
      deployment: "acme-laptop")
    return SeenAnswer(
      recordName: name, answer: answer, createdAt: RelayFixture.start.addingTimeInterval(seconds))
  }

  /// Two ticks at the start: the first reports (and polls commands, sweeps), the second polls answers.
  private func reportThenAnswers(_ rig: RelayRig, _ answers: [SeenAnswer]) async {
    await rig.engine.tick(watchFired: false)
    await rig.store.setAnswers(answers)
    await rig.engine.tick(watchFired: false)
  }

  // MARK: The report and asks

  func testNewAsksAreSavedOnce() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)

    let reports = rig.bosun.calls("phone report")
    XCTAssertEqual(reports.count, 2)
    XCTAssertEqual(reports.first?.args, ["phone", "report", "--json"])
    XCTAssertEqual(reports.first?.timeout, 30)
    XCTAssertNil(reports.first?.input)
    let saves = await rig.store.calls.filter { $0 == "saveNewAsk" }
    XCTAssertEqual(saves.count, 2, "the held ask is never saved, the others once")
    let asks = await rig.store.asks
    XCTAssertEqual(Set(asks.keys), [permission, question])
    XCTAssertEqual(asks[permission]?.deployment, "acme-laptop")
    XCTAssertEqual(Set(rig.states.current.sent.keys), [permission, question])
    XCTAssertEqual(rig.states.current.deployment, "acme-laptop")
    let health = await rig.engine.health
    XCTAssertEqual(health, .ok)
  }

  func testReportWithIdKeysRecordsById() async throws {
    let rig = RelayRig()
    let report = try RelayFixture.reportData(editingMac: {
      $0["id"] = "acme-laptop"
      $0["name"] = "Acme laptop (renamed)"
    })
    rig.bosun.reply("phone report", RelayFixture.ok(report))
    await rig.engine.tick(watchFired: false)

    let asks = await rig.store.asks
    XCTAssertEqual(asks[permission]?.deployment, "acme-laptop", "an ask is keyed by the id, not the name")
    XCTAssertEqual(rig.states.current.deployment, "acme-laptop")
    let saves = await rig.store.macSaves
    XCTAssertEqual(saves.map(\.deployment), ["acme-laptop"], "the Mac record is keyed by the id")
    let queries = await rig.store.commandQueries
    XCTAssertEqual(queries, ["acme-laptop"], "commands are polled by the id")
  }

  func testReportWithoutIdFallsBackToName() async throws {
    let rig = RelayRig()
    let report = try RelayFixture.reportData(editingMac: {
      $0["id"] = nil
      $0["name"] = "Acme-Laptop"
    })
    rig.bosun.reply("phone report", RelayFixture.ok(report))
    await rig.engine.tick(watchFired: false)

    let asks = await rig.store.asks
    XCTAssertEqual(asks[permission]?.deployment, "Acme-Laptop", "the cleaned name, with its case kept")
    let saves = await rig.store.macSaves
    XCTAssertEqual(saves.map(\.deployment), ["Acme-Laptop"])
  }

  func testExistsCountsAsSent() async throws {
    let store = FakeStore()
    await store.preload(try RelayFixture.report().asks[0].record(deployment: "acme-laptop"))
    let rig = RelayRig(store: store)
    await reportThenAnswers(rig, [])

    XCTAssertEqual(Set(rig.states.current.sent.keys), [permission, question])
    let queries = await rig.store.answerQueries
    XCTAssertEqual(queries.map { Set($0) }, [[permission, question]], "an existing ask is open too")
    let snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.health, .ok)
    XCTAssertEqual(snapshot.openAsks, 2)
    XCTAssertNil(snapshot.lastError)
  }

  func testFailedReportClosesNothing() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    let before = rig.states.current

    rig.bosun.reply("phone report", RunResult(exit: 1, stdout: Data(), lastErrorLine: "boom"))
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)
    var health = await rig.engine.health
    XCTAssertEqual(health, .reportFailed)
    XCTAssertEqual(rig.states.current.sent, before.sent)
    XCTAssertEqual(rig.states.current.closed, [:])

    rig.bosun.reply("phone report", RelayFixture.ok(Data("{\"contract\": 1}".utf8)))
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)
    health = await rig.engine.health
    XCTAssertEqual(health, .reportFailed, "JSON that won't decode")
    XCTAssertEqual(rig.states.current.sent, before.sent)
    XCTAssertEqual(rig.states.current.closed, [:])
    let snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.openAsks, 2, "the last good report's asks stay open")
    let macSaves = await rig.store.macSaves
    XCTAssertEqual(macSaves.count, 1)
  }

  func testOldBosunKeepsCommandsAndClosesNothing() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    rig.bosun.reply("phone report", RunResult(exit: 127, stdout: Data(), lastErrorLine: "no such command"))
    await rig.store.setCommands([RelayFixture.command(.refresh, age: 0)])
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)

    let health = await rig.engine.health
    XCTAssertEqual(health, .bosunTooOld)
    XCTAssertEqual(Set(rig.states.current.sent.keys), [permission, question])
    XCTAssertEqual(rig.states.current.closed, [:])
    XCTAssertEqual(rig.bosun.calls("refresh").count, 1)
    let finished = await rig.store.finished
    XCTAssertEqual(finished.map(\.state), [.done])

    // Before any good report, commands are polled for the fallback deployment.
    let fresh = RelayRig()
    fresh.bosun.reply("phone report", RunResult(exit: 2, stdout: Data(), lastErrorLine: "usage"))
    await fresh.engine.tick(watchFired: false)
    let freshHealth = await fresh.engine.health
    XCTAssertEqual(freshHealth, .bosunTooOld)
    let queries = await fresh.store.commandQueries
    XCTAssertEqual(queries, ["acme-fallback"])
  }

  func testMacRecordCarriesClosed() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    rig.bosun.reply("phone report", RelayFixture.ok(try RelayFixture.reportData(dropping: [permission])))
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)

    let saves = await rig.store.macSaves
    XCTAssertEqual(saves.count, 2)
    let last = try XCTUnwrap(saves.last)
    XCTAssertEqual(last.deployment, "acme-laptop")
    XCTAssertEqual(last.at, rig.clock.now())
    let status = try XCTUnwrap(try JSONSerialization.jsonObject(with: last.status) as? [String: Any])
    XCTAssertEqual(status["closed"] as? [String], [permission])
    XCTAssertEqual(status["bosunVersion"] as? String, "2026.12.1", "fields the relay doesn't change are kept")
    XCTAssertEqual((status["windows"] as? [Any])?.count, 4)
    XCTAssertEqual(rig.states.current.closed.keys.sorted(), [permission])
    XCTAssertEqual(rig.states.current.macSavedAt, rig.clock.now())
    XCTAssertNotNil(rig.states.current.macDigest)
  }

  func testAFullyGoodPassClearsLastError() async throws {
    let rig = RelayRig()
    rig.bosun.reply("phone report", RunResult(exit: 1, stdout: Data(), lastErrorLine: "boom"))
    await rig.engine.tick(watchFired: false)
    var snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.lastError, "bosun phone report: exit 1")

    rig.clock.advance(11)
    await rig.engine.tick(watchFired: false)
    snapshot = await rig.engine.snapshot
    XCTAssertEqual(
      snapshot.lastError, "bosun phone report: exit 1", "commands read fine, the report still failed")

    rig.bosun.reply("phone report", RelayFixture.ok(try RelayFixture.reportData()))
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)
    snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.health, .ok)
    XCTAssertNil(snapshot.lastError)
  }

  func testWatchFoldersAreTheLastGoodReports() async throws {
    let rig = RelayRig()
    var folders = await rig.engine.watchFolders
    XCTAssertEqual(folders, [])
    await rig.engine.tick(watchFired: false)
    folders = await rig.engine.watchFolders
    XCTAssertEqual(folders, ["/Users/me/.local/state/bosun/signals"])

    rig.bosun.reply("phone report", RunResult(exit: 1, stdout: Data(), lastErrorLine: "boom"))
    rig.clock.advance(31)
    await rig.engine.tick(watchFired: false)
    folders = await rig.engine.watchFolders
    XCTAssertEqual(folders, ["/Users/me/.local/state/bosun/signals"], "a failed report keeps them")
  }

  // MARK: Answers

  func testStateIsWrittenBeforeAnswering() async throws {
    let rig = RelayRig()
    await reportThenAnswers(rig, [seen("ans-1", "approve", ask: permission, at: 10)])

    let call = try XCTUnwrap(rig.bosun.calls("phone answer").first)
    XCTAssertEqual(call.stateAtRun?.answered[permission], .answering)
    XCTAssertEqual(rig.states.current.answered[permission], .typed)
    XCTAssertTrue(rig.states.current.handledAnswers.contains("ans-1"))
    let events = await rig.store.events
    XCTAssertEqual(events.map(\.name), ["relay-answer"])
    XCTAssertEqual(events.first?.detail, "\(permission) typed")
    XCTAssertEqual(events.first?.source, "relay")
    XCTAssertEqual(events.first?.locked, false)
  }

  func testAnswerWaitsWhenAnsweringCannotBeSaved() async throws {
    let rig = RelayRig()
    await rig.engine.tick(watchFired: false)
    rig.states.failing(true)
    await rig.store.setAnswers([seen("ans-1", "approve", ask: permission, at: 10)])
    await rig.engine.tick(watchFired: false)

    XCTAssertEqual(rig.bosun.calls("phone answer").count, 0, "bosun never runs unrecorded")
    let snapshot = await rig.engine.snapshot
    XCTAssertEqual(snapshot.lastError, "couldn't save the state file")
    let state = await rig.engine.state
    XCTAssertNil(state.answered[permission], "so the next poll tries again")

    rig.states.failing(false)
    rig.clock.advance(6)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.bosun.calls("phone answer").count, 1)
  }

  func testAnswerChoiceAndTextArgs() async throws {
    let rig = RelayRig()
    await reportThenAnswers(
      rig,
      [
        seen("ans-1", "approve", ask: permission, at: 10),
        seen("ans-2", "Check with the finance team", ask: question, at: 11),
      ])

    let calls = rig.bosun.calls("phone answer")
    XCTAssertEqual(calls.count, 2)
    let choice = try XCTUnwrap(calls.first { $0.args[2] == permission })
    XCTAssertEqual(choice.args, ["phone", "answer", permission, "--choice", "Yes", "--answer", "ans-1"])
    XCTAssertNil(choice.input)
    XCTAssertEqual(choice.timeout, 60)
    let text = try XCTUnwrap(calls.first { $0.args[2] == question })
    XCTAssertEqual(text.args, ["phone", "answer", question, "--text", "-", "--answer", "ans-2"])
    XCTAssertEqual(text.input, "Check with the finance team")
    XCTAssertEqual(text.timeout, 60)
    let events = await rig.store.events
    XCTAssertEqual(Set(events.map(\.detail)), ["\(permission) typed", "\(question) typed"])
    XCTAssertEqual(Set(events.map(\.id)).count, 2, "event ids are unique")
  }

  func testNothingTypedUsesUpOnlyThatAnswer() async throws {
    let rig = RelayRig()
    rig.bosun.reply("phone answer", RunResult(exit: 1, stdout: Data(), lastErrorLine: ""))
    let first = seen("ans-1", "approve", ask: permission, at: 10)
    await reportThenAnswers(rig, [first])
    XCTAssertEqual(rig.bosun.calls("phone answer").count, 1)
    XCTAssertEqual(rig.states.current.answered[permission], .nothingTyped)
    XCTAssertTrue(rig.states.current.handledAnswers.contains("ans-1"))

    rig.clock.advance(6)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.bosun.calls("phone answer").count, 1, "the same Answer never runs twice")

    await rig.store.setAnswers([first, seen("ans-2", "deny", ask: permission, at: 20)])
    rig.clock.advance(6)
    await rig.engine.tick(watchFired: false)
    let calls = rig.bosun.calls("phone answer")
    XCTAssertEqual(calls.count, 2, "a later Answer may try again")
    XCTAssertEqual(calls.last?.args, ["phone", "answer", permission, "--choice", "No", "--answer", "ans-2"])
  }

  /// An answer that didn't type reaches the Mac record at the next tick, not at the next 30 s report.
  func testAMissedAnswerReachesTheMacRecordAtOnce() async throws {
    let rig = RelayRig()
    rig.bosun.reply("phone answer", RunResult(exit: 3, stdout: Data(), lastErrorLine: ""))
    await reportThenAnswers(rig, [seen("ans-1", "approve", ask: permission, at: 10)])
    XCTAssertEqual(rig.states.current.answered[permission], .gone)

    rig.clock.advance(2)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.bosun.calls("phone report").count, 2, "the answer made the report due")
    let saves = await rig.store.macSaves
    XCTAssertEqual(saves.count, 2)
    let last = try XCTUnwrap(saves.last)
    let status = try XCTUnwrap(try JSONSerialization.jsonObject(with: last.status) as? [String: Any])
    XCTAssertEqual(status["missed"] as? [String: String], [permission: "gone"])
    XCTAssertEqual(status["closed"] as? [String], [], "the ask is still open on the Mac")
  }

  func testATypedAnswerIsNoMiss() async throws {
    let rig = RelayRig()
    await reportThenAnswers(rig, [seen("ans-1", "approve", ask: permission, at: 10)])
    rig.bosun.reply("phone report", RelayFixture.ok(try RelayFixture.reportData(dropping: [permission])))
    rig.clock.advance(2)
    await rig.engine.tick(watchFired: false)
    let saves = await rig.store.macSaves
    let last = try XCTUnwrap(saves.last)
    let status = try XCTUnwrap(try JSONSerialization.jsonObject(with: last.status) as? [String: Any])
    XCTAssertEqual(status["missed"] as? [String: String], [String: String]())
    XCTAssertEqual(status["closed"] as? [String], [permission])
  }

  func testUnknownResultIsNeverRetried() async throws {
    let rig = RelayRig()
    rig.bosun.reply("phone answer", RunResult(exit: nil, stdout: Data(), lastErrorLine: ""))
    await reportThenAnswers(rig, [seen("ans-1", "approve", ask: permission, at: 10)])
    XCTAssertEqual(rig.states.current.answered[permission], .unknown)
    let events = await rig.store.events
    XCTAssertEqual(events.map(\.detail), ["\(permission) unknown"])

    await rig.store.setAnswers([
      seen("ans-1", "approve", ask: permission, at: 10), seen("ans-2", "deny", ask: permission, at: 20),
    ])
    rig.clock.advance(6)
    await rig.engine.tick(watchFired: false)
    XCTAssertEqual(rig.bosun.calls("phone answer").count, 1)
    XCTAssertTrue(rig.states.current.handledAnswers.contains("ans-2"))

    let again = rig.restarted()
    await again.engine.tick(watchFired: false)
    await again.engine.tick(watchFired: false)
    XCTAssertEqual(again.bosun.calls("phone answer").count, 0, "a restart doesn't retry it either")
  }
}
