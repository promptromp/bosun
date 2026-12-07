// Taking a compose back (docs/design/phone-relay.md, "Compose on the phone"): its record set to `cancelled` with a
// save that fails when the Mac's claim landed first, as the relay's own claim fails when the phone's cancel did.
import CloudKit
import Foundation

extension PhoneCloud {
  /// The command's record after the attempt: `cancelled` when the cancel landed, else as the Mac left it (claimed,
  /// done); nil when the record is gone.
  static func cancelCommand(id: String) async throws -> Command? {
    guard let db else { throw CommandUnavailable(reason: AppMode.demo ? "Demo mode" : noContainer) }
    let recordID = CKRecord.ID(recordName: Command.recordName(id))
    let record: CKRecord
    do {
      record = try await db.record(for: recordID)
    } catch let ckError as CKError where ckError.code == .unknownItem {
      return nil
    }
    guard record["state"] as? String == CommandState.requested.rawValue else {
      return RecordCodec.command(record)
    }
    RecordCodec.setOutcome(record, state: .cancelled, result: "", at: Date())
    do {
      let (saved, _) = try await db.modifyRecords(
        saving: [record], deleting: [], savePolicy: .ifServerRecordUnchanged)
      guard let result = saved[recordID] else { return try await fetchCommand(id: id) }
      return RecordCodec.command(try result.get())
    } catch let ckError as CKError where ckError.code == .serverRecordChanged {
      Recorder.note("compose-cancel-lost", "the Mac claimed it first", source: Source.app)
      return try await fetchCommand(id: id)
    }
  }
}
