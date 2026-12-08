// The relay's housekeeping in iCloud: the records older than the cutoff, deleted a batch at a time. Never an Ask.
import CloudKit
import Foundation

private typealias RecordID = CKRecord.ID

extension CloudStore {
  /// The most records one delete request holds.
  static let deleteBatch = 200
  /// The states of a command that is over.
  private static let finishedStates = [CommandState.done, .failed, .expired, .cancelled].map(\.rawValue)

  /// Deletes at most `limit` Answers and Events (by `at`) and finished Commands (by `requestedAt`) older than
  /// `cutoff`, in that order, and returns how many went.
  func sweep(olderThan cutoff: Date, limit: Int) async throws(StoreError) -> Int {
    var deleted = 0
    for type in [RecordType.answer, RecordType.event, RecordType.command] where deleted < limit {
      let ids = try await oldIDs(type, cutoff, limit - deleted)
      deleted += try await delete(ids)
    }
    return deleted
  }

  private func oldIDs(_ type: String, _ cutoff: Date, _ limit: Int) async throws(StoreError) -> [RecordID] {
    if type == RecordType.command { return try await oldCommands(cutoff, limit) }
    return try await perform(.utility) { database in
      let predicate = NSPredicate(format: "at < %@", cutoff as NSDate)
      return try await CloudOps.records(database, type, predicate, limit: limit).map(\.recordID)
    }
  }

  /// `requestedAt` is sortable but not queryable: the finished commands come oldest first and the ones older
  /// than the cutoff are the start of that list.
  private func oldCommands(_ cutoff: Date, _ limit: Int) async throws(StoreError) -> [RecordID] {
    try await perform(.utility) { database in
      let predicate = NSPredicate(format: "state IN %@", Self.finishedStates)
      let finished = try await CloudOps.records(
        database, RecordType.command, predicate, sortKey: "requestedAt", ascending: true, limit: limit,
        keys: ["requestedAt"])
      return finished.filter { ($0["requestedAt"] as? Date).map { $0 < cutoff } ?? false }.map(\.recordID)
    }
  }

  /// One delete request per batch; a record already gone doesn't count and doesn't fail the sweep.
  private func delete(_ ids: [RecordID]) async throws(StoreError) -> Int {
    var deleted = 0
    for batch in ids.chunked(by: Self.deleteBatch) {
      deleted += try await perform(.utility) { database in
        let (_, results) = try await database.modifyRecords(saving: [], deleting: batch, atomically: false)
        return try Self.deletedCount(results)
      }
    }
    return deleted
  }

  private static func deletedCount(_ results: [CKRecord.ID: Result<Void, Error>]) throws -> Int {
    var count = 0
    for result in results.values {
      switch result {
      case .success: count += 1
      case .failure(let error): if (error as? CKError)?.code != .unknownItem { throw error }
      }
    }
    return count
  }
}
