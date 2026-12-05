import XCTest

@testable import BosunCodec

final class RelayAsksTests: XCTestCase {
  private let start = Date(timeIntervalSince1970: 1_800_000_000)

  private func report(_ asks: [(id: String, held: Bool)]) throws -> RelayReport {
    let items = asks.map { item in
      """
      {"id": "\(item.id)", "window": "acme-exporter", "kind": "permission", "title": "Run tests",
       "since": "2026-12-04T09:00:00Z", "held": \(item.held)}
      """
    }
    let json = """
      {"contract": 1, "mac": {"name": "acme-mac", "status": {"currentVersion": 1}},
       "asks": [\(items.joined(separator: ","))], "watch": []}
      """
    return try RelayReport.decode(Data(json.utf8))
  }

  func testHeldAskIsNotSent() throws {
    let sent = RelayAsks.toSend(try report([("a", false), ("b", true), ("c", false)]), RelayState())
    XCTAssertEqual(sent.map(\.id), ["a", "c"])
  }

  func testSentAskIsNotSentAgain() throws {
    var state = RelayState()
    state.sent["a"] = start
    XCTAssertEqual(RelayAsks.toSend(try report([("a", false), ("b", false)]), state).map(\.id), ["b"])
  }

  func testMissingAskIsClosed() throws {
    var state = RelayState()
    state.sent = ["a": start, "b": start]
    RelayAsks.closing(try report([("b", false)]), &state, now: start.addingTimeInterval(60))
    XCTAssertEqual(state.closed, ["a": start.addingTimeInterval(60)])
    XCTAssertEqual(Set(state.sent.keys), ["b"])
  }

  func testReappearingAskLeavesClosed() throws {
    var state = RelayState()
    state.sent = ["a": start]
    RelayAsks.closing(try report([]), &state, now: start.addingTimeInterval(10))
    XCTAssertEqual(RelayAsks.closedIds(state), ["a"])
    let again = try report([("a", false)])
    RelayAsks.closing(again, &state, now: start.addingTimeInterval(20))
    XCTAssertTrue(state.closed.isEmpty)
    XCTAssertEqual(RelayAsks.closedIds(state), [])
    XCTAssertEqual(RelayAsks.toSend(again, state).map(\.id), ["a"])
  }

  func testAskNeverSentIsNotClosed() throws {
    var state = RelayState()
    state.sent = ["a": start]
    RelayAsks.closing(try report([("a", false), ("held", true)]), &state, now: start)
    XCTAssertTrue(state.closed.isEmpty)
  }

  func testClosedEntryLeavesAfter24Hours() throws {
    var state = RelayState()
    state.closed = ["a": start]
    let empty = try report([])
    RelayAsks.closing(empty, &state, now: start.addingTimeInterval(86_340 + 59))
    XCTAssertEqual(RelayAsks.closedIds(state), ["a"])
    RelayAsks.closing(empty, &state, now: start.addingTimeInterval(86_401))
    XCTAssertEqual(RelayAsks.closedIds(state), [])
  }

  func testMissedListsTheAnswersNotTypedForOpenOrRecentlyClosedAsks() {
    var state = RelayState()
    state.answered = [
      "open-gone": .gone, "open-typed": .typed, "closed-refused": .refused, "forgotten": .unknown,
      "stuck": .answering, "busy": .nothingTyped,
    ]
    state.closed = ["closed-refused": start]
    let missed = RelayAsks.missed(state, open: ["open-gone", "open-typed", "stuck", "busy"])
    XCTAssertEqual(
      missed,
      ["open-gone": "gone", "closed-refused": "refused", "stuck": "unknown", "busy": "nothingTyped"],
      "a typed answer is no miss; an ask neither open nor closed in the last day is left out; an answer "
        + "a report finds still answering was cut short, so whether it typed is unknown")
  }

  func testClosedIdsAreOldestFirstThenById() {
    var state = RelayState()
    state.closed = ["z": start, "b": start.addingTimeInterval(5), "a": start.addingTimeInterval(5)]
    XCTAssertEqual(RelayAsks.closedIds(state), ["z", "a", "b"])
  }

  func testMacDueOnChangeButNotTwiceIn2Seconds() {
    var state = RelayState()
    XCTAssertTrue(RelayAsks.macDue(digest: "d1", state, now: start))
    state.macDigest = "d1"
    state.macSavedAt = start
    XCTAssertFalse(RelayAsks.macDue(digest: "d2", state, now: start.addingTimeInterval(1.9)))
    XCTAssertTrue(RelayAsks.macDue(digest: "d2", state, now: start.addingTimeInterval(2.0)))
    XCTAssertFalse(RelayAsks.macDue(digest: "d1", state, now: start.addingTimeInterval(2.0)))
  }

  func testMacDueEvery300Seconds() {
    var state = RelayState()
    state.macDigest = "d1"
    state.macSavedAt = start
    XCTAssertFalse(RelayAsks.macDue(digest: "d1", state, now: start.addingTimeInterval(299.9)))
    XCTAssertTrue(RelayAsks.macDue(digest: "d1", state, now: start.addingTimeInterval(300)))
  }

  func testStateRoundTrips() throws {
    var state = RelayState()
    state.sent = ["a": start]
    state.closed = ["b": start.addingTimeInterval(30)]
    state.handledAnswers = ["answer-1"]
    state.answered = ["a": .nothingTyped, "c": .answering]
    state.macDigest = "d1"
    state.macSavedAt = start.addingTimeInterval(60)
    state.sweptAt = start.addingTimeInterval(120)
    state.deployment = "acme-mac"
    let encoder = JSONEncoder()
    encoder.dateEncodingStrategy = .iso8601
    let decoder = JSONDecoder()
    decoder.dateDecodingStrategy = .iso8601
    let back = try decoder.decode(RelayState.self, from: encoder.encode(state))
    XCTAssertEqual(back, state)
  }
}
