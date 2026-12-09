// The relay's record store over the private database: the engine's `RecordStore`, in iCloud. Every call runs
// under a quality of service (user-initiated, the sweep utility), a 30 s request timeout and a 60 s bound on the
// whole call (`CloudOps.configuration`), and every CloudKit error leaves as a `StoreError`. The sweep is in
// CloudStore+Sweep.swift. No test reaches it (nothing may touch iCloud); the mapping it relies on,
// `StoreError.from(code:retryAfter:)`, is the codec's and tested there.
import CloudKit
import Foundation
import Synchronization

final class CloudStore: RecordStore {
  /// Answers are asked about this many ask ids at a time.
  static let answerBatch = 100

  let database: CKDatabase
  private let asksZoneReady = Mutex(false)
  /// The records of the commands last read, by record name: a claim saves the record it read, and fails when
  /// another poller changed it since. Replaced by each read.
  private let commandRecords = Mutex<[String: CKRecord]>([:])

  init(database: CKDatabase) {
    self.database = database
  }

  /// Runs `body` on the database under `quality`. A `StoreError` it throws passes through; any other error is
  /// mapped.
  func perform<T: Sendable>(
    _ quality: QualityOfService, _ body: @Sendable (CKDatabase) async throws -> T
  ) async throws(StoreError) -> T {
    do {
      return try await database.configuredWith(configuration: CloudOps.configuration(quality), body: body)
    } catch {
      // The Asks zone was deleted (a reset, or the owner): make it again before the next ask.
      if let code = StoreError.cloudCode(error), CloudErrorCode.zoneGone(code) {
        asksZoneReady.withLock { $0 = false }
      }
      throw StoreError.from(error)
    }
  }

  // MARK: Asks

  func saveNewAsk(_ ask: Ask) async throws(StoreError) {
    try Self.nameable(ask.askId)
    try await ensureAsksZone()
    let record = RecordCodec.record(ask, zone: AsksZone.id)
    try await perform(.userInitiated) { database in
      guard try await CloudOps.saveIfUnchanged(database, record) != nil else { throw StoreError.exists }
    }
  }

  private func ensureAsksZone() async throws(StoreError) {
    if asksZoneReady.withLock({ $0 }) { return }
    try await perform(.userInitiated) { database in try await AsksZone.ensure(database) }
    asksZoneReady.withLock { $0 = true }
  }

  // MARK: The Mac record

  func saveMac(deployment: String, status: Data, at: Date) async throws(StoreError) {
    guard RecordName.validMac(deployment) else { throw StoreError.other("an id that can't name a record") }
    guard let json = String(bytes: status, encoding: .utf8) else {
      throw StoreError.other("the Mac status is not UTF-8 text")
    }
    let record = RecordCodec.record(deployment: deployment, reportedAt: at, statusJSON: json)
    try await perform(.userInitiated) { database in
      _ = try await CloudOps.save(database, record, policy: .allKeys)
    }
  }

  /// Saved whole over the one there, as the Mac record is. Its name is checked here, since the engine checks only
  /// `mac-<id>` (an id of at most 40 characters, as bosun's are, always fits).
  func saveCloses(_ closes: MacCloses) async throws(StoreError) {
    try Self.nameable(MacCloses.recordName(closes.deployment))
    let record = RecordCodec.record(closes)
    try await perform(.userInitiated) { database in
      _ = try await CloudOps.save(database, record, policy: .allKeys)
    }
  }

  // MARK: Answers

  func answers(askIds: [String]) async throws(StoreError) -> [SeenAnswer] {
    var seen: [SeenAnswer] = []
    for batch in askIds.chunked(by: Self.answerBatch) {
      let records = try await perform(.userInitiated) { database in
        try await CloudOps.records(database, RecordType.answer, NSPredicate(format: "askId IN %@", batch))
      }
      seen += records.compactMap(Self.seenAnswer)
    }
    return seen
  }

  private static func seenAnswer(_ record: CKRecord) -> SeenAnswer? {
    guard let answer = RecordCodec.answer(record) else { return nil }
    // iCloud's creation date decides which Answer wins; a fetched record always has one.
    return SeenAnswer(
      recordName: record.recordID.recordName, answer: answer, createdAt: record.creationDate ?? answer.at)
  }

  // MARK: Commands

  func requestedCommands(deployment: String) async throws(StoreError) -> [(Command, createdAt: Date)] {
    let records = try await perform(.userInitiated) { database in
      try await CloudOps.requestedCommandRecords(database, deployment: deployment)
    }
    var read: [String: CKRecord] = [:]
    var found: [(Command, createdAt: Date)] = []
    var unreadable: [CKRecord] = []
    for record in records {
      guard let command = RecordCodec.command(record) else {
        unreadable.append(record)
        continue
      }
      read[record.recordID.recordName] = record
      // A fetched record always has a creation date; `now` is the safe stand-in (a command is never expired by it).
      found.append((command, createdAt: record.creationDate ?? Date()))
    }
    commandRecords.withLock { $0 = read }
    for record in unreadable { await failUnreadable(record) }
    return found
  }

  /// What the phone shows after "Failed: " for a command this build can't read (a newer phone's action).
  static let unreadableResult = "this Mac's relay doesn't know this command"

