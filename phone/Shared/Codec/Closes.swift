// What a Mac closed: one `Closes` record per Mac, in the default zone of the private database (never a custom zone,
// where the alerting database subscription would fire), saved by the relay whenever its closed set changes. It holds
// the same ids and times as the Mac record's `closed` list, but changes only when that set does, so a silent
// subscription on it (`bosun-closes-silent-v1`) wakes the phone for a close; and for one other thing, an answer of the
// phone's that came after its request was closed (`RelayAsks.lateClosesDue`: saved again, the same set, once the Mac
// record lists it as `late`). How it is written to and read from CKRecord is in RecordCodec.swift; the phone's map of
// closed requests from it is ClosedSources below.
import Foundation

struct MacCloses: Equatable, Sendable {
  /// The Mac's id, as its Mac record's.
  var deployment: String
  /// When the relay saved it (the Mac's clock, as the Mac record's `reportedAt`).
  var savedAt: Date
  /// Request id -> when the Mac closed it: the relay's `closed`, the last 24 hours.
  var closed: [String: Date]

  static func recordName(_ deployment: String) -> String { "closes-\(deployment)" }

  /// The `closed` field: a JSON object of request id to ISO 8601 time, keys sorted.
  static func closedJSON(_ closed: [String: Date]) -> String {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
    let data = try? encoder.encode(closed.mapValues(ISO.format))
    return data.flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
  }

  /// The `closed` field read leniently: an entry whose time doesn't read is dropped, the rest kept; text that is not
  /// a JSON object reads as none.
  static func decodeClosed(_ json: String) -> [String: Date] {
    guard let object = try? JSONSerialization.jsonObject(with: Data(json.utf8)) as? [String: Any] else {
      return [:]
    }
    return object.compactMapValues { ($0 as? String).flatMap(ISO.parse) }
  }
}

/// The map `ClosedAsksStore` keeps (`ClosedKey` -> the Mac), from the Macs' two records. Every writer computes it whole
/// with `store`, so the closes push and the app's own read of the Macs never undo each other.
enum ClosedSources {
  /// Per Mac (by cleaned name), the closed list of the newer of its Mac record and its Closes record, a tie going to
  /// the Closes record; a Mac with only one of them, that one's. Newer wins rather than a union: the relay takes a
  /// request that is open again off both, and a union would keep it hidden.
  static func store(macs: [MacRecord], closes: [MacCloses]) -> [String: String] {
    var newest: [String: (at: Date, ids: [String])] = [:]
    for mac in macs {
      keep(
        &newest, Deployment.clean(mac.deployment), at: mac.reportedAt, ids: mac.status.closed, onTie: false)
    }
    for record in closes {
      keep(
        &newest, Deployment.clean(record.deployment), at: record.savedAt, ids: Array(record.closed.keys),
        onTie: true)
    }
    var out: [String: String] = [:]
    for (name, list) in newest {
      for id in list.ids { out[ClosedKey.key(deployment: name, askId: id)] = name }
    }
    return out
  }

  private static func keep(
    _ newest: inout [String: (at: Date, ids: [String])], _ name: String, at: Date, ids: [String], onTie: Bool
  ) {
    if let kept = newest[name], kept.at > at || (kept.at == at && !onTie) { return }
    newest[name] = (at, ids)
  }

  /// When the Mac records could not be read: `store` with what the Closes records list added. A request open again
  /// stays hidden until the next whole read.
  static func adding(closes: [MacCloses], to store: [String: String]) -> [String: String] {
    store.merging(Self.store(macs: [], closes: closes)) { kept, _ in kept }
  }

  /// One record per Mac (by cleaned name), the newest by `savedAt`: a copy fetched by its id beats a lagging query's.
  static func newest(_ records: [MacCloses]) -> [MacCloses] {
    var byName: [String: MacCloses] = [:]
    for record in records {
      let name = Deployment.clean(record.deployment)
      if let kept = byName[name], kept.savedAt > record.savedAt { continue }
      byName[name] = record
    }
    return byName.keys.sorted().compactMap { byName[$0] }
  }

  /// How many keys `after` has that `before` hasn't: the requests a read newly found closed.
  static func added(before: [String: String], after: [String: String]) -> Int {
    after.keys.filter { before[$0] == nil }.count
  }

  /// The request ids in a map, for clearing their notifications (a key is "<Mac>|<askId>", and a cleaned Mac name
  /// has no "|").
  static func askIds(_ store: [String: String]) -> Set<String> {
    Set(store.keys.compactMap { key in key.firstIndex(of: "|").map { String(key[key.index(after: $0)...]) } })
  }
}

/// What a background read of the Macs' records came to, for the log and for iOS.
struct ClosesOutcome: Equatable, Sendable {
  enum Kind: Equatable, Sendable {
    /// Nothing was asked of iCloud (no container, as in the widget, or a caller that does no fetch).
    case notRead
    /// The read did not finish in time.
    case timedOut
    case read
  }

  var macsRead: Bool
  var closesRead: Bool
  /// Closes records read.
  var records: Int
  /// Requests closed in the map written.
  var closed: Int
  /// Of those, requests this read newly found closed.
  var added: Int
  var kind = Kind.read

  static let notRead = ClosesOutcome(
    macsRead: false, closesRead: false, records: 0, closed: 0, added: 0, kind: .notRead)
  static let timedOut = ClosesOutcome(
    macsRead: false, closesRead: false, records: 0, closed: 0, added: 0, kind: .timedOut)

  /// What the silent push's completion handler reports: new data when a close was found, failed when a read failed
  /// and found none, else no data.
  var result: BackgroundResult {
    switch kind {
    case .notRead: return .noData
    case .timedOut: return .failed
    case .read:
      if added > 0 { return .newData }
      return macsRead && closesRead ? .noData : .failed
    }
  }

  /// `closes=ok records=2 closed=3 added=1`, for `la-update` and the NSE's log line.
  var detail: String {
    switch kind {
    case .notRead: return "closes=none"
    case .timedOut: return "closes=timeout"
    case .read:
      let how = !macsRead ? "macs-failed" : !closesRead ? "closes-failed" : "ok"
      return "closes=\(how) records=\(records) closed=\(closed) added=\(added)"
    }
  }
}

/// `UIBackgroundFetchResult`'s three answers, without UIKit.
enum BackgroundResult: Equatable, Sendable {
  case newData, noData, failed
}

/// Which background push a silent subscription's id is.
enum SilentRoute: Equatable, Sendable {
  /// A request was created: the card shows it (`CardBackground.update`).
  case asks
  /// A Mac's Closes record changed: closed requests leave the card and Notification Center.
  case closes
  case other

  static func of(_ subscriptionID: String?) -> SilentRoute {
    guard let subscriptionID else { return .other }
    if subscriptionID == SubscriptionIDs.closes { return .closes }
    return SubscriptionIDs.silentAll.contains(subscriptionID) ? .asks : .other
  }
}
