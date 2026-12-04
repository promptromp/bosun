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
    XCTAssertEqual(status?["bosun"] as? String, "2026.12.1")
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

  func testUnknownKindIsADialog() throws {
    XCTAssertEqual(try ask(["kind": "telepathy"]).kind, .dialog)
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

  func testWithClosedKeepsUnknownFields() throws {
    let status = Data(#"{"version":1,"future":{"x":1}}"#.utf8)
    let patched = try MacStatusPatch.withClosed(status, closed: ["a"])
    let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: patched) as? [String: Any])
    XCTAssertEqual(object["closed"] as? [String], ["a"])
    XCTAssertEqual((object["future"] as? [String: Int])?["x"], 1)
    XCTAssertEqual(object["version"] as? Int, 1)
  }

  func testAMissingStatusIsAnError() throws {
    var object = try sampleObject()
    object["mac"] = ["name": "acme-laptop"]
    XCTAssertThrowsError(try decode(object))
  }
}
