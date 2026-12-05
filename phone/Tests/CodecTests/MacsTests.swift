import CloudKit
import XCTest

@testable import BosunCodec

final class MacsTests: XCTestCase {
  let when = Date(timeIntervalSince1970: 1_790_000_000)

  func testMacRecordRoundTrip() {
    let status = MacStatus(
      bosunVersion: "v2026.12.01", updateAvailable: "v2026.12.02", running: true, since: when,
      schedule: Schedule(days: "MTWRF", start: "08:30", awakeUntil: "18:00", startAtLogin: true),
      wakeNeedsPassword: false, windows: ["orchestrator", "api"],
      agents: [AgentStatus(agent: "claude", version: "2.1.0", windows: 2, outdated: 1)], closed: ["ask-1"])
    let mac = MacRecord(deployment: "home", reportedAt: when, status: status)
    let ckRecord = RecordCodec.record(mac)
    XCTAssertEqual(ckRecord.recordType, "Mac")
    XCTAssertEqual(ckRecord.recordID.recordName, "mac-home")
    XCTAssertEqual(MacRecord.recordName("home"), "mac-home")
    XCTAssertEqual(ckRecord.recordID.zoneID.zoneName, CKRecordZone.ID.defaultZoneName)
    XCTAssertEqual(ckRecord["deployment"] as? String, "home")
    XCTAssertEqual(RecordCodec.macRecord(ckRecord), mac)
  }

  func testMacRecordRejectsOtherTypes() {
    let ckRecord = CKRecord(recordType: "Ask", recordID: CKRecord.ID(recordName: "mac-x"))
    XCTAssertNil(RecordCodec.macRecord(ckRecord))
  }

