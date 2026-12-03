import CloudKit
import XCTest

@testable import BosunCodec

final class CommandsTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)

  func cmd(
    _ action: CommandAction, _ args: [String: String] = [:], state: CommandState = .requested
  ) -> Command {
    Command(commandId: "c1", deployment: "home", action: action, args: args, requestedAt: now, state: state)
  }

  func argv(_ command: Command) -> [String]? { try? CommandTable.argv(command).get() }

  func reason(_ command: Command) -> String? {
    if case .failure(let failure) = CommandTable.argv(command) { return failure.reason }
    return nil
  }

  func testCommandRoundTrip() {
    var command = cmd(.schedule, ["BOSUN_DAYS": "MTWRF"])
    command.result = "ok"
    command.finishedAt = now
    command.state = .done
    let ckRecord = RecordCodec.record(command)
    XCTAssertEqual(ckRecord.recordType, "Command")
    XCTAssertEqual(ckRecord.recordID.recordName, "cmd-c1")
    XCTAssertEqual(ckRecord.recordID.zoneID.zoneName, CKRecordZone.ID.defaultZoneName)
    XCTAssertEqual(ckRecord["args"] as? String, #"{"BOSUN_DAYS":"MTWRF"}"#)
    XCTAssertEqual(RecordCodec.command(ckRecord), command)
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
      let ckRecord = RecordCodec.record(cmd(.refresh))
      ckRecord[field] = nil
      XCTAssertNil(RecordCodec.command(ckRecord), "missing \(field)")
    }
    let wrongType = CKRecord(recordType: "Ask", recordID: good.recordID)
    XCTAssertNil(RecordCodec.command(wrongType))
  }

  func testNewId() {
    let first = Command.newId(now: now)
    let second = Command.newId(now: now)
    XCTAssertTrue(first.hasPrefix("1790000000-"))
    XCTAssertEqual(first.count, "1790000000-".count + 6)
    XCTAssertNotEqual(first, second)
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
      [
        "bosun", "settings", "set", "BOSUN_DAYS=SU", "BOSUN_START_AT_LOGIN=0", "BOSUN_START_TIME=08:05",
        "--json",
      ])
  }

  func testArgvRefusals() {
    XCTAssertEqual(reason(cmd(.schedule, ["PATH": "/x"]))?.contains("PATH"), true)
    XCTAssertEqual(
      reason(cmd(.schedule, ["BOSUN_START_TIME": "25:00"])), "BOSUN_START_TIME must be HH:MM, 24-hour")
    XCTAssertEqual(
      reason(cmd(.schedule, ["BOSUN_AWAKE_UNTIL": "7:00"])), "BOSUN_AWAKE_UNTIL must be HH:MM, 24-hour")
    XCTAssertEqual(
      reason(cmd(.schedule, ["BOSUN_AWAKE_UNTIL": "18:30\n"])), "BOSUN_AWAKE_UNTIL must be HH:MM, 24-hour")
    XCTAssertEqual(reason(cmd(.schedule, ["BOSUN_DAYS": "MMT"]))?.contains("BOSUN_DAYS"), true)
    XCTAssertEqual(reason(cmd(.schedule, ["BOSUN_DAYS": "MXT"]))?.contains("BOSUN_DAYS"), true)
    XCTAssertEqual(reason(cmd(.schedule, ["BOSUN_DAYS": ""]))?.contains("BOSUN_DAYS"), true)
    XCTAssertEqual(
      reason(cmd(.schedule, ["BOSUN_START_AT_LOGIN": "yes"]))?.contains("BOSUN_START_AT_LOGIN"), true)
    XCTAssertEqual(
      reason(cmd(.schedule, ["BOSUN_DAYS": "MTWRF", "BOSUN_START_TIME": "x"]))?.contains("BOSUN_START_TIME"),
      true)
    XCTAssertNotNil(reason(cmd(.schedule)), "an empty schedule")
    XCTAssertEqual(reason(cmd(.stop))?.contains("letFinish"), true)
    XCTAssertEqual(reason(cmd(.stop, ["letFinish": "yes"]))?.contains("letFinish"), true)
    XCTAssertEqual(reason(cmd(.stop, ["letFinish": "true", "x": "1"]))?.contains("x"), true)
    for action in [CommandAction.refresh, .update, .start] {
      XCTAssertNotNil(reason(cmd(action, ["x": "1"])), "\(action) takes no args")
    }
  }

  func testDecideRunsOnce() {
    let command = cmd(.refresh)
    let made = now.addingTimeInterval(-59 * 60)
    XCTAssertEqual(CommandRules.decide(command, createdAt: made, now: now), .run(["bosun", "refresh"]))
    XCTAssertEqual(
      CommandRules.decide(command, createdAt: now.addingTimeInterval(-3600), now: now),
      .run(["bosun", "refresh"]))
    for state in [CommandState.running, .done, .failed, .expired] {
      XCTAssertEqual(CommandRules.decide(cmd(.refresh, state: state), createdAt: made, now: now), .ignore)
      XCTAssertEqual(
        CommandRules.decide(cmd(.refresh, state: state), createdAt: now.addingTimeInterval(-7200), now: now),
        .ignore,
        "state is checked before age")
    }
  }

  func testDecideExpires() {
    let old = now.addingTimeInterval(-61 * 60)
    XCTAssertEqual(CommandRules.decide(cmd(.refresh), createdAt: old, now: now), .expire)
    XCTAssertEqual(
      CommandRules.decide(cmd(.schedule, ["PATH": "x"]), createdAt: old, now: now), .expire,
      "age before table")
  }

  func testDecideRefuses() {
    let decision = CommandRules.decide(cmd(.stop), createdAt: now, now: now)
    guard case .refuse(let why) = decision else { return XCTFail("expected refuse, got \(decision)") }
    XCTAssertTrue(why.contains("letFinish"))
  }
}
