import XCTest

@testable import BosunCodec

final class RelayReportTests: XCTestCase {
  private func sampleObject() throws -> [String: Any] {
    let url = try XCTUnwrap(Bundle.module.url(forResource: "Fixtures/phone-report", withExtension: "json"))
    let data = try Data(contentsOf: url)
    return try XCTUnwrap(try JSONSerialization.jsonObject(with: data) as? [String: Any])
  }

  private func decode(_ object: [String: Any]) throws -> RelayReport {
    try RelayReport.decode(JSONSerialization.data(withJSONObject: object))
  }

  private func ask(_ overrides: [String: Any] = [:]) throws -> ReportAsk {
    var object = try sampleObject()
    var asks = try XCTUnwrap(object["asks"] as? [[String: Any]])
    asks[0].merge(overrides) { _, new in new }
    object["asks"] = asks
    return try XCTUnwrap(decode(object).asks.first)
  }

  func testSampleDecodes() throws {
    let url = try XCTUnwrap(Bundle.module.url(forResource: "Fixtures/phone-report", withExtension: "json"))
    let report = try RelayReport.decode(Data(contentsOf: url))
    XCTAssertEqual(report.contract, 1)
    XCTAssertEqual(report.asks.count, 3)
    XCTAssertEqual(report.watch.count, 1)
    XCTAssertEqual(report.mac.name, "acme-laptop")
    XCTAssertEqual(report.asks.map(\.kind), [.permission, .question, .dialog])
    XCTAssertEqual([report.asks[0].yes, report.asks[0].no], ["Yes", "No"])
    XCTAssertEqual(report.asks[2].held, true)
    XCTAssertEqual(report.asks[0].since, ISO.parse("2026-12-04T09:15:00Z"))
    let status = try JSONSerialization.jsonObject(with: report.mac.status) as? [String: Any]
    XCTAssertEqual(status?["bosunVersion"] as? String, "2026.12.1")
  }

  func testUnknownFieldsAndHigherContractAreRead() throws {
    var object = try sampleObject()
    object["contract"] = 2
    object["future"] = ["x": 1]
    var mac = try XCTUnwrap(object["mac"] as? [String: Any])
    mac["future"] = true
    object["mac"] = mac
    var asks = try XCTUnwrap(object["asks"] as? [[String: Any]])
    asks[0]["future"] = "later"
    object["asks"] = asks
    let report = try decode(object)
    XCTAssertEqual(report.contract, 2)
    XCTAssertEqual(report.asks.count, 3)
  }

  func testHeldUntil() throws {
    let since = try XCTUnwrap(ISO.parse("2026-12-04T09:15:00Z"))
    let given = try ask(["held": true, "heldUntil": "2026-12-04T09:17:00Z"])
    XCTAssertEqual(given.heldUntil, ISO.parse("2026-12-04T09:17:00Z"))
    XCTAssertNil(try ask(["held": true, "heldUntil": NSNull()]).heldUntil, "null: a hold with no cap")
    XCTAssertNil(try ask(["held": true, "heldUntil": "soon"]).heldUntil)
    XCTAssertNil(try ask(["held": false, "heldUntil": "2026-12-04T09:17:00Z"]).heldUntil)
    var old = try sampleObject()
    var asks = try XCTUnwrap(old["asks"] as? [[String: Any]])
    asks[0]["held"] = true
    asks[0].removeValue(forKey: "heldUntil")
    old["asks"] = asks
    let legacy = try XCTUnwrap(decode(old).asks.first)
    XCTAssertEqual(
      legacy.heldUntil, since.addingTimeInterval(120), "a bosun from before heldUntil capped at 2 min")
  }

  func testUnknownKindIsADialog() throws {
    XCTAssertEqual(try ask(["kind": "telepathy"]).kind, .dialog)
  }

  /// bosun's proposal asks (Fixtures/phone-report-proposal.json, from tools/contract_samples.py) decode beside the
  /// window asks; what the relay makes of them is ProposalAskTests'.
  func testTheProposalSampleDecodes() throws {
    let url = try XCTUnwrap(
      Bundle.module.url(forResource: "Fixtures/phone-report-proposal", withExtension: "json"))
    let report = try RelayReport.decode(Data(contentsOf: url))
    XCTAssertEqual(report.asks.count, 6)
    XCTAssertEqual(report.asks.filter { $0.id.hasPrefix("proposal:") }.count, 3)
  }

