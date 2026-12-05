import XCTest

@testable import BosunCodec

/// What the relay keeps on disk: its state file, read by older and newer builds, and what `status --json` prints.
final class RelayStateTests: XCTestCase {
  private let at = Date(timeIntervalSince1970: 1_796_380_000)

  private func sample() -> RelayState {
    var state = RelayState()
    state.sent = ["toolu-0001:4242:session-a": at]
    state.closed = ["toolu-0000:4241:session-a": at]
    state.handledAnswers = ["answer-0001"]
    state.answered = ["toolu-0001:4242:session-a": .typed]
    state.macDigest = "abc123"
    state.macSavedAt = at
    state.sweptAt = at
    state.deployment = "acme-laptop"
    state.closesSaved = ["toolu-0000:4241:session-a": at]
    return state
  }

  func testStateRoundTrips() throws {
    let data = try RelayState.encode(sample())
    XCTAssertEqual(RelayState.read(data), sample())
  }

  func testStateFromALaterBuildIgnoresUnknownKeys() throws {
    var object = try XCTUnwrap(
      try JSONSerialization.jsonObject(with: RelayState.encode(sample())) as? [String: Any])
    object["mutedWindows"] = ["invoice-exporter"]
    object["schedule"] = ["report": "2026-12-04T10:00:00.000Z"]
    let data = try JSONSerialization.data(withJSONObject: object)
    XCTAssertEqual(RelayState.read(data), sample())
  }

  func testAnOutcomeFromALaterBuildIsUnknown() throws {
    let data = Data(#"{"answered": {"a": "typed", "b": "deferred"}}"#.utf8)
    let state = try XCTUnwrap(RelayState.read(data))
    XCTAssertEqual(state.answered, ["a": .typed, "b": .unknown], "done, never answered again")
  }

  func testStateFromAnEarlierBuildTakesDefaults() throws {
    // An earlier build that knew only these two fields.
    let data = Data(
      #"{"sent": {"toolu-0001:4242:session-a": "2026-12-04T10:26:40.000Z"}, "macDigest": "abc"}"#.utf8)
    var expected = RelayState()
    expected.sent = ["toolu-0001:4242:session-a": at]
    expected.macDigest = "abc"
    XCTAssertEqual(RelayState.read(data), expected)
    XCTAssertEqual(RelayState.read(Data("{}".utf8)), RelayState())
  }

  func testStateThatDoesNotDecodeIsNil() {
    XCTAssertNil(RelayState.read(Data("not json".utf8)))
    XCTAssertNil(RelayState.read(Data(#"{"sent": "yesterday"}"#.utf8)), "a known key of the wrong type")
    XCTAssertNil(RelayState.read(Data("[]".utf8)))
  }

  // MARK: status --json

  func testStatusWithoutASnapshot() throws {
    let printed = RelayStatusOutput.json(snapshot: nil, running: false)
    let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: printed) as? [String: Any])
    XCTAssertEqual(object as NSDictionary, ["contract": 1, "running": false])
  }

  func testStatusAddsContractAndRunningToTheSnapshot() throws {
    let snapshot = RelayStatus(
      health: .offline, lastGoodPoll: at, lastError: "reading answers: no network", pausedUntil: nil,
      openAsks: 2, build: "20261204.1200")
    let written = try RelayStatusOutput.encode(snapshot)
    let printed = RelayStatusOutput.json(snapshot: written, running: true)
    let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: printed) as? [String: Any])
    XCTAssertEqual(
      object as NSDictionary,
      [
        "contract": 1, "running": true, "health": "offline", "lastGoodPoll": "2026-12-04T10:26:40.000Z",
        "lastError": "reading answers: no network", "openAsks": 2, "build": "20261204.1200",
      ])
  }

  func testStatusFallbackStillHasContractAndRunning() throws {
    for running in [false, true] {
      let printed = Data(RelayStatusOutput.minimal(running: running).utf8)
      let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: printed) as? [String: Any])
      XCTAssertEqual(object as NSDictionary, ["contract": 1, "running": running])
    }
  }

  func testMisconfiguredSnapshot() throws {
    let snapshot = RelayStatusOutput.misconfigured("no BosunContainerID in Info.plist", build: "dev")
    XCTAssertEqual(snapshot.health, .misconfigured)
    XCTAssertEqual(snapshot.lastError, "no BosunContainerID in Info.plist")
    XCTAssertEqual(snapshot.openAsks, 0)
    let printed = RelayStatusOutput.json(snapshot: try RelayStatusOutput.encode(snapshot), running: true)
    let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: printed) as? [String: Any])
    XCTAssertEqual(object["health"] as? String, "misconfigured")
  }

  func testStatusWithAnUnreadableSnapshotIsJustRunning() throws {
    let printed = RelayStatusOutput.json(snapshot: Data("{torn".utf8), running: true)
    let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: printed) as? [String: Any])
    XCTAssertEqual(object as NSDictionary, ["contract": 1, "running": true])
  }
}
