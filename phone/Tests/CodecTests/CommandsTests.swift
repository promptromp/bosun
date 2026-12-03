import CloudKit
import XCTest

@testable import BosunCodec

final class CommandsTests: XCTestCase {
    let now = Date(timeIntervalSince1970: 1_790_000_000)

    func cmd(_ action: CommandAction, _ args: [String: String] = [:], state: CommandState = .requested) -> Command {
        Command(commandId: "c1", deployment: "home", action: action, args: args, requestedAt: now, state: state)
    }

    func argv(_ c: Command) -> [String]? { try? CommandTable.argv(c).get() }

    func reason(_ c: Command) -> String? {
        if case .failure(let f) = CommandTable.argv(c) { return f.reason }
        return nil
    }

    func testCommandRoundTrip() {
        var c = cmd(.schedule, ["BOSUN_DAYS": "MTWRF"])
        c.result = "ok"
        c.finishedAt = now
        c.state = .done
        let r = RecordCodec.record(c)
        XCTAssertEqual(r.recordType, "Command")
        XCTAssertEqual(r.recordID.recordName, "cmd-c1")
        XCTAssertEqual(r.recordID.zoneID.zoneName, CKRecordZone.ID.defaultZoneName)
        XCTAssertEqual(r["args"] as? String, #"{"BOSUN_DAYS":"MTWRF"}"#)
        XCTAssertEqual(RecordCodec.command(r), c)
    }

    func testCommandReadsNilWhenUnknownOrIncomplete() {
        let good = RecordCodec.record(cmd(.refresh))
        let bad = RecordCodec.record(cmd(.refresh))
        bad["action"] = "rm-rf"
        XCTAssertNil(RecordCodec.command(bad), "an unknown action can't decode")
        let state = RecordCodec.record(cmd(.refresh))
        state["state"] = "paused"
        XCTAssertNil(RecordCodec.command(state))
        for field in ["commandId", "deployment", "action", "requestedAt", "state"] {
            let r = RecordCodec.record(cmd(.refresh))
            r[field] = nil
            XCTAssertNil(RecordCodec.command(r), "missing \(field)")
        }
        let wrongType = CKRecord(recordType: "Ask", recordID: good.recordID)
        XCTAssertNil(RecordCodec.command(wrongType))
    }

    func testNewId() {
        let a = Command.newId(now: now), b = Command.newId(now: now)
        XCTAssertTrue(a.hasPrefix("1790000000-"))
        XCTAssertEqual(a.count, "1790000000-".count + 6)
        XCTAssertNotEqual(a, b)
    }

    func testArgvTable() {
        XCTAssertEqual(argv(cmd(.refresh)), ["bosun", "refresh"])
        XCTAssertEqual(argv(cmd(.update)), ["bosun", "update", "--yes"])
        XCTAssertEqual(argv(cmd(.start)), ["bosun", "morning", "--now", "--background"])
        XCTAssertEqual(argv(cmd(.stop, ["letFinish": "true"])), ["bosun", "quit", "--let-finish"])
        XCTAssertEqual(argv(cmd(.stop, ["letFinish": "false"])), ["bosun", "quit", "--stop-now"])
        XCTAssertEqual(
            argv(cmd(.schedule, ["BOSUN_AWAKE_UNTIL": "18:30", "BOSUN_DAYS": "MTWRF"])),
            ["bosun", "settings", "set", "BOSUN_AWAKE_UNTIL=18:30", "BOSUN_DAYS=MTWRF", "--json"])
        XCTAssertEqual(
            argv(cmd(.schedule, ["BOSUN_START_TIME": "08:05", "BOSUN_START_AT_LOGIN": "0", "BOSUN_DAYS": "SU"])),
            ["bosun", "settings", "set", "BOSUN_DAYS=SU", "BOSUN_START_AT_LOGIN=0", "BOSUN_START_TIME=08:05", "--json"])
    }

    func testArgvRefusals() {
        XCTAssertEqual(reason(cmd(.schedule, ["PATH": "/x"]))?.contains("PATH"), true)
        XCTAssertEqual(reason(cmd(.schedule, ["BOSUN_START_TIME": "25:00"])), "BOSUN_START_TIME must be HH:MM, 24-hour")
        XCTAssertEqual(reason(cmd(.schedule, ["BOSUN_AWAKE_UNTIL": "7:00"])), "BOSUN_AWAKE_UNTIL must be HH:MM, 24-hour")
        XCTAssertEqual(reason(cmd(.schedule, ["BOSUN_AWAKE_UNTIL": "18:30\n"])), "BOSUN_AWAKE_UNTIL must be HH:MM, 24-hour")
        XCTAssertEqual(reason(cmd(.schedule, ["BOSUN_DAYS": "MMT"]))?.contains("BOSUN_DAYS"), true)
        XCTAssertEqual(reason(cmd(.schedule, ["BOSUN_DAYS": "MXT"]))?.contains("BOSUN_DAYS"), true)
        XCTAssertEqual(reason(cmd(.schedule, ["BOSUN_DAYS": ""]))?.contains("BOSUN_DAYS"), true)
        XCTAssertEqual(reason(cmd(.schedule, ["BOSUN_START_AT_LOGIN": "yes"]))?.contains("BOSUN_START_AT_LOGIN"), true)
        XCTAssertEqual(reason(cmd(.schedule, ["BOSUN_DAYS": "MTWRF", "BOSUN_START_TIME": "x"]))?.contains("BOSUN_START_TIME"), true)
        XCTAssertNotNil(reason(cmd(.schedule)), "an empty schedule")
        XCTAssertEqual(reason(cmd(.stop))?.contains("letFinish"), true)
        XCTAssertEqual(reason(cmd(.stop, ["letFinish": "yes"]))?.contains("letFinish"), true)
        XCTAssertEqual(reason(cmd(.stop, ["letFinish": "true", "x": "1"]))?.contains("x"), true)
        for a in [CommandAction.refresh, .update, .start] {
            XCTAssertNotNil(reason(cmd(a, ["x": "1"])), "\(a) takes no args")
        }
    }

    func testDecideRunsOnce() {
        let c = cmd(.refresh)
        let made = now.addingTimeInterval(-59 * 60)
        XCTAssertEqual(CommandRules.decide(c, createdAt: made, now: now), .run(["bosun", "refresh"]))
        XCTAssertEqual(CommandRules.decide(c, createdAt: now.addingTimeInterval(-3600), now: now), .run(["bosun", "refresh"]))
        for s in [CommandState.running, .done, .failed, .expired] {
            XCTAssertEqual(CommandRules.decide(cmd(.refresh, state: s), createdAt: made, now: now), .ignore)
            XCTAssertEqual(
                CommandRules.decide(cmd(.refresh, state: s), createdAt: now.addingTimeInterval(-7200), now: now), .ignore,
                "state is checked before age")
        }
    }

    func testDecideExpires() {
        let old = now.addingTimeInterval(-61 * 60)
        XCTAssertEqual(CommandRules.decide(cmd(.refresh), createdAt: old, now: now), .expire)
        XCTAssertEqual(CommandRules.decide(cmd(.schedule, ["PATH": "x"]), createdAt: old, now: now), .expire, "age before table")
    }

    func testDecideRefuses() {
        let d = CommandRules.decide(cmd(.stop), createdAt: now, now: now)
        guard case .refuse(let why) = d else { return XCTFail("expected refuse, got \(d)") }
        XCTAssertTrue(why.contains("letFinish"))
    }
}
