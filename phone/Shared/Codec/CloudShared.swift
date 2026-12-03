// What the probe and the phone share about the Asks zone and the kinds of subscription,
// so both create exactly the same thing; plus two small pure helpers (the pending-ask
// pick and a timeout race).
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
    /// The background pushes the app turns into card updates.
    static let silentAll: Set<String> = [silent, silentAsks]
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

    var id: String {
        switch self {
        case .query: return SubscriptionIDs.query
        case .database: return SubscriptionIDs.database
        case .zone: return SubscriptionIDs.zone
        case .silent: return SubscriptionIDs.silent
        case .silentAsks: return SubscriptionIDs.silentAsks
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
        }
    }

    /// Fires on an Ask created in the default zone; the alert's text is the record's own
    /// title and body (localization args), and `meta` and `sentAt` ride along.
    /// Retired (build 11): iOS ignores the NSE's changes to a localization-key alert (see
    /// the top of this file). Kept for the probe's `unsubscribe --kind query`.
    static func query() -> CKQuerySubscription {
        let sub = CKQuerySubscription(recordType: RecordType.ask, predicate: NSPredicate(value: true),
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
        let sub = CKQuerySubscription(recordType: RecordType.ask, predicate: NSPredicate(value: true),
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

/// Asks from both zones, newest first (CKQuery: fine for lists, though on Production it
/// lags a save by about a minute). A missing Asks zone reads as empty.
enum CloudAsks {
    /// The most `recent` keeps (page after page); reaching it is said in its result, for the caller to log.
    static let recentCap = 500

    struct Recent: Sendable {
        /// Newest first, each request once.
        var asks: [Ask]
        /// The cap was reached: older requests in the window may be missing.
        var capped: Bool
        /// Why a zone fell back to the unfiltered query (nil: the filtered one served both).
        var fallback: String?
        /// askId -> the latest answer (its text, via and time), from every device's Answers saved in the window
        /// (build 48). Empty when they could not be read, or came too late.
        var answers: [String: Answer] = [:]
        /// Why `answers` may be incomplete, for the `asks-fetch` note: `answers: <error>` (none read), `answers:
        /// late` (not within the grace) or `answers: capped at <n>`. nil: every Answer in the window was read, or
        /// the read was cut off (no failure).
        var answersNote: String?
    }

    /// Every request sent within `WaitingRule.fetchWindow`, from both zones (read side by side), each
    /// read to its last page or the cap: the one fetch Waiting, the card and Siri all count, so all three
    /// see the same set. Throws when either zone fails, except a missing Asks zone, which is empty (a
    /// failure must never read as "nothing waiting"). Beside them, the Answers saved in the same window
    /// (`answers`), whose failure never fails the fetch: it is said in `answersNote`.
    ///
    /// The Answers never hold up the asks for a caller with seconds to spare. `answersGrace` nil (the app's own
    /// Waiting load, not time-limited, which wants the right list): the Answers are awaited in full. A number (the
    /// card's buttons and refreshes, Siri, all under `withTimeout`): once the Ask legs are in, at most that long
    /// more; late, `answers` is empty with `answers: late`, and the next untimed fetch adopts them.
    static func recent(_ db: CKDatabase, now: Date, answersGrace: TimeInterval?) async throws -> Recent {
        let cutoff = WaitingRule.fetchCutoff(now: now)
        let answerTask = Task { await answers(db, cutoff: cutoff) }
        async let asksZone = leg(db, zone: AsksZone.id, cutoff: cutoff)
        async let defaultZone = leg(db, zone: nil, cutoff: cutoff)
        let legs: (Leg, Leg)
        do {
            legs = try await (asksZone, defaultZone)
        } catch {
            answerTask.cancel()
            throw error
        }
        let (a, d) = legs
        let answered = await answersLeg(answerTask, within: answersGrace)
        let merged = RecentPages.merged([a.asks, d.asks], cap: recentCap)
        let fallbacks = [a.fallback.map { "asks: \($0)" }, d.fallback.map { "default: \($0)" }].compactMap { $0 }
        return Recent(asks: merged.asks, capped: merged.capped || a.capped || d.capped,
                      fallback: fallbacks.isEmpty ? nil : fallbacks.joined(separator: "; "),
                      answers: answered.answers, answersNote: answered.note)
    }

    private struct AnswerLeg: Sendable {
        var answers: [String: Answer] = [:]
        var note: String?
    }

    /// The Answers leg's result: all of it (`grace` nil; cancelled with its caller), or what came within `grace`
    /// more seconds (late: none, `answers: late`, and the read is cancelled).
    private static func answersLeg(_ task: Task<AnswerLeg, Never>, within grace: TimeInterval?) async -> AnswerLeg {
        guard let grace else {
            return await withTaskCancellationHandler { await task.value } onCancel: { task.cancel() }
        }
        if let leg = await withTimeout(grace, { await task.value }) { return leg }
        task.cancel()
        return AnswerLeg(note: "answers: late")
    }

    /// The Answers saved after the cutoff, from any device on this Apple ID, in the default zone (where `Outbox`
    /// saves them), with the query Production already serves (the Mac's `watch`): `at > cutoff`, sorted by `at`.
    /// Page after page to the cap; the latest answer per request. Never throws: a failure is its `note`.
    private static func answers(_ db: CKDatabase, cutoff: Date) async -> AnswerLeg {
        let q = CKQuery(recordType: RecordType.answer, predicate: NSPredicate(format: "at > %@", cutoff as NSDate))
        q.sortDescriptors = [NSSortDescriptor(key: "at", ascending: true)]
        var pages = AnswerPages(cap: recentCap)
        do {
            var (results, cursor) = try await db.records(matching: q, inZoneWith: nil, resultsLimit: 200)
            while true {
                pages.add(results.compactMap { try? $0.1.get() }.compactMap(RecordCodec.answer), more: cursor != nil)
                guard !pages.done, let next = cursor else { break }
                (results, cursor) = try await db.records(continuingMatchFrom: next, resultsLimit: 200)
            }
        } catch {
            // A read cut off (its caller gave up, or it came too late) is no failure: no note.
            if error is CancellationError || Task.isCancelled || (error as? CKError)?.code == .operationCancelled {
                return AnswerLeg()
            }
            return AnswerLeg(note: "answers: \(error)")
        }
        return AnswerLeg(answers: AnswerAdoption.latest(pages.answers),
                         note: pages.capped ? "answers: capped at \(recentCap)" : nil)
    }

    private struct Leg: Sendable {
        var asks: [Ask]
        var capped: Bool
        var fallback: String?
    }

    /// One zone: the query filtered to `sentAt > cutoff`; if that is refused (an index the schema lacks, say),
    /// once more with the query proven on Production, unfiltered and newest first, read until a request is
    /// older than the cutoff. A missing Asks zone is empty.
    private static func leg(_ db: CKDatabase, zone: CKRecordZone.ID?, cutoff: Date) async throws -> Leg {
        do {
            let filtered = query(NSPredicate(format: "sentAt > %@", cutoff as NSDate))
            let p = try await read(db, filtered, zone: zone, cutoff: cutoff)
            return Leg(asks: p.asks, capped: p.capped)
        } catch let e as CKError where e.code == .zoneNotFound && zone != nil {
            return Leg(asks: [], capped: false)
        } catch let first {
            do {
                let p = try await read(db, query(NSPredicate(value: true)), zone: zone, cutoff: cutoff)
                return Leg(asks: p.asks, capped: p.capped, fallback: String(describing: first))
            } catch let e as CKError where e.code == .zoneNotFound && zone != nil {
                return Leg(asks: [], capped: false)
            }
        }
    }

    private static func query(_ predicate: NSPredicate) -> CKQuery {
        let q = CKQuery(recordType: RecordType.ask, predicate: predicate)
        q.sortDescriptors = [NSSortDescriptor(key: "sentAt", ascending: false)]
        return q
    }

    /// Follows the cursor page by page until `RecentPages` says done.
    private static func read(_ db: CKDatabase, _ q: CKQuery, zone: CKRecordZone.ID?, cutoff: Date) async throws
        -> RecentPages
    {
        var pages = RecentPages(cutoff: cutoff, cap: recentCap)
        var (results, cursor) = try await db.records(matching: q, inZoneWith: zone, resultsLimit: 200)
        while true {
            pages.add(results.compactMap { try? $0.1.get() }.compactMap(RecordCodec.ask), more: cursor != nil)
            guard !pages.done, let next = cursor else { return pages }
            (results, cursor) = try await db.records(continuingMatchFrom: next, resultsLimit: 200)
        }
    }

    /// The newest `limit` from both zones, at any age (the probe's `asks`).
    static func fetch(_ db: CKDatabase, limit: Int) async throws -> [Ask] {
        var all: [Ask] = []
        for zone in [nil, AsksZone.id] as [CKRecordZone.ID?] {
            let q = CKQuery(recordType: RecordType.ask, predicate: NSPredicate(value: true))
            q.sortDescriptors = [NSSortDescriptor(key: "sentAt", ascending: false)]
            do {
                let (results, _) = try await db.records(matching: q, inZoneWith: zone, resultsLimit: limit)
                all += results.compactMap { try? $0.1.get() }.compactMap(RecordCodec.ask)
            } catch where zone != nil {
                // The Asks zone leg is optional: a missing zone (or any error there) must not
                // fail the list on the default path.
                continue
            }
        }
        return Array(all.sorted { $0.sentAt > $1.sentAt }.prefix(limit))
    }
}

/// The pages of one newest-first query of Asks, as they come: keeps those sent after the cutoff, up to the
/// cap, and says when to stop (no cursor left, a request past the cutoff, or the cap reached).
struct RecentPages: Sendable {
    let cutoff: Date
    let cap: Int
    private(set) var asks: [Ask] = []
    /// The cap was reached with more to read (or more on the page).
    private(set) var capped = false
    private(set) var done = false

    init(cutoff: Date, cap: Int) {
        self.cutoff = cutoff
        self.cap = cap
    }

    /// `more`: the query returned a cursor.
    mutating func add(_ page: [Ask], more: Bool) {
        for a in page where a.sentAt > cutoff {
            guard asks.count < cap else {
                capped = true
                done = true
                return
            }
            asks.append(a)
        }
        // Newest first: once one request is past the cutoff, every later one is too.
        let reachedPast = page.contains { $0.sentAt <= cutoff }
        if asks.count >= cap, more, !reachedPast { capped = true }
        if !more || reachedPast || asks.count >= cap { done = true }
    }

    /// Both zones' requests as one list: each request once (its newest copy), newest first, at most `cap`.
    static func merged(_ legs: [[Ask]], cap: Int) -> (asks: [Ask], capped: Bool) {
        var byId: [String: Ask] = [:]
        for a in legs.joined() where byId[a.askId].map({ a.sentAt > $0.sentAt }) ?? true { byId[a.askId] = a }
        let sorted = byId.values.sorted { $0.sentAt > $1.sentAt }
        return (Array(sorted.prefix(cap)), sorted.count > cap)
    }
}

/// Asks a zone fetch found that no notification has shown yet.
enum PendingPick {
    /// Adds `new` to `pending` (by askId), drops what is older than `maxAge`, and takes the
    /// newest by sentAt. Returns the Ask to show (if any) and what stays pending.
    /// `shown`: asks another push (the query path) already showed; they are dropped.
    static func take(pending: [Ask], new: [Ask], now: Date, shown: Set<String> = [],
                     maxAge: TimeInterval = 600) -> (Ask?, [Ask]) {
        var byId: [String: Ask] = [:]
        for a in pending + new where !shown.contains(a.askId) { byId[a.askId] = a }
        let fresh = byId.values.filter { now.timeIntervalSince($0.sentAt) <= maxAge }
            .sorted { $0.sentAt > $1.sentAt }
        guard let newest = fresh.first else { return (nil, []) }
        return (newest, Array(fresh.dropFirst()))
    }

    /// The fresher of two cached latest asks (a lagging CKQuery must not replace what the
    /// extension just cached).
    static func newer(_ a: Ask?, _ b: Ask?) -> Ask? {
        guard let a else { return b }
        guard let b else { return a }
        return b.sentAt > a.sentAt ? b : a
    }
}

// MARK: - Timeout

/// Returns `op`'s value, or nil when `seconds` pass first. Unlike a task group, it returns
/// at the deadline even if `op` ignores cancellation (it is cancelled and left to finish).
func withTimeout<T: Sendable>(_ seconds: Double, _ op: @escaping @Sendable () async -> T?) async -> T? {
    let once = Once<T?>()
    return await withCheckedContinuation { (c: CheckedContinuation<T?, Never>) in
        once.set(c)
        let work = Task {
            let value = await op()
            once.resume(value)
        }
        Task {
            try? await Task.sleep(nanoseconds: UInt64(max(0, seconds) * 1_000_000_000))
            once.resume(nil)
            work.cancel()
        }
    }
}

/// Resumes a continuation exactly once, from whichever side gets there first.
final class Once<T: Sendable>: @unchecked Sendable {
    private let lock = NSLock()
    private var continuation: CheckedContinuation<T, Never>?

    func set(_ c: CheckedContinuation<T, Never>) {
        lock.lock()
        continuation = c
        lock.unlock()
    }

    func resume(_ value: T) {
        lock.lock()
        let c = continuation
        continuation = nil
        lock.unlock()
        c?.resume(returning: value)
    }
}