  /// Finishes a `requested` command that doesn't decode, so the phone doesn't show it pending for ever. A
  /// record another poller changed is left alone, and a failed save is dropped: the next read sees it again.
  private func failUnreadable(_ record: CKRecord) async {
    RecordCodec.setOutcome(record, state: .failed, result: Self.unreadableResult, at: Date())
    _ = try? await perform(.userInitiated) { database in try await CloudOps.saveIfUnchanged(database, record)
    }
  }

  /// false: another poller took the command, or it is gone. A claim that throws may still have landed, so the kept
  /// record is dropped and the finish that follows reads the server's copy.
  func claim(_ command: Command) async throws(StoreError) -> Bool {
    let name = Command.recordName(command.commandId)
    let claimed: CKRecord?
    do {
      claimed = try await perform(.userInitiated) { database in
        guard let record = try await self.record(named: name, database),
          record["state"] as? String == CommandState.requested.rawValue
        else { return nil as CKRecord? }
        record["state"] = CommandState.running.rawValue
        return try await CloudOps.saveIfUnchanged(database, record)
      }
    } catch {
      commandRecords.withLock { $0[name] = nil }
      throw error
    }
    commandRecords.withLock { $0[name] = claimed }
    return claimed != nil
  }

  /// A record that is gone has nothing left to finish, so that counts as finished. The kept record is dropped
  /// whatever happens, so a retry reads the server's copy rather than saving a stale one again.
  /// A command that carried photos (its args' `photos`, which the claim's state entry keeps) has them taken out of
  /// iCloud in the same save; any other is saved without naming the field.
  func finish(_ command: Command) async throws(StoreError) {
    let name = Command.recordName(command.commandId)
    defer { commandRecords.withLock { $0[name] = nil } }
    try await perform(.userInitiated) { database in
      guard let record = try await self.record(named: name, database) else { return }
      do {
        try await CloudOps.finish(
          database, record, state: command.state, result: command.result, at: command.finishedAt ?? Date(),
          clearPhotos: command.args["photos"] != nil)
      } catch let ckError as CKError where ckError.code == .serverRecordChanged {
        throw StoreError.changed
      }
    }
  }

  /// The record the last read or claim kept, or the server's without its photos; nil when there is none.
  private func record(named name: String, _ database: CKDatabase) async throws -> CKRecord? {
    if let kept = commandRecords.withLock({ $0[name] }) { return kept }
    try Self.nameable(name)
    return try await CloudOps.record(database, named: name, keys: RecordCodec.commandKeys)
  }

  /// Downloads only the claimed command's photos (CloudKit puts each asset in a file of its own) and places each,
  /// checked, in `folder`. A photo that is missing, too big or not a JPEG fails the whole command.
  func fetchPhotos(_ command: Command, into folder: URL) async throws(StoreError) -> Int {
    let name = Command.recordName(command.commandId)
    try Self.nameable(name)
    return try await perform(.userInitiated) { database in
      let keys = [RecordCodec.photosKey]
      guard let record = try await CloudOps.record(database, named: name, keys: keys) else { return 0 }
      let assets = (record[RecordCodec.photosKey] as? [CKAsset]) ?? []
      for (index, asset) in assets.enumerated() {
        guard let url = asset.fileURL else { throw StoreError.other("a photo didn't download") }
        do {
          try FolderPhotoInbox.place(url, in: folder, number: index + 1)
        } catch let problem as PhotoProblem {
          throw StoreError.other(problem.reason)
        }
      }
      return assets.count
    }
  }

  /// Fails closed before `CKRecord.ID` is made, which raises an uncaught exception for some names (RecordName.swift).
  /// The engine checks first; this is the store's own guard.
  private static func nameable(_ name: String) throws(StoreError) {
    guard RecordName.valid(name) else { throw StoreError.other("an id that can't name a record") }
  }

  // MARK: Events

  func saveEvent(_ event: Event) async throws(StoreError) {
    let record = RecordCodec.record(event)
    try await perform(.userInitiated) { database in _ = try await database.save(record) }
  }
}

extension StoreError {
  /// A CloudKit error as the engine reads it; a `StoreError` passes through. A partial failure is its first
  /// record's error (one that only says the batch failed because of another comes last). The `.other` text
  /// never holds a record's contents or ids.
  static func from(_ error: Error) -> StoreError {
    if let store = error as? StoreError { return store }
    guard let ckError = error as? CKError else { return .other("not a CloudKit error: \(type(of: error))") }
    if ckError.code == .partialFailure, let inner = firstRecordError(ckError) { return from(inner) }
    return from(code: ckError.code.rawValue, retryAfter: ckError.retryAfterSeconds)
  }

  /// The CloudKit code `from` reads, a partial failure's first record error's; nil for any other error.
  static func cloudCode(_ error: Error) -> Int? {
    guard let ckError = error as? CKError else { return nil }
    if ckError.code == .partialFailure, let inner = firstRecordError(ckError) { return cloudCode(inner) }
    return ckError.code.rawValue
  }

  private static func firstRecordError(_ error: CKError) -> Error? {
    let errors = (error.partialErrorsByItemID ?? [:]).values.map { $0 as Error }
    return errors.first { ($0 as? CKError)?.code != .batchRequestFailed } ?? errors.first
  }
}
