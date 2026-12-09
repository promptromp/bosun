// The CloudKit calls that the stand-in's commands (MacStandIn.swift, main.swift) and the relay's store
// (CloudStore.swift) share, each defined once. They take the database, so a caller can hand in one configured
// with a quality of service (`CKDatabase.configuredWith`).
import CloudKit
import Foundation

enum CloudOps {
  /// The most seconds one request may take (`timeoutIntervalForRequest`).
  static let requestTimeout: TimeInterval = 30
  /// The most seconds a whole call may take, retries included (`timeoutIntervalForResource`, 7 days by default), so
  /// that a call that waits for the network can't freeze the relay's tick.
  static let resourceTimeout: TimeInterval = 60

  /// What every store call runs under: the quality of service it asks for, and both timeouts.
  static func configuration(_ quality: QualityOfService) -> CKOperation.Configuration {
    let configuration = CKOperation.Configuration()
    configuration.qualityOfService = quality
    configuration.timeoutIntervalForRequest = requestTimeout
    configuration.timeoutIntervalForResource = resourceTimeout
    return configuration
  }

  /// The records of `type` matching `predicate` in the default zone, following cursors; a record that fails to
  /// read is left out. `limit`: at most that many, and no more pages than needed for them. `keys`: only those
  /// fields (a Command's read never downloads its photos).
  static func records(
    _ database: CKDatabase, _ type: String, _ predicate: NSPredicate, sortKey: String? = nil,
    ascending: Bool = true, limit: Int? = nil, keys: [String]? = nil
  ) async throws -> [CKRecord] {
    let ckQuery = CKQuery(recordType: type, predicate: predicate)
    if let sortKey { ckQuery.sortDescriptors = [NSSortDescriptor(key: sortKey, ascending: ascending)] }
    let pageSize = limit ?? CKQueryOperation.maximumResults
    var found: [CKRecord] = []
    var (results, cursor) = try await database.records(
      matching: ckQuery, desiredKeys: keys, resultsLimit: pageSize)
    found += results.compactMap { try? $0.1.get() }
    while let pageCursor = cursor, limit.map({ found.count < $0 }) ?? true {
      (results, cursor) = try await database.records(
        continuingMatchFrom: pageCursor, desiredKeys: keys, resultsLimit: pageSize)
      found += results.compactMap { try? $0.1.get() }
    }
    return limit.map { Array(found.prefix($0)) } ?? found
  }

  /// A deployment's commands still `requested`, oldest request first.
  static func requestedCommandRecords(_ database: CKDatabase, deployment: String) async throws -> [CKRecord] {
    let predicate = NSPredicate(
      format: "deployment == %@ AND state == %@", deployment, CommandState.requested.rawValue)
    return try await records(
      database, RecordType.command, predicate, sortKey: "requestedAt", ascending: true,
      keys: RecordCodec.commandKeys)
  }

  /// One record by name with only the fields `keys` names; nil when it is gone.
  static func record(_ database: CKDatabase, named name: String, keys: [String]) async throws -> CKRecord? {
    let id = CKRecord.ID(recordName: name)
    guard let result = try await database.records(for: [id], desiredKeys: keys)[id] else { return nil }
    do {
      return try result.get()
    } catch let ckError as CKError where ckError.code == .unknownItem {
      return nil
    }
  }

  /// Saves one record and returns the server's copy. The call throws only for the whole request; the record's
  /// own failure is in its result.
  static func save(
    _ database: CKDatabase, _ record: CKRecord, policy: CKModifyRecordsOperation.RecordSavePolicy
  ) async throws -> CKRecord {
    let (saved, _) = try await database.modifyRecords(saving: [record], deleting: [], savePolicy: policy)
    guard let result = saved[record.recordID] else { throw StoreError.other("no result for the record") }
    return try result.get()
  }

  /// Saves `record` only if the server's copy is the one fetched. nil: another poller changed it, or the record
  /// is already there for a new one.
  static func saveIfUnchanged(_ database: CKDatabase, _ record: CKRecord) async throws -> CKRecord? {
    do {
      return try await save(database, record, policy: .ifServerRecordUnchanged)
    } catch let ckError as CKError where ckError.code == .serverRecordChanged {
      return nil
    }
  }

  /// Sets a command's outcome on its record and saves it (fails if the record changed since it was read); with
  /// `clearPhotos`, the same save takes its photos out of iCloud.
  static func finish(
    _ database: CKDatabase, _ record: CKRecord, state: CommandState, result: String, at finishedAt: Date,
    clearPhotos: Bool = false
  ) async throws {
    RecordCodec.setOutcome(record, state: state, result: result, at: finishedAt)
    if clearPhotos { RecordCodec.clearPhotos(record) }
    _ = try await database.save(record)
  }
}

extension Array {
  /// Consecutive pieces of at most `size` elements.
  func chunked(by size: Int) -> [[Element]] {
    let step = Swift.max(size, 1)
    return stride(from: 0, to: count, by: step).map { Array(self[$0..<Swift.min($0 + step, count)]) }
  }
}