  /// A decision (Fixtures/phone-report-decision.json, from tools/contract_samples.py) is a question with its
  /// options as buttons, no recommendation and my own words: a choice this build already shows, answered with
  /// `bosun phone answer <decision id> --choice <label>` like a window's question.
  func testTheDecisionSampleIsAChoiceWithItsButtons() throws {
    let url = try XCTUnwrap(
      Bundle.module.url(forResource: "Fixtures/phone-report-decision", withExtension: "json"))
    let report = try RelayReport.decode(Data(contentsOf: url))
    let decision = try XCTUnwrap(report.asks.first)
    XCTAssertTrue(decision.id.hasPrefix("decision:"))
    XCTAssertTrue(decision.takesText)
    let record = decision.record(deployment: "acme-laptop")
    XCTAssertEqual(record.category, AskCategory.choiceNoRecommendation)
    XCTAssertEqual(record.options, ["6a: per line, then total", "6b: total first, round once"])
    XCTAssertNil(record.recommended)
    XCTAssertEqual(record.window, "orchestrator")
  }

  /// An approved step that waits for the Mac to be unlocked (Fixtures/phone-report-unlock.json, from
  /// tools/contract_samples.py) is a dialog, which every build shows as one to answer at the Mac.
  func testTheUnlockSampleIsADialogForTheMac() throws {
    let url = try XCTUnwrap(
      Bundle.module.url(forResource: "Fixtures/phone-report-unlock", withExtension: "json"))
    let report = try RelayReport.decode(Data(contentsOf: url))
    XCTAssertEqual(report.asks.count, 1)
    let unlock = try XCTUnwrap(report.asks.first)
    XCTAssertTrue(unlock.id.hasPrefix("unlock:"))
    XCTAssertFalse(unlock.takesText)
    let record = unlock.record(deployment: "acme-laptop")
    XCTAssertEqual(record.category, AskCategory.atMac)
    XCTAssertEqual(record.options, [])
    XCTAssertEqual(record.askId, unlock.id)
    XCTAssertEqual(record.title, "Unlock the Mac: TestFlight build 38")
  }

  /// An approval typed in a window that waited for nothing (Fixtures/phone-report-notice.json) is a dialog too: a
  /// card that says so, sent at once, with nothing to answer.
  func testTheNoticeSampleIsADialogSentAtOnce() throws {
    let url = try XCTUnwrap(
      Bundle.module.url(forResource: "Fixtures/phone-report-notice", withExtension: "json"))
    let report = try RelayReport.decode(Data(contentsOf: url))
    XCTAssertEqual(report.asks.count, 1)
    let notice = try XCTUnwrap(report.asks.first)
    XCTAssertTrue(notice.id.hasPrefix("notice:"))
    XCTAssertFalse(notice.held)
    XCTAssertFalse(notice.takesText)
    let record = notice.record(deployment: "acme-laptop")
    XCTAssertEqual(record.category, AskCategory.atMac)
    XCTAssertEqual(record.options, [])
    XCTAssertEqual(record.title, "Approval in the wrong window")
    XCTAssertEqual(
      record.effect,
      "It approved nothing. 9 items still wait: answer them here or in the orchestrator.")
  }

  func testDialogRecordHasNoButtons() throws {
    let dialog = try ask(
      ["kind": "dialog", "options": ["A", "B"], "category": "ASK_CHOICE", "recommended": 1])
    let record = dialog.record(deployment: "acme-laptop")
    XCTAssertEqual(record.category, AskCategory.atMac)
    XCTAssertEqual(record.options, [])
    XCTAssertNil(record.recommended)
  }

  func testPermissionRecord() throws {
    let report = try RelayReport.decode(
      JSONSerialization.data(withJSONObject: try sampleObject()))
    let permission = report.asks[0]
    let record = permission.record(deployment: "acme-laptop")
    XCTAssertEqual(record.category, "ASK_DECIDE_AUTH")
    XCTAssertEqual(record.variant, .timeSensitive)
    XCTAssertEqual(record.askId, permission.id)
    XCTAssertEqual(record.sentAt, permission.since)
    XCTAssertEqual(record.deployment, "acme-laptop")
    XCTAssertEqual(record.window, "acme-api")
  }

