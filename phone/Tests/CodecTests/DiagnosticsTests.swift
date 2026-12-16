// Send diagnostics (task:2026-12-16/jwtfnb): the bundle, its cap, which Mac, the button's states and the command.
import Foundation
import XCTest

@testable import BosunCodec

final class DiagnosticsTests: XCTestCase {
  private let now = Date(timeIntervalSince1970: 1_800_000_000)

  private func bundle(log: Int = 3, detail: String = "d") -> DiagnosticsBundle {
    DiagnosticsBundle(
      sentAt: now, versions: .init(app: "1.0", build: "20261216.900", system: "27.2"),
      status: [.init(name: "cloudKitAccount", value: "available")],
      outbox: [
        .init(record: "a1", kind: "answer", askId: "ask-1", name: nil, at: now, inFlight: true),
        .init(record: "e1", kind: "event", askId: nil, name: "app-launch", at: now, inFlight: false),
      ],
      retryCaption: "outbox: sent 0, failed 1",
      lastSendFailure: LastSendFailure(failure: .timedOut(), at: now),
      macs: [.init(deployment: "work", reportedAt: now, actions: ["compose", "diagnostics"])],
      log: (0..<log).map { .init(at: now, source: "app", name: "n\($0)", detail: detail, askId: nil) })
  }

  func testTheHeadlineSaysTheAccountTheOutboxAndTheLastFailure() {
    XCTAssertEqual(
      bundle().headline,
      "iCloud available; outbox 2 pending, 1 in flight; last save failed: timeout; app 1.0 (20261216.900), iOS 27.2"
    )
  }

  func testASmallBundleKeepsEveryLine() {
    let (kept, json) = bundle().capped()
    XCTAssertEqual(kept.log.count, 3)
    XCTAssertEqual(kept.logLeftOut, 0)
    let object = try? JSONSerialization.jsonObject(with: Data(json.utf8)) as? [String: Any]
    XCTAssertEqual((object?["outbox"] as? [Any])?.count, 2)
  }

  func testABigBundleLeavesOutItsOldestLinesUntilItFits() {
    let big = bundle(log: 400, detail: String(repeating: "x", count: 300))
    let (kept, json) = big.capped()
    XCTAssertLessThanOrEqual(json.utf8.count, DiagnosticsBundle.byteLimit)
    XCTAssertEqual(kept.log.count + kept.logLeftOut, 400)
    XCTAssertEqual(kept.log.last?.name, "n399", "the newest lines stay")
  }

  func testLinesKeepTheAskIdButNeverAnAnswersWords() {
    var line = LogLine(
      event: Event(
        id: "e", name: "answer", detail: String(repeating: "y", count: 500), at: now, source: "app",
        locked: false))
    line.askId = "ask-9"
    line.text = "approve the merge"
    let lines = DiagnosticsBundle.lines([line])
    XCTAssertEqual(lines.first?.askId, "ask-9")
    XCTAssertEqual(lines.first?.detail.count, DiagnosticsBundle.detailLimit)
    XCTAssertFalse(
      DiagnosticsBundle(
        sentAt: now, versions: .init(app: "", build: "", system: ""), status: [], outbox: [],
        retryCaption: "",
        lastSendFailure: nil, macs: [], log: lines
      ).encoded().contains("approve the merge"))
  }

  func testPendingMarksWhatIsInFlight() {
    let answer = Answer(id: "a", askId: "ask", text: "yes", via: "tap", at: now, locked: false, source: "app")
    let event = Event(id: "e", name: "n", detail: "", at: now, source: "app", locked: false)
    let pending = DiagnosticsBundle.pending([.answer(answer), .event(event)], busy: ["a"])
    XCTAssertEqual(pending.map(\.inFlight), [true, false])
    XCTAssertEqual(pending.first?.askId, "ask")
    XCTAssertEqual(pending.last?.name, "n")
  }

  private func mac(_ name: String, at: TimeInterval, actions: [String]) -> MacRecord {
    var status = MacStatus()
    status.actions = actions
    return MacRecord(deployment: name, reportedAt: now.addingTimeInterval(at), status: status)
  }

