// What the probe and the phone share about the Asks zone and the kinds of subscription,
// so both create exactly the same thing; plus the pending-ask pick. Beside it: reading the
// Asks (CloudAsks.swift) and a timeout race (Timeout.swift).
//
// FINDING (build 14 on device): iOS discards every change the Notification Service
// Extension makes when the push's alert uses localization keys (title-loc-key, loc-key):
// the title, the body, the subtitle and the category swap are all lost, and the raw
// alert shows with the subscription's category. The query subscription's alert is built
// that way, so it cannot carry the sender name, a choice's "Recommended:" line or its
// category. The database subscription's plain alert ("bosun needs you") gets every NSE
// change applied. Since build 11 the Asks zone and the database subscription are the
// only default; `query` stays only so the probe can `unsubscribe` it.
import CloudKit
import Foundation

/// The custom zone the fallback path writes Asks into. Answers and Events stay in the
/// default zone, so they never fire the database or zone subscription.
enum AsksZone {
  static let name = "Asks"
  static var id: CKRecordZone.ID { CKRecordZone.ID(zoneName: name, ownerName: CKCurrentUserDefaultName) }

  /// Idempotent: saving a zone that exists succeeds.
  static func ensure(_ db: CKDatabase) async throws {
    let (results, _) = try await db.modifyRecordZones(saving: [CKRecordZone(zoneID: id)], deleting: [])
    if let result = results[id] { _ = try result.get() }
  }
}

enum SubscriptionIDs {
  static let query = "bosun-ask-created-v1"
  static let database = "bosun-db-v1"
  static let zone = "bosun-zone-asks-v1"
  static let silent = "bosun-ask-silent-v1"
  static let silentAsks = "bosun-ask-silent-asks-v1"
  /// The background pushes of a new request, which the app shows on the card.
  static let silentAll: Set<String> = [silent, silentAsks]
  /// The background push of a Mac's Closes record, which takes closed requests off the card. Not in `silentAll`:
  /// that path reads the push as an Ask.
  static let closes = "bosun-closes-silent-v1"
}

enum SubscriptionKind: String, CaseIterable, Sendable {
  case query
  case database
  case zone
  /// Build 9: a content-available push on Ask creation, for the Live Activity card.
  case silent
  /// Build 11: the same, scoped to the Asks zone (`zoneID`), in case `silent` (no zoneID)
  /// covers only the default zone. Its own ID; the app accepts both.
  case silentAsks
  /// A content-available push when a Mac's Closes record is created or saved again: a request closed at the Mac
  /// leaves the card and Notification Center without the app being opened.
  case closes

  var id: String {
    switch self {
    case .query: return SubscriptionIDs.query
    case .database: return SubscriptionIDs.database
    case .zone: return SubscriptionIDs.zone
    case .silent: return SubscriptionIDs.silent
    case .silentAsks: return SubscriptionIDs.silentAsks
    case .closes: return SubscriptionIDs.closes
    }
  }

  /// Only the kinds scoped to the Asks zone create it.
  var needsAsksZone: Bool { self == .database || self == .zone || self == .silentAsks }
}

enum Subscriptions {
  static func make(_ kind: SubscriptionKind) -> CKSubscription {
    switch kind {
    case .query: return query()
    case .database: return database()
    case .zone: return zone()
    case .silent: return silent()
    case .silentAsks: return silent(zone: AsksZone.id)
    case .closes: return closes()
    }
  }

  /// Fires when a Mac's Closes record is created or saved again, as a content-available push with no alert, sound
  /// or category, like `silent`; nothing rides along, since the app reads the Macs' records itself. No `zoneID`: a
  /// query subscription without one tracks the whole database (CKSubscription.h), so the default zone, where the
  /// record lives and where the retired `query` kind fired on a device. The database subscription never fires for
  /// it: the private database's default zone takes no part in database subscriptions (the same header).
  static func closes() -> CKQuerySubscription {
    let sub = CKQuerySubscription(
      recordType: RecordType.closes, predicate: NSPredicate(value: true),
      subscriptionID: SubscriptionIDs.closes,
      options: [.firesOnRecordCreation, .firesOnRecordUpdate])
    let info = CKSubscription.NotificationInfo()
    info.shouldSendContentAvailable = true
    sub.notificationInfo = info
    return sub
  }

