// The Asks of both zones, read page by page.
import CloudKit
import Foundation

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
    let (asksLeg, defaultLeg) = legs
    let answered = await answersLeg(answerTask, within: answersGrace)
    let merged = RecentPages.merged([asksLeg.asks, defaultLeg.asks], cap: recentCap)
    let fallbacks = [asksLeg.fallback.map { "asks: \($0)" }, defaultLeg.fallback.map { "default: \($0)" }]
      .compactMap { $0 }
    return Recent(
      asks: merged.asks, capped: merged.capped || asksLeg.capped || defaultLeg.capped,
      fallback: fallbacks.isEmpty ? nil : fallbacks.joined(separator: "; "),
      answers: answered.answers, answersNote: answered.note)
  }

  private struct AnswerLeg: Sendable {
    var answers: [String: Answer] = [:]
    var note: String?
  }

  /// The Answers leg's result: all of it (`grace` nil; cancelled with its caller), or what came within `grace`
  /// more seconds (late: none, `answers: late`, and the read is cancelled).
  private static func answersLeg(
    _ task: Task<AnswerLeg, Never>, within grace: TimeInterval?
  ) async -> AnswerLeg {
    guard let grace else {
      return await withTaskCancellationHandler {
        await task.value
      } onCancel: {
        task.cancel()
      }
    }
    if let leg = await withTimeout(grace, { await task.value }) { return leg }
    task.cancel()
    return AnswerLeg(note: "answers: late")
  }

  /// The Answers saved after the cutoff, from any device on this Apple ID, in the default zone (where `Outbox`
  /// saves them), with the query Production already serves (the Mac's `watch`): `at > cutoff`, sorted by `at`.
  /// Page after page to the cap; the latest answer per request. Never throws: a failure is its `note`.
  private static func answers(_ db: CKDatabase, cutoff: Date) async -> AnswerLeg {
    let ckQuery = CKQuery(
      recordType: RecordType.answer, predicate: NSPredicate(format: "at > %@", cutoff as NSDate))
    ckQuery.sortDescriptors = [NSSortDescriptor(key: "at", ascending: true)]
    var pages = AnswerPages(cap: recentCap)
    do {
      var (results, cursor) = try await db.records(matching: ckQuery, inZoneWith: nil, resultsLimit: 200)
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
    return AnswerLeg(
      answers: AnswerAdoption.latest(pages.answers),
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
      let page = try await read(db, filtered, zone: zone, cutoff: cutoff)
      return Leg(asks: page.asks, capped: page.capped)
    } catch let ckError as CKError where ckError.code == .zoneNotFound && zone != nil {
      return Leg(asks: [], capped: false)
    } catch let first {
      do {
        let page = try await read(db, newestFirst(), zone: zone, cutoff: cutoff)
        return Leg(asks: page.asks, capped: page.capped, fallback: String(describing: first))
      } catch let ckError as CKError where ckError.code == .zoneNotFound && zone != nil {
        return Leg(asks: [], capped: false)
      }
    }
  }

  /// Every Ask, newest first: the query proven on Production (Waiting's fallback, and History's own source).
  static func newestFirst() -> CKQuery { query(NSPredicate(value: true)) }

  private static func query(_ predicate: NSPredicate) -> CKQuery {
    let ckQuery = CKQuery(recordType: RecordType.ask, predicate: predicate)
    ckQuery.sortDescriptors = [NSSortDescriptor(key: "sentAt", ascending: false)]
    return ckQuery
  }

  /// Follows the cursor page by page until `RecentPages` says done.
  private static func read(
    _ db: CKDatabase, _ ckQuery: CKQuery, zone: CKRecordZone.ID?, cutoff: Date
  ) async throws -> RecentPages {
    var pages = RecentPages(cutoff: cutoff, cap: recentCap)
    var (results, cursor) = try await db.records(matching: ckQuery, inZoneWith: zone, resultsLimit: 200)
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
      let ckQuery = CKQuery(recordType: RecordType.ask, predicate: NSPredicate(value: true))
      ckQuery.sortDescriptors = [NSSortDescriptor(key: "sentAt", ascending: false)]
      do {
        let (results, _) = try await db.records(matching: ckQuery, inZoneWith: zone, resultsLimit: limit)
        all += results.compactMap { try? $0.1.get() }.compactMap(RecordCodec.ask)
      } catch  where zone != nil {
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
    for ask in page where ask.sentAt > cutoff {
      guard asks.count < cap else {
        capped = true
        done = true
        return
      }
      asks.append(ask)
    }
    // Newest first: once one request is past the cutoff, every later one is too.
    let reachedPast = page.contains { $0.sentAt <= cutoff }
    if asks.count >= cap, more, !reachedPast { capped = true }
    if !more || reachedPast || asks.count >= cap { done = true }
  }

  /// Both zones' requests as one list: each request once (its newest copy), newest first, at most `cap`.
  static func merged(_ legs: [[Ask]], cap: Int) -> (asks: [Ask], capped: Bool) {
    var byId: [String: Ask] = [:]
    for ask in legs.joined() where byId[ask.askId].map({ ask.sentAt > $0.sentAt }) ?? true {
      byId[ask.askId] = ask
    }
    let sorted = byId.values.sorted { $0.sentAt > $1.sentAt }
    return (Array(sorted.prefix(cap)), sorted.count > cap)
  }
}
