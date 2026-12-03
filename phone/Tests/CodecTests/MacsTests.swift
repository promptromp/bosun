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
        let r = RecordCodec.record(mac)
        XCTAssertEqual(r.recordType, "Mac")
        XCTAssertEqual(r.recordID.recordName, "mac-home")
        XCTAssertEqual(MacRecord.recordName("home"), "mac-home")
        XCTAssertEqual(r.recordID.zoneID.zoneName, CKRecordZone.ID.defaultZoneName)
        XCTAssertEqual(r["deployment"] as? String, "home")
        XCTAssertEqual(RecordCodec.macRecord(r), mac)
    }

    func testMacRecordRejectsOtherTypes() {
        let r = CKRecord(recordType: "Ask", recordID: CKRecord.ID(recordName: "mac-x"))
        XCTAssertNil(RecordCodec.macRecord(r))
    }

    func testMacStatusLenient() {
        let s = MacStatus.decode(#"{"version":2,"bosunVersion":"v2026.12.01","new":1}"#)
        XCTAssertEqual(s.bosunVersion, "v2026.12.01")
        XCTAssertEqual(s.version, 2)
        XCTAssertEqual(s.windows, [])
        XCTAssertNil(s.schedule)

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
        let s = MacStatus.decode(json)
        XCTAssertEqual(s.bosunVersion, "v2026.12.01")
        XCTAssertNil(s.running, "a bad Bool reads as unreported")
        XCTAssertEqual(s.wakeNeedsPassword, true)
        let schedule = try XCTUnwrap(s.schedule)
        XCTAssertEqual(schedule.days, "MTWRF")
        XCTAssertEqual(schedule.start, "", "a bad time reads as unreported: shown as a dash, its control off")
        XCTAssertEqual(schedule.awakeUntil, "18:00")
        XCTAssertEqual(schedule.startAtLogin, true)
        XCTAssertEqual(s.agents, [AgentStatus(agent: "claude", version: "2.1.0", windows: 0, outdated: 1),
                                  AgentStatus(agent: "codex", version: "", windows: 1, outdated: 0)])
        XCTAssertEqual(s.windows, ["orchestrator", "api"])
        XCTAssertEqual(s.closed, ["ask-1", "ask-2"])
        XCTAssertFalse(MacControls(s).start)
    }

    func testABadStartAtLoginIsUnreported() throws {
        let s = MacStatus.decode(#"{"schedule":{"days":"MT","start":"09:00","awakeUntil":"18:00","startAtLogin":"on"}}"#)
        XCTAssertNil(try XCTUnwrap(s.schedule).startAtLogin)
        XCTAssertFalse(MacControls(s).startAtLogin, "nothing to toggle while it is unknown")
        XCTAssertTrue(MacControls(s).awakeUntil)
    }

    func testPythonIsoformatDates() throws {
        // What Python's datetime.isoformat() writes for an aware time: microseconds and a numeric offset.
        let s = MacStatus.decode(#"{"since":"2026-12-02T09:00:00.123456+00:00","closed":["a"]}"#)
        let since = try XCTUnwrap(s.since)
        XCTAssertEqual(since.timeIntervalSince(try XCTUnwrap(ISO.parse("2026-12-02T09:00:00Z"))), 0.123456, accuracy: 0.001)
        XCTAssertEqual(MacStatus.decode(#"{"since":"2026-12-02T10:00:00+01:00"}"#).since, ISO.parse("2026-12-02T09:00:00Z"))
        XCTAssertEqual(MacStatus.decode(#"{"since":"2026-12-02T09:00:00Z"}"#).since, ISO.parse("2026-12-02T09:00:00Z"))
        // No offset (a naive time) is ambiguous: unreported, and the rest kept.
        let naive = MacStatus.decode(#"{"since":"2026-12-02T09:00:00.123456","running":true,"closed":["a"]}"#)
        XCTAssertNil(naive.since)
        XCTAssertEqual(naive.running, true)
        XCTAssertEqual(naive.closed, ["a"])
    }

    func testStatusStillRoundTrips() {
        let status = MacStatus(bosunVersion: "v1", running: false, since: ISO.parse("2026-12-02T09:00:00Z"),
                               schedule: Schedule(days: "MTWRF", start: "08:30", awakeUntil: "18:00", startAtLogin: nil),
                               windows: ["a"], agents: [AgentStatus(agent: "claude", version: "2", windows: 1, outdated: 0)],
                               closed: ["x"])
        XCTAssertEqual(MacStatus.decode(status.json), status)
    }

    func testMacRecordWithBadStatusStillReads() {
        let r = RecordCodec.record(MacRecord(deployment: "home", reportedAt: when, status: MacStatus()))
        r["status"] = "garbage"
        XCTAssertEqual(RecordCodec.macRecord(r)?.status, MacStatus())
    }
}