  func testMacStatusLenient() {
    let status = MacStatus.decode(#"{"version":2,"bosunVersion":"v2026.12.01","new":1}"#)
    XCTAssertEqual(status.bosunVersion, "v2026.12.01")
    XCTAssertEqual(status.version, 2)
    XCTAssertEqual(status.windows, [])
    XCTAssertNil(status.schedule)

    let bad = MacStatus.decode("not json")
    XCTAssertEqual(bad, MacStatus())
    XCTAssertEqual(bad.agents, [])
    XCTAssertEqual(bad.version, MacStatus.currentVersion)

    XCTAssertEqual(MacStatus.decode(#"{"windows":"nope"}"#), MacStatus(), "a bad field reads as unreported")
    XCTAssertEqual(MacStatus.decode("{}").version, MacStatus.currentVersion)
  }

  // Item 13: one bad field, at any depth, loses only itself; `closed` survives everything else.

  func testOneBadNestedFieldKeepsTheRest() throws {
    let json = #"""
      {"bosunVersion":"v2026.12.01","running":"yes","wakeNeedsPassword":true,
       "schedule":{"days":"MTWRF","start":9,"awakeUntil":"18:00","startAtLogin":true},
       "agents":[{"agent":"claude","version":"2.1.0","windows":"two","outdated":1},5,
                 {"agent":"codex","version":7,"windows":1,"outdated":0}],
       "windows":["orchestrator",3,"api"],"closed":["ask-1",null,"ask-2"]}
      """#
    let status = MacStatus.decode(json)
    XCTAssertEqual(status.bosunVersion, "v2026.12.01")
    XCTAssertNil(status.running, "a bad Bool reads as unreported")
    XCTAssertEqual(status.wakeNeedsPassword, true)
    let schedule = try XCTUnwrap(status.schedule)
    XCTAssertEqual(schedule.days, "MTWRF")
    XCTAssertEqual(schedule.start, "", "a bad time reads as unreported: shown as a dash, its control off")
    XCTAssertEqual(schedule.awakeUntil, "18:00")
    XCTAssertEqual(schedule.startAtLogin, true)
    XCTAssertEqual(
      status.agents,
      [
        AgentStatus(agent: "claude", version: "2.1.0", windows: 0, outdated: 1),
        AgentStatus(agent: "codex", version: "", windows: 1, outdated: 0),
      ])
    XCTAssertEqual(status.windows, ["orchestrator", "api"])
    XCTAssertEqual(status.closed, ["ask-1", "ask-2"])
    XCTAssertFalse(MacControls(status).start)
  }

  func testABadStartAtLoginIsUnreported() throws {
    let status = MacStatus.decode(
      #"{"schedule":{"days":"MT","start":"09:00","awakeUntil":"18:00","startAtLogin":"on"}}"#)
    XCTAssertNil(try XCTUnwrap(status.schedule).startAtLogin)
    XCTAssertFalse(MacControls(status).startAtLogin, "nothing to toggle while it is unknown")
    XCTAssertTrue(MacControls(status).awakeUntil)
  }

  func testPythonIsoformatDates() throws {
    // What Python's datetime.isoformat() writes for an aware time: microseconds and a numeric offset.
    let status = MacStatus.decode(#"{"since":"2026-12-02T09:00:00.123456+00:00","closed":["a"]}"#)
    let since = try XCTUnwrap(status.since)
    XCTAssertEqual(
      since.timeIntervalSince(try XCTUnwrap(ISO.parse("2026-12-02T09:00:00Z"))), 0.123456, accuracy: 0.001)
    XCTAssertEqual(
      MacStatus.decode(#"{"since":"2026-12-02T10:00:00+01:00"}"#).since, ISO.parse("2026-12-02T09:00:00Z"))
    XCTAssertEqual(
      MacStatus.decode(#"{"since":"2026-12-02T09:00:00Z"}"#).since, ISO.parse("2026-12-02T09:00:00Z"))
    // No offset (a naive time) is ambiguous: unreported, and the rest kept.
    let naive = MacStatus.decode(#"{"since":"2026-12-02T09:00:00.123456","running":true,"closed":["a"]}"#)
    XCTAssertNil(naive.since)
    XCTAssertEqual(naive.running, true)
    XCTAssertEqual(naive.closed, ["a"])
  }

  func testStatusStillRoundTrips() {
    let status = MacStatus(
      bosunVersion: "v1", running: false, since: ISO.parse("2026-12-02T09:00:00Z"),
      schedule: Schedule(days: "MTWRF", start: "08:30", awakeUntil: "18:00", startAtLogin: nil),
      windows: ["a"], agents: [AgentStatus(agent: "claude", version: "2", windows: 1, outdated: 0)],
      closed: ["x"])
    XCTAssertEqual(MacStatus.decode(status.json), status)
  }

  func testMacRecordWithBadStatusStillReads() {
    let ckRecord = RecordCodec.record(MacRecord(deployment: "home", reportedAt: when, status: MacStatus()))
    ckRecord["status"] = "garbage"
    XCTAssertEqual(RecordCodec.macRecord(ckRecord)?.status, MacStatus())
  }

  // MARK: activity

  private let activityDate = "2026-12-03T10:00:00Z"

  func testActivityRoundTrip() {
    let status = MacStatus(
      windows: ["api"],
      activity: [
        WindowActivity(window: "api", state: .working, doing: "running the tests", since: when),
        WindowActivity(window: "web", state: .waiting, doing: nil, since: when),
        WindowActivity(window: "docs", state: .idle, doing: nil, since: when),
      ])
    XCTAssertEqual(MacStatus.decode(status.json), status)
  }

  func testActivityLenient() {
    let json = """
      {"version": 1, "windows": ["api", "web"], "agents": [{"agent": "claude", "version": "2"}],
       "activity": [
        {"window": "api", "state": "working", "doing": "running the tests", "since": "\(activityDate)"},
        {"state": "working", "since": "\(activityDate)"},
        {"window": "web", "state": "working"},
        {"window": "docs", "state": "sleeping", "since": "\(activityDate)"},
        7]}
      """
    let status = MacStatus.decode(json)
    XCTAssertEqual(status.activity.map(\.window), ["api", "docs"])
    XCTAssertEqual(status.activity.map(\.state), [.working, .idle])
    XCTAssertEqual(status.version, 1)
    XCTAssertEqual(status.windows, ["api", "web"])
    XCTAssertEqual(status.agents.count, 1)
  }

  func testActivityNotAnArrayReadsEmpty() {
    let status = MacStatus.decode(#"{"activity": "x", "windows": ["api"]}"#)
    XCTAssertEqual(status.activity, [])
    XCTAssertEqual(status.windows, ["api"])
  }

  private func doing(_ text: String) -> String? {
    let json =
      #"{"activity": [{"window": "api", "state": "working", "doing": ""# + text
      + #"", "since": ""# + activityDate + #""}]}"#
    return MacStatus.decode(json).activity.first?.doing
  }

  /// The same rule as bosun's `phone_report.doing_line`: at most 120 characters, a longer line cut at a word.
  func testDoingUpTo120IsKeptAndBlankIsNil() {
    XCTAssertEqual(doing(String(repeating: "a", count: 120)), String(repeating: "a", count: 120))
    XCTAssertNil(doing("  "))
  }

  func testALongerDoingIsCutAtAWordWithAnEllipsis() {
    let words = Array(repeating: "tests", count: 30).joined(separator: " ")
    XCTAssertEqual(doing(words), Array(repeating: "tests", count: 20).joined(separator: " ") + "…")
  }

  func testTheCutDropsTrailingPunctuation() {
    let line = String(repeating: "a", count: 110) + " tests, then more words follow here"
    XCTAssertEqual(doing(line), String(repeating: "a", count: 110) + " tests…")
  }

  func testOneWordLongerThanTheLimitIsCutInsideIt() {
    XCTAssertEqual(doing(String(repeating: "a", count: 121)), String(repeating: "a", count: 119) + "…")
  }

  func testOlderStatusHasNoActivity() {
    XCTAssertEqual(MacStatus.decode(#"{"version": 1, "windows": ["api"]}"#).activity, [])
  }

  func testMacStatusWithoutNameDecodes() {
    let old = MacStatus.decode(#"{"version": 1, "bosunVersion": "v2026.12.01", "windows": ["api"]}"#)
    XCTAssertNil(old.name)
    XCTAssertEqual(old.windows, ["api"], "an old record keeps all it had")
    XCTAssertEqual(MacStatus.currentVersion, 1, "an added optional field needs no new version")
  }

  func testMacStatusNameIsTrimmedAndBlankIsMissing() {
    XCTAssertEqual(MacStatus.decode(#"{"name": "  Acme laptop \n"}"#).name, "Acme laptop")
    XCTAssertNil(MacStatus.decode(#"{"name": "   "}"#).name)
    XCTAssertNil(MacStatus.decode(#"{"name": ""}"#).name)
    let wrong = MacStatus.decode(#"{"name": 5, "bosunVersion": "v1"}"#)
    XCTAssertNil(wrong.name, "a name of the wrong type reads as missing")
    XCTAssertEqual(wrong.bosunVersion, "v1")
  }

  func testMacStatusNameRoundTrips() {
    let status = MacStatus(bosunVersion: "v2026.12.01", name: "Acme laptop")
    XCTAssertEqual(MacStatus.decode(status.json), status)
    XCTAssertNil(MacStatus.decode(MacStatus().json).name)
  }
}