  /// Fires on an Ask created in the default zone; the alert's text is the record's own
  /// title and body (localization args), and `meta` and `sentAt` ride along.
  /// Retired (build 11): iOS ignores the NSE's changes to a localization-key alert (see
  /// the top of this file). Kept for the probe's `unsubscribe --kind query`.
  static func query() -> CKQuerySubscription {
    let sub = CKQuerySubscription(
      recordType: RecordType.ask, predicate: NSPredicate(value: true),
      subscriptionID: SubscriptionIDs.query, options: [.firesOnRecordCreation])
    let info = CKSubscription.NotificationInfo()
    info.titleLocalizationKey = "BOSUN_ASK_TITLE"
    info.titleLocalizationArgs = ["title"]
    info.alertLocalizationKey = "BOSUN_ASK_BODY"
    info.alertLocalizationArgs = ["body"]
    info.soundName = "default"
    info.category = AskCategory.decide
    info.shouldSendMutableContent = true
    // At most three desiredKeys (CKSubscription.h): askId is the recordID, and variant,
    // window and category travel packed in `meta`.
    info.desiredKeys = ["meta", "sentAt"]
    sub.notificationInfo = info
    return sub
  }

  /// Fires on an Ask created, as a background (content-available) push with no alert,
  /// sound or category: it never shows anything and never reaches the NSE; it wakes the
  /// app to update the Live Activity card. `title`, `meta` and `sentAt` ride along (at
  /// most three desiredKeys); the app fetches the record for the body.
  ///
  /// `zone` nil (`silent`): whether that covers Asks in the Asks zone is NOT established.
  /// CKSubscription.h says a `zoneID` narrows a query subscription to one zone, but not
  /// what nil covers (CKQuery without a zone reads only the default zone, which is why
  /// CloudAsks queries each zone). `silentAsks` passes the Asks zone; a device run with
  /// either registered settles it (`la-update path=bg subscription=`).
  static func silent(zone: CKRecordZone.ID? = nil) -> CKQuerySubscription {
    let sub = CKQuerySubscription(
      recordType: RecordType.ask, predicate: NSPredicate(value: true),
      subscriptionID: zone == nil ? SubscriptionIDs.silent : SubscriptionIDs.silentAsks,
      options: [.firesOnRecordCreation])
    sub.zoneID = zone
    let info = CKSubscription.NotificationInfo()
    info.shouldSendContentAvailable = true
    info.desiredKeys = ["title", "meta", "sentAt"]
    sub.notificationInfo = info
    return sub
  }

  /// Fires on any change in the private database's custom zones (here only `Asks`).
  static func database() -> CKDatabaseSubscription {
    let sub = CKDatabaseSubscription(subscriptionID: SubscriptionIDs.database)
    sub.notificationInfo = genericInfo()
    return sub
  }

  /// The same, scoped to the `Asks` zone: the fallback if the database kind is refused.
  static func zone() -> CKRecordZoneSubscription {
    let sub = CKRecordZoneSubscription(zoneID: AsksZone.id, subscriptionID: SubscriptionIDs.zone)
    sub.recordType = RecordType.ask
    sub.notificationInfo = genericInfo()
    return sub
  }

  /// A static, plain-text alert (no localization keys, so iOS applies the NSE's changes):
  /// these pushes carry no record fields, so the extension fetches the zone's changes and
  /// rewrites the title, body and category; if it cannot, "bosun needs you" shows.
  static func genericInfo() -> CKSubscription.NotificationInfo {
    let info = CKSubscription.NotificationInfo()
    info.title = "bosun"
    info.alertBody = "bosun needs you"
    info.soundName = "default"
    info.category = AskCategory.decide
    info.shouldSendMutableContent = true
    return info
  }
}

/// Asks a zone fetch found that no notification has shown yet.
enum PendingPick {
  /// Adds `new` to `pending` (by askId), drops what `isGone` says has left Waiting (answered, closed, older than
  /// a day), and takes the newest by sentAt. Returns the Ask to show (if any) and what stays pending. An ask of
  /// any age is kept: a late one arrives quietly (`Lateness`), and a fresh one is still taken first.
  /// `shown`: asks another push (the query path) already showed; they are dropped.
  static func take(
    pending: [Ask], new: [Ask], shown: Set<String> = [], isGone: (Ask) -> Bool
  ) -> (Ask?, [Ask]) {
    var byId: [String: Ask] = [:]
    for ask in pending + new where !shown.contains(ask.askId) { byId[ask.askId] = ask }
    let waiting = byId.values.filter { !isGone($0) }.sorted { $0.sentAt > $1.sentAt }
    guard let newest = waiting.first else { return (nil, []) }
    return (newest, Array(waiting.dropFirst()))
  }

  /// The fresher of two cached latest asks (a lagging CKQuery must not replace what the
  /// extension just cached).
  static func newer(_ first: Ask?, _ second: Ask?) -> Ask? {
    guard let first else { return second }
    guard let second else { return first }
    return second.sentAt > first.sentAt ? second : first
  }
}
