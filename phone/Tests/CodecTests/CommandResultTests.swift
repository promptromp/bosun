import XCTest

@testable import BosunCodec

final class CommandResultTests: XCTestCase {
  private let screen = "SCREEN-TEXT: rm -rf ~/acme-invoices"

  private func run(_ exit: Int32?, _ line: String) -> RunResult {
    RunResult(exit: exit, stdout: Data(), lastErrorLine: line)
  }

  func testNoExitsResultHoldsStandardError() {
    let actions: [CommandAction] = [.schedule, .refresh, .update, .start, .stop, .message]
    for action in actions {
      for code: Int32 in [1, 2, 3, 4, 5, 70, 127] {
        let text = CommandResult.failure(action, run(code, "Traceback: \(screen)"))
        XCTAssertFalse(text.contains(screen), "\(action) \(code): \(text)")
        XCTAssertTrue(text.hasSuffix("(exit \(code))"), text)
      }
    }
  }

  func testEachCommandsOwnMeanings() {
    XCTAssertEqual(
      CommandResult.failure(.message, run(1, "x")),
      "not delivered: the window is busy, waiting for you, or gone (exit 1)")
    XCTAssertEqual(
      CommandResult.failure(.stop, run(3, "x")),
      "the wait for busy windows ran out; nothing was stopped (exit 3)")
    XCTAssertEqual(CommandResult.failure(.refresh, run(5, "x")), "a window did not start (exit 5)")
    XCTAssertEqual(
      CommandResult.failure(.start, run(1, "x")),
      "the morning start's job is not loaded, or launchd would not start it (exit 1)")
    XCTAssertEqual(CommandResult.failure(.schedule, run(1, "x")), "bosun refused the setting (exit 1)")
    XCTAssertEqual(
      CommandResult.failure(.message, run(2, "x")), "bosun refused the command's arguments (exit 2)")
    XCTAssertEqual(CommandResult.failure(.refresh, run(1, "x")), "bosun's refresh failed (exit 1)")
    XCTAssertEqual(CommandResult.failure(.diagnostics, run(4, "x")), "bosun refused the diagnostics (exit 4)")
    XCTAssertEqual(
      CommandResult.failure(.diagnostics, run(5, "x")),
      "kept on the Mac, but its orchestrator couldn't be told (exit 5)")
  }

  func testARunWithoutAnExitKeepsTheRunnersOwnWords() {
    XCTAssertEqual(
      CommandResult.failure(.refresh, run(nil, "timed out after 120 s")), "timed out after 120 s")
  }

  // MARK: A refused schedule change

  private func settings(_ exit: Int32, _ stdout: String) -> RunResult {
    RunResult(exit: exit, stdout: Data(stdout.utf8), lastErrorLine: "ERROR: \(screen)")
  }

  func testARefusedScheduleSaysBosunsReason() {
    let refusal =
      #"{"contract": 1, "error": "moving the Mac's wake needs your password: run this in Terminal"}"#
    XCTAssertEqual(
      CommandResult.failure(.schedule, settings(1, refusal + "\n")),
      "moving the Mac's wake needs your password: run this in Terminal (exit 1)")
    XCTAssertEqual(
      CommandText.stateLine(
        .failed, result: CommandResult.failure(.schedule, settings(1, refusal)), mac: "Home",
        macFresh: true),
      "Failed: moving the Mac's wake needs your password: run this in Terminal (exit 1)")
  }

  func testOnlyTheSettingsObjectIsRead() {
    for stdout in [
      "", "not json", #"{"error": "no contract"}"#, #"{"contract": 2, "error": "x"}"#,
      #"{"contract": 1, "error": "  "}"#, #"["contract", 1]"#,
    ] {
      XCTAssertEqual(
        CommandResult.failure(.schedule, settings(1, stdout)), "bosun refused the setting (exit 1)", stdout)
    }
    let refusal = #"{"contract": 1, "error": "x"}"#
    XCTAssertEqual(
      CommandResult.failure(.schedule, settings(2, refusal)), "bosun refused the command's arguments (exit 2)"
    )
    XCTAssertEqual(CommandResult.failure(.refresh, settings(1, refusal)), "bosun's refresh failed (exit 1)")
  }

  func testARefusalIsOneLineAndCut() {
    let long = String(repeating: "a", count: 400)
    let text = CommandResult.failure(
      .schedule, settings(1, #"{"contract": 1, "error": "two\nlines \#(long)"}"#))
    XCTAssertTrue(text.hasPrefix("two lines aaa"), text)
    XCTAssertEqual(text.count, CommandResult.refusalLimit + " (exit 1)".count)
  }
}
