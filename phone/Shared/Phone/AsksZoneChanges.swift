// The Asks zone's changes: the database/zone subscription path.
import CloudKit
import Foundation

enum ZoneFetchError: Error, CustomStringConvertible {
  case timeout
  case zoneNotFound
  case other(String)

  var description: String {
    switch self {
    case .timeout: return "timeout"
    case .zoneNotFound: return "zoneNotFound"
    case .other(let message): return message
    }
  }
}

/// Fetches the Asks zone's changes since the token kept in the App Group, and picks the
/// Ask to show. Fetches run one at a time per process (a FIFO lock: an actor alone is
/// re-entrant at every await), so two pushes never read the same token or overwrite each
/// other's pending asks. A fetch that outlives its caller's timeout keeps the lock until
/// it finishes.
actor AsksZoneChanges {
  static let shared = AsksZoneChanges()
  private var busy = false
  private var waiters: [CheckedContinuation<Void, Never>] = []

  private func acquire() async {
    if busy {
      await withCheckedContinuation { waiters.append($0) }
    } else {
      busy = true
    }
  }

  private func release() {
    if waiters.isEmpty {
      busy = false
    } else {
      waiters.removeFirst().resume()
    }
  }

  private func serializedFetch() async -> Result<[Ask], ZoneFetchError> {
    await acquire()
    defer { release() }
    return await Self.fetchNew()
  }

  /// The newest unshown Ask (nil: nothing new, a coalesced or duplicate push), and how
  /// many stay pending.
  func next(timeout: Double) async -> Result<(Ask?, Int), ZoneFetchError> {
    let fetched: Result<[Ask], ZoneFetchError>? = await withTimeout(timeout) {
      await AsksZoneChanges.shared.serializedFetch()
    }
    guard let fetched else { return .failure(.timeout) }
    switch fetched {
    case .failure(let error):
      return .failure(error)
    case .success:
      let (next, left) = PendingPick.take(
        pending: PendingStore.load(), new: [], shown: ShownAsks.load(),
        isGone: { WaitingSet.isGone(askId: $0.askId, deployment: $0.deployment, sentAt: $0.sentAt) })
      PendingStore.save(left)
      if let next { ShownAsks.add(next.askId) }
      return .success((next, left.count))
    }
  }

  /// Adds every new Ask to the pending store before saving the token, so a fetch that
  /// finishes after the caller's timeout still counts.
  private static func fetchNew() async -> Result<[Ask], ZoneFetchError> {
    guard !BosunConfig.containerID.isEmpty else { return .failure(.other("no BosunContainerID")) }
    let db = CKContainer(identifier: BosunConfig.containerID).privateCloudDatabase
    var token = ZoneToken.load()
    var asks: [Ask] = []
    var retriedExpired = false
    while true {
      do {
        let changes = try await db.recordZoneChanges(inZoneWith: AsksZone.id, since: token)
        for (_, result) in changes.modificationResultsByID {
          if let mod = try? result.get(), let ask = RecordCodec.ask(mod.record) { asks.append(ask) }
        }
        PendingStore.save(PendingStore.load() + asks)
        asks = []
        ZoneToken.save(changes.changeToken)
        token = changes.changeToken
        if !changes.moreComing { return .success([]) }
      } catch let ckError as CKError where ckError.code == .changeTokenExpired && !retriedExpired {
        retriedExpired = true
        token = nil
        ZoneToken.save(nil)
      } catch let ckError as CKError where ckError.code == .zoneNotFound {
        return .failure(.zoneNotFound)
      } catch {
        return .failure(.other(String(describing: error)))
      }
    }
  }
}

enum ZoneToken {
  static func load() -> CKServerChangeToken? {
    guard let data = try? Data(contentsOf: GroupFiles.zoneToken) else { return nil }
    return try? NSKeyedUnarchiver.unarchivedObject(ofClass: CKServerChangeToken.self, from: data)
  }

  static func save(_ token: CKServerChangeToken?) {
    guard let token else {
      try? FileManager.default.removeItem(at: GroupFiles.zoneToken)
      return
    }
    if let data = try? NSKeyedArchiver.archivedData(withRootObject: token, requiringSecureCoding: true) {
      try? data.write(to: GroupFiles.zoneToken, options: [.atomic])
    }
  }
}

enum PendingStore {
  static func load() -> [Ask] {
    (try? Data(contentsOf: GroupFiles.pendingAsks)).flatMap {
      try? JSONLines.decoder().decode([Ask].self, from: $0)
    } ?? []
  }

  static func save(_ asks: [Ask]) {
    var byId: [String: Ask] = [:]
    for ask in asks { byId[ask.askId] = ask }
    if let data = try? JSONLines.encoder().encode(Array(byId.values)) {
      try? data.write(to: GroupFiles.pendingAsks, options: [.atomic])
    }
  }
}
