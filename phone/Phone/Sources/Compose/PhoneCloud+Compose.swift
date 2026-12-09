// Taking a compose back (docs/design/phone-relay.md, "Compose on the phone"): its record set to `cancelled` with a
// save that fails when the Mac's claim landed first, as the relay's own claim fails when the phone's cancel did. A
// compose with photos that its Mac never took within the day is ended the same way, `expired`, so that its photos
// leave iCloud even if that Mac never comes back (docs/design/phone-composer.md, "Photos").
import CloudKit
import Foundation

extension PhoneCloud {
  /// The command's record after the attempt: `cancelled` when the cancel landed, else as the Mac left it (claimed,
  /// done); nil when the record is gone.
  static func cancelCommand(id: String) async throws -> Command? {
    try await endWaiting(id: id, state: .cancelled, result: "")
  }

  /// A compose with photos past its day, still `requested`: set `expired` as the relay would, its photos taken out.
  static func expireCommand(id: String) async throws -> Command? {
    try await endWaiting(id: id, state: .expired, result: CommandRules.expiredResult(.compose))
  }

  /// Ends a command still `requested` with `state`; a compose's photos leave iCloud in the same save.
  private static func endWaiting(id: String, state: CommandState, result: String) async throws -> Command? {
    guard let db else { throw CommandUnavailable(reason: AppMode.demo ? "Demo mode" : noContainer) }
    guard let record = try await commandRecord(id: id) else { return nil }
    guard record["state"] as? String == CommandState.requested.rawValue else {
      return RecordCodec.command(record)
    }
    let photos = RecordCodec.command(record).map { PhotoRules.count($0.args) > 0 } ?? false
    RecordCodec.setOutcome(record, state: state, result: result, at: Date())
    if photos { RecordCodec.clearPhotos(record) }
    do {
      let (saved, _) = try await db.modifyRecords(
        saving: [record], deleting: [], savePolicy: .ifServerRecordUnchanged)
      guard let outcome = saved[record.recordID] else { return try await fetchCommand(id: id) }
      return RecordCodec.command(try outcome.get())
    } catch let ckError as CKError where ckError.code == .serverRecordChanged {
      Recorder.note("compose-\(state.rawValue)-lost", "the Mac claimed it first", source: Source.app)
      return try await fetchCommand(id: id)
    }
  }
}
