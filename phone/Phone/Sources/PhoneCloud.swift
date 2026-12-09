import CloudKit
import Foundation

enum CKNotificationBridge {
  static func queryRecordName(_ userInfo: [AnyHashable: Any]) -> String? {
    guard
      let notification = CKNotification(fromRemoteNotificationDictionary: userInfo) as? CKQueryNotification
    else {
      return nil
    }
    return notification.recordID?.recordName
  }
}

/// The app's CloudKit calls: subscriptions, the Asks zone and reading Asks.
enum PhoneCloud {
  static let noContainer = "no iCloud container (demo)"

  /// nil without a container ID (demo mode, or a build without one): building a
  /// CKContainer then traps, so every call below goes through this.
  static var db: CKDatabase? {
    BosunConfig.containerID.isEmpty
      ? nil : CKContainer(identifier: BosunConfig.containerID).privateCloudDatabase
  }

  static func accountStatus() async -> String {
    guard !BosunConfig.containerID.isEmpty else { return noContainer }
    do {
      switch try await CKContainer(identifier: BosunConfig.containerID).accountStatus() {
      case .available: return "available"
      case .noAccount: return "noAccount"
      case .restricted: return "restricted"
      case .couldNotDetermine: return "couldNotDetermine"
      case .temporarilyUnavailable: return "temporarilyUnavailable"
      @unknown default: return "unknown"
      }
    } catch {
      return "error: \(error.localizedDescription)"
    }
  }

  /// Whether the subscription of `kind` exists on the server: "yes", "no" or the error.
  static func registered(_ kind: SubscriptionKind) async -> String {
    guard let db else { return noContainer }
    do {
      _ = try await db.subscription(for: kind.id)
      return "yes"
    } catch let ckError as CKError where ckError.code == .unknownItem {
      return "no"
    } catch {
      return "error: \(Self.short(error))"
    }
  }

  /// Saves one subscription (idempotent: a fixed ID). nil on success, else the error.
  static func register(_ kind: SubscriptionKind) async -> String? {
    guard let db else { return noContainer }
    do {
      if kind.needsAsksZone { try await AsksZone.ensure(db) }
      _ = try await db.save(Subscriptions.make(kind))
      return nil
    } catch {
      return Self.short(error)
    }
  }

  /// Every launch, background ones too (a notification action, a quiet-wake push): the
  /// database subscription (else the zone's), the silent Asks one and the silent closes one. Saving a
  /// subscription with the same ID is idempotent. Each attempt is one Event.
  static func registerAtLaunch() async {
    if await registerLogged(.database) != nil { _ = await registerLogged(.zone) }
    _ = await registerLogged(.silentAsks)
    _ = await registerLogged(.closes)
  }

  private static func registerLogged(_ kind: SubscriptionKind) async -> String? {
    let error = await register(kind)
    let event = Recorder.event(
      "subscription-register", "kind=\(kind.rawValue) id=\(kind.id) result=\(error ?? "ok") path=launch",
      source: Source.app)
    await Recorder.upload([event], source: Source.app)
    return error
  }

  /// Every request in the fetch window (`RecentAsks`, shared with the card and Siri), newest first.
  /// `answersGrace`: nil for Waiting's own load (the Answers read in full), 0.3 for a time-limited caller (Siri).
  static func fetchAsks(answersGrace: TimeInterval?) async throws -> [Ask] {
    guard let db else { throw CloudUnavailable() }
    return try await RecentAsks.fetch(db, source: Source.app, answersGrace: answersGrace)
  }

  /// The Macs' reports (the default zone: no push), one record per Mac name.
  static func fetchMacs() async throws -> [MacRecord] {
    guard let db else { throw CloudUnavailable() }
    return try await MacReads.macs(db)
  }

  /// The Macs' Closes records (the default zone, with a silent push of their own).
  static func fetchCloses() async throws -> [MacCloses] {
    guard let db else { throw CloudUnavailable() }
    return try await MacReads.closes(db)
  }

  /// Deletes Mac records (the default zone) by name, for Forget; a record already gone counts as deleted.
  static func deleteMacs(_ recordNames: [String]) async throws {
    guard let db else { throw CloudUnavailable() }
    let ids = recordNames.map { CKRecord.ID(recordName: $0) }
    let (_, results) = try await db.modifyRecords(saving: [], deleting: ids)
    for (_, result) in results {
      if case .failure(let error) = result, (error as? CKError)?.code != .unknownItem { throw error }
    }
  }

  /// Writes a command for a Mac to run (the default zone), and returns what was sent. A save whose reply
  /// was lost is not sent again (which could run the command twice): a record already there
  /// (`serverRecordChanged`, as `Outbox.send` takes it) counts as sent, and after any other error one read
  /// by its record ID decides; found, it is sent and the sheet polls it. Refused in demo mode.
  /// `photos`: the files of a compose's photos, saved as the record's assets in the same save.
  static func send(_ command: Command, photos: [URL] = []) async throws -> Command {
    guard let db else { throw CommandUnavailable(reason: AppMode.demo ? "Demo mode" : noContainer) }
    do {
      _ = try await db.save(RecordCodec.record(command, photos: photos))
      return command
    } catch let ckError as CKError where ckError.code == .serverRecordChanged {
      Recorder.note(
        "command-send-existing", "\(command.action.rawValue) \(short(ckError))", source: Source.app)
      return command
    } catch {
      if let found = (try? await fetchCommand(id: command.commandId)) ?? nil {
        Recorder.note(
          "command-send-found",
          "\(command.action.rawValue) state=\(found.state.rawValue) "
            + "after \(short(error))", source: Source.app)
        return found
      }
      throw error
    }
  }

  /// The command's current record, fetched by its record ID (no query); nil once it is not there.
  static func fetchCommand(id: String) async throws -> Command? {
    try await commandRecord(id: id).flatMap(RecordCodec.command)
  }

  /// A command's record without its photos (`RecordCodec.commandKeys`: a re-read never downloads them); nil once
  /// it is not there.
  static func commandRecord(id: String) async throws -> CKRecord? {
    guard let db else { throw CloudUnavailable() }
    let recordID = CKRecord.ID(recordName: Command.recordName(id))
    let found = try await db.records(for: [recordID], desiredKeys: RecordCodec.commandKeys)
    guard let result = found[recordID] else { return nil }
    do {
      return try result.get()
    } catch let ckError as CKError where ckError.code == .unknownItem {
      return nil
    }
  }

  static func short(_ error: Error) -> String {
    if let ck = error as? CKError {
      return "CKError \(ck.code.rawValue) \(ck.localizedDescription)"
    }
    return String(describing: error)
  }
}

/// Thrown by a CloudKit read when there is no container (demo mode).
struct CloudUnavailable: Error, CustomStringConvertible {
  var description: String { PhoneCloud.noContainer }
}

/// A command that could not be sent; `reason` is the one line the sheet shows.
struct CommandUnavailable: Error, CustomStringConvertible {
  var reason: String
  var description: String { reason }
}
