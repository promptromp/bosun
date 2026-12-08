import CloudKit
import XCTest

@testable import BosunCodec

/// The `compose` command: its args' rules, its command line and input, when it runs late or expires, and what the
/// relay makes of bosun's answer.
final class ComposeTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)
  let item = "task:2026-12-07/kyg4gd"

  func compose(_ args: [String: String], state: CommandState = .requested) -> Command {
    Command(
      commandId: "1790000000-a1b2c3", deployment: "home", action: .compose, args: args, requestedAt: now,
      state: state)
  }

  func reason(_ args: [String: String]) -> String? {
    if case .failure(let failure) = CommandTable.argv(compose(args)) { return failure.reason }
    return nil
  }

  // MARK: The args

  func testTheFullArgsRunAsTheContractSays() throws {
    let command = compose([
      "text": "add a total row", "hint": "task", "project": "acme-exporter", "window": "api",
    ])
    XCTAssertEqual(
      try CommandTable.argv(command).get(),
      ["bosun", "phone", "compose", "--command", "cmd-1790000000-a1b2c3", "--json"])
    XCTAssertEqual(
      try CommandTable.argv(command, late: true).get(),
      ["bosun", "phone", "compose", "--command", "cmd-1790000000-a1b2c3", "--json", "--late"])
    XCTAssertEqual(
      CommandTable.input(command),
      #"{"hint":"task","project":"acme-exporter","text":"add a total row","window":"api"}"#,
      "the args JSON, sorted keys, on standard input")
    XCTAssertFalse(CommandTable.detached(command), "the usual 120 s timeout")
  }

  func testLateIsOnlyACompose() throws {
    let refresh = Command(commandId: "c", deployment: "home", action: .refresh, args: [:], requestedAt: now)
    XCTAssertEqual(try CommandTable.argv(refresh, late: true).get(), ["bosun", "refresh"])
  }

  func testTheText() {
    XCTAssertNil(reason(["text": "x"]))
    XCTAssertEqual(reason([:]), "compose needs text")
    XCTAssertEqual(reason(["text": ""]), "write what bosun should do")
    XCTAssertEqual(reason(["text": " \n "]), "write what bosun should do")
    XCTAssertNil(reason(["text": String(repeating: "a", count: 2000)]))
    XCTAssertEqual(reason(["text": String(repeating: "a", count: 2001)]), "it is over 2,000 characters")
    XCTAssertEqual(
      reason(["text": String(repeating: "\u{1F44D}\u{1F3FD}", count: 1001)]), "it is over 2,000 characters",
      "counted as bosun counts: code points")
    for start in ["/clear", "  !rm", "\n#heading"] {
      XCTAssertNotNil(reason(["text": start]), start)
    }
    XCTAssertNil(reason(["text": "a / b ! c # d"]), "only at the start")
  }

  func testTheHint() {
    for hint in ["task", "question", "reach-out", "note"] {
      XCTAssertNil(reason(["text": "x", "hint": hint]), hint)
    }
    for hint in ["", "Task", "reach out", "decide"] {
      XCTAssertEqual(
        reason(["text": "x", "hint": hint]), "the hint must be task, question, reach-out or note")
    }
    XCTAssertEqual(ComposeHint.allCases.map(\.rawValue), ["task", "question", "reach-out", "note"])
  }

  func testTheProjectAndWindow() {
    XCTAssertNil(reason(["text": "x", "project": String(repeating: "p", count: 100)]))
    XCTAssertNotNil(reason(["text": "x", "project": String(repeating: "p", count: 101)]))
    XCTAssertNotNil(reason(["text": "x", "project": ""]))
    XCTAssertEqual(reason(["text": "x", "project": "-rf"]), "a project can't start with -")
    XCTAssertNil(reason(["text": "x", "window": "acme-api"]))
    XCTAssertEqual(reason(["text": "x", "window": "-x"]), "a window name can't start with -")
    XCTAssertEqual(reason(["text": "x", "window": "a|b"]), "that is not a window's name")
    XCTAssertEqual(reason(["text": "x", "window": ""]), "that is not a window's name")
  }

  func testAReply() {
    XCTAssertNil(reason(["text": "keep the column order", "item": item]))
    let onlyThose = "a reply takes only item, text and photos"
    XCTAssertEqual(reason(["text": "x", "item": item, "hint": "task"]), onlyThose)
    XCTAssertEqual(reason(["text": "x", "item": item, "window": "api"]), onlyThose)
    let bad = ["task:2026-12-07", "out:task/abcdef", "task:2026-1-07/abcdef", "task:2026-12-07/abcdeu", "x"]
    for bad in bad {
      XCTAssertEqual(reason(["text": "x", "item": bad]), "a reply needs an item like task:<day>/<id>", bad)
    }
    XCTAssertEqual(
      reason(["text": "/x", "item": item]), "it can't start with /", "the text's rules hold for a reply")
  }

  func testUnknownKeysAreRefused() {
    XCTAssertEqual(
      reason(["text": "x", "when": "today"]),
      "compose takes text, hint, project, window, item and photos, not when")
  }

  func testTaskIds() {
    for good in ["task:2026-12-07/kyg4gd", "task:2026-12-07/7", "task:2026-12-07/120"] {
      XCTAssertTrue(ComposeRules.isTaskId(good), good)
    }
    for bad in [
      "task:2026-12-07/07", "task:2026-12-07/kyg4g", "task:2026-12-07/KYG4GD", "task:2026-12-07/",
      "task:20261207/abcdef", "tasks:2026-12-07/abcdef", "task:2026-12-07/abcdefg", "task:2026-12-07/abcdeo",
    ] {
      XCTAssertFalse(ComposeRules.isTaskId(bad), bad)
    }
  }

  // MARK: When it runs

  private func decide(age: TimeInterval, state: CommandState = .requested) -> CommandRules.Decision {
    CommandRules.decide(
      compose(["text": "x"], state: state), createdAt: now.addingTimeInterval(-age), now: now)
  }

  private let onTime = ["bosun", "phone", "compose", "--command", "cmd-1790000000-a1b2c3", "--json"]

  func testAComposeRunsAsSentWithinTheHour() {
    XCTAssertEqual(decide(age: 0), .run(onTime))
    XCTAssertEqual(decide(age: 3600), .run(onTime), "exactly an hour is on time")
  }

  func testAComposeRunsLateUpToADay() {
    XCTAssertEqual(decide(age: 3601), .run(onTime + ["--late"]))
    XCTAssertEqual(decide(age: 86_400), .run(onTime + ["--late"]), "exactly a day still runs, late")
  }

  func testAComposeExpiresAfterADay() {
    XCTAssertEqual(decide(age: 86_401), .expire)
    XCTAssertEqual(CommandRules.expiredResult(.compose), "older than a day")
    XCTAssertEqual(CommandRules.expiredResult(.refresh), "older than an hour")
  }

  func testOtherActionsKeepTheHour() {
    let refresh = Command(commandId: "c", deployment: "home", action: .refresh, args: [:], requestedAt: now)
    XCTAssertEqual(CommandRules.decide(refresh, createdAt: now.addingTimeInterval(-3601), now: now), .expire)
    XCTAssertEqual(CommandRules.maxAge(.message), 3600)
  }

  func testCancelledAndFinishedAreIgnored() {
    for state in [CommandState.cancelled, .running, .done, .failed, .expired] {
      XCTAssertEqual(decide(age: 60, state: state), .ignore, state.rawValue)
    }
  }

  func testACancelledRecordRoundTrips() {
    let command = compose(["text": "x"], state: .cancelled)
    XCTAssertEqual(RecordCodec.command(RecordCodec.record(command)), command)
    XCTAssertTrue(CommandText.isFinal(.cancelled))
    XCTAssertEqual(CommandText.stateLine(.cancelled, result: "", mac: "Home", macFresh: true), "Cancelled")
  }

  func testAnOlderBuildSkipsAComposeOrACancelledRecord() {
    let record = RecordCodec.record(compose(["text": "x"]))
    record["action"] = "compose-v2"
    XCTAssertNil(
      RecordCodec.command(record), "an unknown action is no command: the relay fails it, never runs it")
    let state = RecordCodec.record(compose(["text": "x"]))
    state["state"] = "withdrawn"
    XCTAssertNil(RecordCodec.command(state))
  }

  // MARK: bosun's answer

  private func run(_ stdout: String, exit: Int32 = 0) -> RunResult {
    RunResult(exit: exit, stdout: Data(stdout.utf8), lastErrorLine: "the words of a screen")
  }

  func testFiledAndNoted() {
    let accepted =
      #"{"exit":0,"item":"task:2026-12-07/kyg4gd","state":"accepted","repeat":false,"error":null}"#
    XCTAssertEqual(CommandResult.success(.compose, run(accepted)), "filed task:2026-12-07/kyg4gd accepted")
    let proposed =
      #"{"exit":0,"item":"task:2026-12-07/kyg4gd","state":"proposed","repeat":true,"error":null}"#
    XCTAssertEqual(CommandResult.success(.compose, run(proposed)), "filed task:2026-12-07/kyg4gd proposed")
    let noted = #"{"exit":0,"item":"task:2026-12-07/kyg4gd","state":"noted","repeat":false,"error":null}"#
    XCTAssertEqual(CommandResult.success(.compose, run(noted + "\n")), "noted task:2026-12-07/kyg4gd")
  }

  func testUnreadableOutputIsAPlainOk() {
    let bad = [
      "", "filed", "[]", #"{"exit":0}"#, #"{"exit":1,"item":"task:2026-12-07/kyg4gd","state":"accepted"}"#,
      #"{"exit":false,"item":"task:2026-12-07/kyg4gd","state":"accepted"}"#,
      #"{"exit":0,"item":"task:2026-12-07/kyg4gd","state":"done"}"#,
      #"{"exit":0,"item":"out:x/abcdef","state":"accepted"}"#,
      #"{"exit":0,"item":"task:2026-12-07/kyg4gd accepted","state":"accepted"}"#,
      #"{"exit":0,"item":"task:2026-12-07/kyg4gd","state":"accepted"} trailing"#,
    ]
    for stdout in bad {
      XCTAssertEqual(CommandResult.success(.compose, run(stdout)), CommandResult.ok, stdout)
    }
  }

  func testFailuresSayWhatTheExitMeansNeverBosunsText() {
    let json = #"{"exit":3,"item":null,"state":null,"repeat":false,"error":"SECRET words"}"#
    let expected = [
      1: "the Mac's ledger takes no writes right now (an update); send it again in a minute (exit 1)",
      2: "bosun refused the command's arguments (exit 2)",
      3: "the item is gone, or was not sent from the phone (exit 3)",
      4: "bosun refused the text (exit 4)",
      9: "bosun's compose failed (exit 9)",
    ]
    for (code, words) in expected {
      let result = CommandResult.failure(.compose, run(json, exit: Int32(code)))
      XCTAssertEqual(result, words)
      XCTAssertFalse(result.contains("SECRET"))
    }
  }

  func testTheResultReadsBackOnThePhone() {
    XCTAssertEqual(
      ComposeAnswer(result: "filed \(item) accepted"), ComposeAnswer(item: item, state: .accepted))
    XCTAssertEqual(ComposeAnswer(result: "filed \(item) proposed")?.state, .proposed)
    XCTAssertEqual(ComposeAnswer(result: "noted \(item)"), ComposeAnswer(item: item, state: .noted))
    for other in [
      "ok", "", "filed \(item)", "filed \(item) noted", "noted x", "filed x accepted", "noted \(item) x",
    ] {
      XCTAssertNil(ComposeAnswer(result: other), other)
    }
  }

  func testTheSheetsWords() {
    XCTAssertEqual(CommandText.verb(.compose), "Send")
    XCTAssertEqual(
      CommandText.sentence(compose(["text": "x"]), mac: "Home", updateVersion: nil),
      "Send this to Home: bosun files it as yours.")
    XCTAssertEqual(
      CommandText.sentence(compose(["text": "x", "item": item]), mac: "Home", updateVersion: nil),
      "Send your reply to Home.")
  }
}
