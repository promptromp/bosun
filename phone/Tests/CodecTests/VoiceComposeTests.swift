import XCTest

@testable import BosunCodec

final class VoiceComposeTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_800_000_000)

  func mac(_ id: String, ago: TimeInterval = 60, compose: Bool = true, display: String? = nil) -> MacRecord {
    var status = MacStatus()
    if compose {
      status.compose = 1
      status.actions = ["compose"]
    }
    status.name = display
    return MacRecord(deployment: id, reportedAt: now.addingTimeInterval(-ago), status: status)
  }

  private func sent(_ plan: VoiceCompose.Plan) -> (Command, String)? {
    if case .send(let command, let mac) = plan { return (command, mac) }
    return nil
  }

  private func refusal(_ plan: VoiceCompose.Plan) -> String? {
    if case .refuse(let line) = plan { return line }
    return nil
  }

  // MARK: The plan

  func testTheWordsGoToTheMacThatReportedLastAsTheSheetsTo() throws {
    let macs = [mac("home", ago: 600, display: "Home"), mac("work", ago: 30, display: "Work")]
    let (command, name) = try XCTUnwrap(sent(VoiceCompose.plan(text: "fix the export", macs: macs, now: now)))
    XCTAssertEqual(command.action, .compose)
    XCTAssertEqual(command.deployment, "work")
    XCTAssertEqual(command.args, ["text": "fix the export"])
    XCTAssertEqual(command.requestedAt, now)
    XCTAssertEqual(name, "Work")
  }

  func testAMacThatDoesNotTakeComposeIsPassedOver() throws {
    let macs = [mac("home", ago: 600, display: "Home"), mac("old", ago: 5, compose: false)]
    let (command, name) = try XCTUnwrap(sent(VoiceCompose.plan(text: "fix it", macs: macs, now: now)))
    XCTAssertEqual(command.deployment, "home")
    XCTAssertEqual(name, "Home")
  }

  func testNoMacThatTakesComposeSaysToUpdateBosun() {
    let plan = VoiceCompose.plan(text: "fix it", macs: [mac("old", compose: false)], now: now)
    XCTAssertEqual(refusal(plan), VoiceCompose.noCompose)
    XCTAssertEqual(
      VoiceCompose.noCompose,
      "Not sent: none of your Macs takes new work from the phone. Update bosun on the Mac.")
  }

  func testNoMacAtAllSaysSo() {
    XCTAssertEqual(refusal(VoiceCompose.plan(text: "fix it", macs: [], now: now)), VoiceCompose.noMacs)
  }

  func testICloudNotAnsweringIsItsOwnError() {
    XCTAssertEqual(refusal(VoiceCompose.plan(text: "fix it", macs: nil, now: now)), VoiceCompose.cloudDown)
  }

  func testTheWordsAreCheckedBeforeTheMacs() {
    XCTAssertEqual(
      refusal(VoiceCompose.plan(text: "  ", macs: nil, now: now)), "Not sent: write what bosun should do.")
    XCTAssertEqual(
      refusal(VoiceCompose.plan(text: "/clear", macs: [mac("home")], now: now)),
      "Not sent: it can't start with /.")
    let long = String(repeating: "a", count: ComposeRules.textLimit + 1)
    XCTAssertEqual(
      refusal(VoiceCompose.plan(text: long, macs: [mac("home")], now: now)),
      "Not sent: it is over 2,000 characters.")
  }

  // MARK: Face ID

  func testOnlyAConfirmSends() {
    XCTAssertEqual(VoiceCompose.next(after: .confirmed, canForeground: false), .send)
    let others: [FaceIDOutcome] = [.cancelled, .interrupted, .cannotAskHere, .unavailable, .refused]
    for outcome in others {
      for canForeground in [true, false] {
        XCTAssertNotEqual(
          VoiceCompose.next(after: outcome, canForeground: canForeground), .send, "\(outcome)")
      }
    }
  }

  func testFaceIDThatCouldNotAskTriesAgainInFrontWhenSiriCanBringTheAppThere() {
    for outcome in [FaceIDOutcome.cannotAskHere, .interrupted] {
      XCTAssertEqual(VoiceCompose.next(after: outcome, canForeground: true), .foreground)
      XCTAssertEqual(VoiceCompose.next(after: outcome, canForeground: false), .stop(VoiceCompose.openTheApp))
    }
  }

  func testACancelOrANoStopsWithoutAskingAgain() {
    XCTAssertEqual(VoiceCompose.next(after: .cancelled, canForeground: true), .stop("Not sent."))
    XCTAssertEqual(
      VoiceCompose.next(after: .refused, canForeground: true), .stop("Not sent: Face ID didn't confirm it."))
    XCTAssertEqual(
      VoiceCompose.next(after: .unavailable, canForeground: true),
      .stop("Not sent: this phone can't ask for Face ID or a passcode."))
  }

  func testTheSheetsLinesAreAsBefore() {
    XCTAssertNil(FaceIDOutcome.confirmed.sheetLine)
    XCTAssertEqual(FaceIDOutcome.cancelled.sheetLine, "")
    XCTAssertEqual(FaceIDOutcome.interrupted.sheetLine, "")
    XCTAssertEqual(FaceIDOutcome.refused.sheetLine, "Face ID didn't confirm it.")
    XCTAssertEqual(FaceIDOutcome.cannotAskHere.sheetLine, "Face ID didn't confirm it.")
    XCTAssertEqual(
      FaceIDOutcome.unavailable.sheetLine,
      "This phone can't ask for Face ID or a passcode, so it won't send the command.")
  }

  // MARK: What Siri says

  func testSiriSaysWhereItWent() {
    XCTAssertEqual(
      VoiceCompose.said(ComposeToast(mac: "Home", reply: false, waiting: false), mac: "Home"),
      "Sent to Home. bosun files it as a task.")
    XCTAssertEqual(
      VoiceCompose.said(ComposeToast(mac: "Home", reply: false, waiting: true), mac: "Home"),
      "Saved on this phone. It goes to Home when the network is back.")
    XCTAssertEqual(
      VoiceCompose.said(nil, mac: "Home"), "Sending to Home. From you in bosun shows when it lands.")
  }
}
