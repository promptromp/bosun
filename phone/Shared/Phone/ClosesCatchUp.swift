// The Macs' records as the phone reads them in the background, and the catch-up on what they closed: every background
// refresh of the card (the closes push, the new-request push, the notification service, a launch) reads them, so a
// request answered at the Mac leaves the card, Notification Center and the App Group's closed map without the app
// being opened. The decisions are the codec's (`ClosedSources`, `ClosesOutcome`); this does the reads and writes.
import CloudKit
import Foundation

/// The Mac and Closes records, one of each per Mac, in the default zone.
enum MacReads {
  /// The Macs' reports, one record per Mac name.
  static func macs(_ db: CKDatabase) async throws -> [MacRecord] {
    try await query(db, RecordType.mac).compactMap(RecordCodec.macRecord)
  }

  /// The Macs' Closes records.
  static func closes(_ db: CKDatabase) async throws -> [MacCloses] {
    try await query(db, RecordType.closes).compactMap(RecordCodec.closes)
  }

  /// One Closes record by its id, as a push names it (a query can lag behind a save); nil when it can't be read.
  static func closes(_ db: CKDatabase, id: CKRecord.ID) async -> MacCloses? {
    (try? await db.record(for: id)).flatMap(RecordCodec.closes)
  }

  private static func query(_ db: CKDatabase, _ type: String) async throws -> [CKRecord] {
    let (results, _) = try await db.records(
      matching: CKQuery(recordType: type, predicate: NSPredicate(value: true)), resultsLimit: 100)
    return results.compactMap { try? $0.1.get() }
  }
}

enum ClosesCatchUp {
  /// Reads the Macs' Mac and Closes records (and `pushed`, the Closes record a push named, by its id) within
  /// `timeout` seconds; writes the closed map whole (`ClosedSources.store`), and the missed answers, as the app's own
  /// read of the Macs does; and removes the closed requests' delivered notifications. `.notRead` where there is no
  /// container (the widget, demo mode), `.timedOut` when the reads did not finish in time (nothing written then).
  static func run(timeout: Double, pushed: CKRecord.ID? = nil) async -> ClosesOutcome {
    let container = BosunConfig.containerID
    guard !container.isEmpty else { return .notRead }
    return await withTimeout(timeout) { await read(container: container, pushed: pushed) } ?? .timedOut
  }

  private static func read(container: String, pushed: CKRecord.ID?) async -> ClosesOutcome {
    let db = CKContainer(identifier: container).privateCloudDatabase
    async let macsRead = try? MacReads.macs(db)
    async let closesRead = try? MacReads.closes(db)
    async let pushedRead = fetchPushed(db, pushed)
    let (macs, queried, one) = await (macsRead, closesRead, pushedRead)
    guard macs != nil || queried != nil || one != nil else {
      return ClosesOutcome(macsRead: false, closesRead: false, records: 0, closed: 0, added: 0)
    }
    let records = ClosedSources.newest((queried ?? []) + [one].compactMap { $0 })
    let before = ClosedAsksStore.load()
    let after =
      macs.map { ClosedSources.store(macs: $0, closes: records) }
      ?? ClosedSources.adding(closes: records, to: before)
    ClosedAsksStore.save(after)
    if let macs {
      MissedAsksStore.save(MacRows.missedMap(macs))
      SettledAsksStore.save(MacRows.settledMap(macs))
    }
    await DeliveredNotifications.remove(askIds: ClosedSources.askIds(after))
    return ClosesOutcome(
      macsRead: macs != nil, closesRead: queried != nil || one != nil, records: records.count,
      closed: after.count, added: ClosedSources.added(before: before, after: after))
  }

  private static func fetchPushed(_ db: CKDatabase, _ id: CKRecord.ID?) async -> MacCloses? {
    guard let id else { return nil }
    return await MacReads.closes(db, id: id)
  }
}