  func testTheTargetIsTheLatestMacWhoseRelayTakesDiagnostics() {
    let macs = [
      mac("old-relay", at: 100, actions: ["compose"]),
      mac("home", at: -50, actions: ["diagnostics"]),
      mac("work", at: 10, actions: ["diagnostics"]),
    ]
    XCTAssertEqual(DiagnosticsSend.target(macs)?.deployment, "work")
    XCTAssertNil(DiagnosticsSend.target([mac("old-relay", at: 0, actions: ["compose"])]))
    XCTAssertTrue(DiagnosticsSend.noTarget([mac("x", at: 0, actions: [])]).contains("newer relay"))
    XCTAssertEqual(DiagnosticsSend.noTarget([]), "No Mac has reported to this phone yet.")
  }

  func testTheStateFollowsTheCommandAndGivesUpWaitingForAClaim() {
    var command = Command.draft(deployment: "work", action: .diagnostics, args: ["bundle": "{}"], now: now)
    XCTAssertEqual(DiagnosticsSend.state(of: command, mac: "work", waited: 5), .waiting(mac: "work"))
    if case .failed(let reason) = DiagnosticsSend.state(of: command, mac: "work", waited: 120) {
      XCTAssertTrue(reason.contains("hasn't picked them up"))
    } else {
      XCTFail("a command nobody claimed in time fails")
    }
    command.state = .running
    XCTAssertEqual(DiagnosticsSend.state(of: command, mac: "work", waited: 200), .waiting(mac: "work"))
    XCTAssertTrue(
      DiagnosticsSend.offersFallback(DiagnosticsSend.state(of: command, mac: "work", waited: 300)),
      "a claimed command that never finishes ends, with Share and Copy")
    command.state = .done
    XCTAssertEqual(DiagnosticsSend.state(of: command, mac: "work", waited: 5), .delivered(mac: "work"))
    command.state = .failed
    command.result = "this Mac's relay doesn't know this command"
    XCTAssertEqual(
      DiagnosticsSend.state(of: command, mac: "work", waited: 5),
      .failed(reason: "work didn't take them: this Mac's relay doesn't know this command."))
  }

  func testTheButtonWaitsWhileItSendsAndOffersTheFallbackOnlyOnAFailure() {
    XCTAssertEqual(DiagnosticsSend.buttonTitle(.saving), "Sending…")
    XCTAssertEqual(DiagnosticsSend.buttonTitle(.idle), "Send diagnostics")
    XCTAssertEqual(DiagnosticsSend.buttonTitle(.failed(reason: "r")), "Send diagnostics again")
    XCTAssertTrue(DiagnosticsSend.busy(.waiting(mac: "w")))
    XCTAssertFalse(DiagnosticsSend.busy(.failed(reason: "r")))
    XCTAssertTrue(DiagnosticsSend.offersFallback(.failed(reason: "r")))
    XCTAssertFalse(DiagnosticsSend.offersFallback(.delivered(mac: "w")))
    XCTAssertNil(DiagnosticsSend.line(.idle))
    XCTAssertEqual(DiagnosticsSend.line(.failed(reason: "r")), "r")
  }

  func testTheCommandRunsBosunPhoneDiagnosticsWithTheBundleOnItsInput() {
    let json = bundle().capped().json
    let command = Command.draft(deployment: "work", action: .diagnostics, args: ["bundle": json], now: now)
    XCTAssertEqual(
      try CommandTable.argv(command).get(),
      ["bosun", "phone", "diagnostics", "--command", Command.recordName(command.commandId), "--json"])
    XCTAssertEqual(CommandTable.input(command), command.argsJSON)
    XCTAssertFalse(CommandTable.detached(command))
  }

  func testTheCommandRefusesWhatIsNotABundle() {
    func refusal(_ args: [String: String]) -> String? {
      let command = Command.draft(deployment: "work", action: .diagnostics, args: args, now: now)
      if case .failure(let refused) = CommandTable.argv(command) { return refused.reason }
      return nil
    }
    XCTAssertEqual(refusal([:]), "diagnostics needs bundle")
    XCTAssertEqual(refusal(["bundle": "{}", "x": "1"]), "diagnostics takes only bundle, not x")
    XCTAssertEqual(refusal(["bundle": "[1]"]), "the diagnostics are not a JSON object")
    XCTAssertNotNil(refusal(["bundle": "{\"a\":\"" + String(repeating: "z", count: 50_000) + "\"}"]))
  }
}
