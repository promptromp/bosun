#if os(macOS)
  // The real process runner, against `fake-bosun` (Fixtures): a copy of it in a fresh temp folder for each test,
  // with its log beside it. Nothing here waits a fixed time: the tests wait on the fake's files and on a
  // process's end, with a failsafe deadline only against a hang.
  import Darwin
  import Foundation
  import XCTest

  @testable import BosunCodec

  final class ProcessBosunRunnerTests: XCTestCase {
    private var folder = URL(fileURLWithPath: "/")
    private var fake = URL(fileURLWithPath: "/")
    private var log: URL { folder.appendingPathComponent("fake.log") }
    private var pidFile: URL { folder.appendingPathComponent("fake.log.pid") }

    override func setUpWithError() throws {
      folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
      try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
      let source = try XCTUnwrap(Bundle.module.url(forResource: "Fixtures/fake-bosun", withExtension: nil))
      fake = folder.appendingPathComponent("bosun")
      try FileManager.default.copyItem(at: source, to: fake)
      try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: fake.path)
    }

    override func tearDownWithError() throws {
      try? FileManager.default.removeItem(at: folder)
    }

    private func runner(_ extra: [String: String] = [:]) -> ProcessBosunRunner {
      var environment = ["PATH": "/usr/bin:/bin", "FAKE_BOSUN_LOG": log.path]
      environment.merge(extra) { _, new in new }
      return ProcessBosunRunner(bosun: fake, environment: environment)
    }

    private func logText() -> String { (try? String(contentsOf: log, encoding: .utf8)) ?? "" }

    private func fakePid() throws -> pid_t {
      let text = try String(contentsOf: pidFile, encoding: .utf8)
      return try XCTUnwrap(pid_t(text.trimmingCharacters(in: .whitespacesAndNewlines)))
    }

    /// Polls until `condition` holds; false if the failsafe deadline passes first.
    private func eventually(failsafe: TimeInterval = 10, _ condition: () -> Bool) -> Bool {
      let deadline = Date().addingTimeInterval(failsafe)
      while !condition() {
        if Date() > deadline { return false }
        usleep(20_000)
      }
      return true
    }

    private func isGone(_ pid: pid_t) -> Bool { kill(pid, 0) == -1 && errno == ESRCH }

    func testRunPassesArgsAndInput() async {
      let input = "  first line\n/second line with \"quotes\" and $dollar\n"
      let result = await runner().run(["send", "--no-item", "acme-api", "-"], input: input, timeout: 10)
      XCTAssertEqual(result.exit, 0)
      XCTAssertEqual(
        logText(),
        "args: [send] [--no-item] [acme-api] [-]\ninput:\n\(input)\n--\n")
    }

    func testNoInputGivesTheChildAnEmptyStandardInput() async {
      let result = await runner().run(["phone", "answer"], input: nil, timeout: 10)
      XCTAssertEqual(result.exit, 0)
      XCTAssertEqual(logText(), "args: [phone] [answer]\ninput:\n\n--\n")
    }

    func testExitCodeAndLastErrorLine() async {
      let stderr = "first\n\n  bosun: the ask is gone  \n\n"
      let result = await runner(["FAKE_BOSUN_EXIT": "3", "FAKE_BOSUN_STDERR": stderr])
        .run(["phone", "answer"], input: nil, timeout: 10)
      XCTAssertEqual(result.exit, 3)
      XCTAssertEqual(result.lastErrorLine, "bosun: the ask is gone")
      XCTAssertTrue(result.stdout.isEmpty)
    }

    func testLastErrorLineIsCutTo300Characters() async {
      let result = await runner([
        "FAKE_BOSUN_EXIT": "1", "FAKE_BOSUN_STDERR": String(repeating: "e", count: 400),
      ])
      .run(["x"], input: nil, timeout: 10)
      XCTAssertEqual(result.lastErrorLine, String(repeating: "e", count: 300))
    }

    func testReportIsReadFromStandardOutput() async throws {
      let result = await runner().run(["phone", "report", "--json"], input: nil, timeout: 10)
      XCTAssertEqual(result.exit, 0)
      let report = try RelayReport.decode(result.stdout)
      XCTAssertEqual(report.contract, 1)
      XCTAssertEqual(report.mac.name, "acme-laptop")
    }

    func testTheLastLineASendPrintsAsItExitsIsRead() async {
      // More than a pipe's buffer before it, so the last line is still in the pipe when the child is reaped.
      let before = String(
        repeating: "2026-12-06 11:11:25 [send] waiting to paste into bosun:orch\n", count: 2_000)
      let result = await runner(["FAKE_BOSUN_STDOUT": before + "delivery: queued\n"])
        .run(["send", "--no-item", "orch", "-"], input: "go with option b", timeout: 10)
      XCTAssertEqual(result.exit, 0)
      XCTAssertEqual(CommandResult.success(.message, result), CommandResult.queued)
    }

    func testLargeOutputIsReadWhileLargeUnreadInputIsWritten() async {
      let report = String(repeating: "x", count: 200_000)
      let input = String(repeating: "y", count: 300_000)
      let result = await runner(["FAKE_BOSUN_REPORT": report])
        .run(["phone", "report", "--json"], input: input, timeout: 30)
      XCTAssertEqual(result.exit, 0)
      XCTAssertEqual(result.stdout.count, report.utf8.count + 1)
    }

    func testStartFailureIsNoExitAndSaysWhy() async {
      let missing = ProcessBosunRunner(
        bosun: folder.appendingPathComponent("no-such-bosun"), environment: ["PATH": "/usr/bin:/bin"])
      let result = await missing.run(["x"], input: nil, timeout: 10)
      XCTAssertNil(result.exit)
      XCTAssertFalse(result.started)
      XCTAssertTrue(result.lastErrorLine.hasPrefix("couldn't start: "), result.lastErrorLine)
      XCTAssertGreaterThan(result.lastErrorLine.count, "couldn't start: ".count)
      XCTAssertFalse(missing.startDetached(["x"]))
    }

    func testDeathBySignalSaysWhichSignal() async {
      let result = await runner(["FAKE_BOSUN_SIGNAL": "9"]).run(["x"], input: nil, timeout: 10)
      XCTAssertNil(result.exit)
      XCTAssertTrue(result.started)
      XCTAssertEqual(result.lastErrorLine, "killed by signal 9")
    }

    func testTheEnvironmentIsTheOnlyOneTheChildGets() async {
      // `env` prints what it was given: the runner's own PATH and HOME must not be merged in.
      let child = ProcessBosunRunner(
        bosun: URL(fileURLWithPath: "/usr/bin/env"), environment: ["ONLY": "this"])
      let printed = await child.run([], input: nil, timeout: 10)
      XCTAssertEqual(printed.exit, 0)
      XCTAssertEqual(String(bytes: printed.stdout, encoding: .utf8), "ONLY=this\n")
    }

    func testTimeoutKillsTheGroupAndReturnsNil() async throws {
      let result = await runner(["FAKE_BOSUN_SLEEP": "30"]).run(["x"], input: nil, timeout: 2)
      XCTAssertNil(result.exit)
      XCTAssertTrue(result.started)
      XCTAssertEqual(result.lastErrorLine, "timed out after 2 s")
      let line = try XCTUnwrap(
        logText().split(separator: "\n").first { $0.hasPrefix("sleep-pid: ") }, "the fake logged no sleep pid"
      )
      let sleepPid = try XCTUnwrap(pid_t(line.dropFirst("sleep-pid: ".count)))
      XCTAssertTrue(eventually { isGone(sleepPid) }, "the fake's sleep (pid \(sleepPid)) is still running")
      XCTAssertTrue(isGone(try fakePid()), "the fake itself was not reaped")
    }

    func testDetachedSurvivesAndRuns() throws {
      let gate = folder.appendingPathComponent("gate")
      let detached = runner(["FAKE_BOSUN_WAIT_FOR": gate.path])
      XCTAssertTrue(detached.startDetached(["update", "--yes"]))
      // It returned while the fake is held at the gate: nothing is logged yet.
      XCTAssertTrue(
        eventually { FileManager.default.fileExists(atPath: pidFile.path) }, "the fake never started")
      XCTAssertEqual(logText(), "")
      let pid = try fakePid()
      XCTAssertEqual(getsid(pid), pid, "the detached child is not the leader of its own session")
      XCTAssertNotEqual(getsid(pid), getsid(0))
      FileManager.default.createFile(atPath: gate.path, contents: Data())
      XCTAssertTrue(eventually { logText().hasPrefix("args: [update] [--yes]\n") }, "the fake never logged")
      XCTAssertTrue(eventually { isGone(pid) }, "the finished detached child was not reaped")
    }
  }
#endif
