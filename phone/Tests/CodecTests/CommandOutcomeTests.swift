import CloudKit
import XCTest

@testable import BosunCodec

final class CommandOutcomeTests: XCTestCase {
  private let reason = "this Mac's relay doesn't know this command"
  private let finished = Date(timeIntervalSince1970: 1_796_380_000)

  /// A requested Command record whose action this build doesn't know, as a newer phone writes it.
  private func unknownActionRecord() -> CKRecord {
    let record = RecordCodec.record(
      Command(
        commandId: "1796379000-a1b2c3", deployment: "acme-laptop", action: .refresh, args: [:],
        requestedAt: finished.addingTimeInterval(-1_000)))
    record["action"] = "rotate-keys"
    return record
  }

  func testTheRecordOfAnUnknownActionIsUnreadable() {
    XCTAssertNil(RecordCodec.command(unknownActionRecord()))
  }

  func testSetOutcomeFailsAnUnreadableRecordOnItsOwnFields() {
    let record = unknownActionRecord()
    RecordCodec.setOutcome(record, state: .failed, result: reason, at: finished)
    XCTAssertEqual(record["state"] as? String, "failed")
    XCTAssertEqual(record["result"] as? String, reason)
    XCTAssertEqual(record["finishedAt"] as? Date, finished)
    // The rest of the record is untouched.
    XCTAssertEqual(record["action"] as? String, "rotate-keys")
    XCTAssertEqual(record["commandId"] as? String, "1796379000-a1b2c3")
    XCTAssertEqual(record["deployment"] as? String, "acme-laptop")
  }

  func testSetOutcomeOnAReadableRecordReadsBackAsTheCommandFinished() throws {
    let record = RecordCodec.record(
      Command(
        commandId: "1796379000-d4e5f6", deployment: "acme-laptop", action: .refresh, args: [:],
        requestedAt: finished.addingTimeInterval(-1_000)))
    RecordCodec.setOutcome(record, state: .done, result: "ok", at: finished)
    let command = try XCTUnwrap(RecordCodec.command(record))
    XCTAssertEqual(command.state, .done)
    XCTAssertEqual(command.result, "ok")
    XCTAssertEqual(command.finishedAt, finished)
  }
}