  func testQuestionRecordKeepsOptionsAndRecommendation() throws {
    let report = try decode(try sampleObject())
    let record = report.asks[1].record(deployment: "acme-laptop")
    XCTAssertEqual(record.options, ["CSV", "JSON", "Parquet"])
    XCTAssertEqual(record.recommended, 2)
    XCTAssertEqual(record.category, AskCategory.choice)
  }

  func testEffectIsCleaned() throws {
    let long = String(repeating: "x", count: 400)
    let cut = try ask(["effect": long])
    XCTAssertEqual(cut.effect, Effect.clean(long))
    XCTAssertEqual(cut.record(deployment: "d").effect.count, Effect.maxLength)
  }

  func testPatchedKeepsUnknownFields() throws {
    let status = Data(#"{"version":1,"future":{"x":1}}"#.utf8)
    let patched = try MacStatusPatch.patched(status, closed: ["a"], missed: ["b": "gone"])
    let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: patched) as? [String: Any])
    XCTAssertEqual(object["closed"] as? [String], ["a"])
    XCTAssertEqual(object["missed"] as? [String: String], ["b": "gone"])
    XCTAssertEqual((object["future"] as? [String: Int])?["x"], 1)
    XCTAssertEqual(object["version"] as? Int, 1)
  }

  func testAMissingStatusIsAnError() throws {
    var object = try sampleObject()
    object["mac"] = ["name": "acme-laptop"]
    XCTAssertThrowsError(try decode(object))
  }

  // MARK: The Mac's id

  private func decode(editingMac edit: (inout [String: Any]) -> Void) throws -> RelayReport {
    var root = try sampleObject()
    var mac = try XCTUnwrap(root["mac"] as? [String: Any])
    edit(&mac)
    root["mac"] = mac
    return try decode(root)
  }

  func testMacIdIsTheDeploymentWhateverTheName() throws {
    let report = try decode(editingMac: {
      $0["id"] = " acme|laptop "
      $0["name"] = "Acme laptop"
    })
    XCTAssertEqual(report.mac.id, " acme|laptop ")
    XCTAssertEqual(report.mac.name, "Acme laptop")
    XCTAssertEqual(report.mac.deployment, "acme/laptop", "the id, cleaned as the phone cleans it")
  }

  func testMacWithoutIdUsesTheName() throws {
    let report = try decode(editingMac: {
      $0["id"] = nil
      $0["name"] = "Acme  laptop "
    })
    XCTAssertNil(report.mac.id)
    XCTAssertEqual(report.mac.deployment, "Acme  laptop")
  }

  func testBlankOrUnreadableIdUsesTheName() throws {
    for id: Any in ["  ", 7, NSNull()] {
      let report = try decode(editingMac: {
        $0["id"] = id
        $0["name"] = "acme-laptop"
      })
      XCTAssertEqual(report.mac.deployment, "acme-laptop", "id \(id)")
    }
  }

  /// The contract sample's `mac.status` is what the phone reads: bosun builds its report to this shape.
  func testSampleStatusIsWhatThePhoneReads() throws {
    let report = try decode(sampleObject())
    let status = MacStatus.decode(try XCTUnwrap(String(bytes: report.mac.status, encoding: .utf8)))
    XCTAssertEqual(status.version, 1)
    XCTAssertEqual(status.bosunVersion, "2026.12.1")
    XCTAssertEqual(status.name, "Acme laptop")
    XCTAssertEqual(status.windows, ["orchestrator", "acme-api", "acme-docs", "acme-web"])
    XCTAssertEqual(status.running, true)
    XCTAssertEqual(status.schedule?.days, "MTWRF")
    XCTAssertEqual(status.agents.map(\.agent), ["claude"])
    XCTAssertEqual(
      status.activity.map(\.window), ["orchestrator", "acme-api", "acme-docs", "acme-web", "acme-tools"])
    XCTAssertEqual(status.activity.map(\.state), [.waiting, .waiting, .waiting, .working, .exited])
    XCTAssertEqual(status.activity[3].doing, "Running the invoice-exporter tests")
    XCTAssertEqual(status.activity.last?.doing, "agent exited 10:12 (status 0)")
    XCTAssertEqual(status.closed, [])
  }

  func testSampleCarriesIdAndStatusName() throws {
    let report = try decode(sampleObject())
    XCTAssertEqual(report.mac.id, "acme-laptop")
    let status = try XCTUnwrap(String(bytes: report.mac.status, encoding: .utf8))
    XCTAssertEqual(MacStatus.decode(status).name, "Acme laptop")
  }
}
