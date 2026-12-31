import CloudKit
import XCTest

@testable import BosunCodec

/// The Asks zone, the subscriptions, the pending-ask pick and the timeout race.
final class CloudSharedTests: XCTestCase {
  let when = Date(timeIntervalSince1970: 1_790_000_000.25)

  func testAskRecordInAsksZone() {
    let ask = Ask(
      askId: "ask-z", title: "t", body: "b", variant: .active, window: "w",
      category: AskCategory.decide, sentAt: when)
    XCTAssertEqual(RecordCodec.record(ask).recordID.zoneID.zoneName, CKRecordZone.ID.defaultZoneName)
    let ckRecord = RecordCodec.record(ask, zone: AsksZone.id)
    XCTAssertEqual(ckRecord.recordID.zoneID.zoneName, "Asks")
    XCTAssertEqual(ckRecord.recordID.recordName, "ask-z")
    XCTAssertEqual(RecordCodec.ask(ckRecord), ask)
  }

  func testSubscriptionsAreFixedAndShaped() {
    let querySubscription = Subscriptions.query()
    XCTAssertEqual(querySubscription.subscriptionID, "bosun-ask-created-v1")
    XCTAssertEqual(querySubscription.notificationInfo?.desiredKeys, ["meta", "sentAt"])
    XCTAssertEqual(querySubscription.notificationInfo?.alertLocalizationArgs, ["body"])
    let databaseSubscription = Subscriptions.database()
    XCTAssertEqual(databaseSubscription.subscriptionID, "bosun-db-v1")
    let zoneSubscription = Subscriptions.zone()
    XCTAssertEqual(zoneSubscription.subscriptionID, "bosun-zone-asks-v1")
    XCTAssertEqual(zoneSubscription.zoneID.zoneName, "Asks")
    for info in [databaseSubscription.notificationInfo, zoneSubscription.notificationInfo] {
      XCTAssertEqual(info?.title, "bosun")
      XCTAssertEqual(info?.alertBody, "bosun needs you")
      XCTAssertEqual(info?.soundName, "default")
      XCTAssertEqual(info?.category, "ASK_DECIDE")
      XCTAssertEqual(info?.shouldSendMutableContent, true)
    }
    XCTAssertEqual(
      SubscriptionKind.allCases.map { Subscriptions.make($0).subscriptionID },
      [
        "bosun-ask-created-v1", "bosun-db-v1", "bosun-zone-asks-v1", "bosun-ask-silent-v1",
        "bosun-ask-silent-asks-v1", "bosun-closes-silent-v1",
      ])
  }

  func testPendingPickTakesNewestAndKeepsTheRest() {
    func ask(_ id: String, _ ago: TimeInterval) -> Ask {
      Ask(
        askId: id, title: id, body: "", variant: .active, window: "w", category: "ASK_DECIDE",
        sentAt: when.addingTimeInterval(-ago))
    }
    let kept: (Ask) -> Bool = { _ in false }
    let (shown, left) = PendingPick.take(
      pending: [ask("old", 30)], new: [ask("new", 1), ask("mid", 10)], isGone: kept)
    XCTAssertEqual(shown?.askId, "new")
    XCTAssertEqual(left.map(\.askId), ["mid", "old"])
    let (next, rest) = PendingPick.take(pending: left, new: [], isGone: kept)
    XCTAssertEqual(next?.askId, "mid")
    XCTAssertEqual(rest.map(\.askId), ["old"])
    let (late, _) = PendingPick.take(pending: [ask("late", 3600)], new: [], isGone: kept)
    XCTAssertEqual(late?.askId, "late", "a late request is kept: it arrives quietly")
    let (none, empty) = PendingPick.take(
      pending: [ask("gone", 30), ask("left", 3600)], new: [], isGone: { $0.askId == "gone" })
    XCTAssertEqual(none?.askId, "left", "what has left Waiting is dropped")
    XCTAssertEqual(empty, [])
    let deduplicated = PendingPick.take(pending: [ask("a", 5)], new: [ask("a", 5)], isGone: kept).1
    XCTAssertEqual(deduplicated, [], "de-duplicated by askId")
    XCTAssertEqual(PendingPick.newer(ask("x", 5), ask("y", 50))?.askId, "x")
    XCTAssertEqual(PendingPick.newer(nil, ask("y", 50))?.askId, "y")
  }

  /// Diagnostics' Status page: a question iOS or iCloud never answers is a line saying so, not a page left empty.
  func testAnUnansweredStatusQuestionSaysSo() async {
    let silent = await StatusAnswer.within(0.2) {
      try? await Task.sleep(for: .seconds(60))
      return "late"
    }
    XCTAssertEqual(silent, StatusAnswer.missing(0.2))
    XCTAssertEqual(StatusAnswer.missing(), "no answer within 10 s")
    let answered = await StatusAnswer.within { "available" }
    XCTAssertEqual(answered, "available")
  }

  func testTimeoutReturnsAtTheDeadlineEvenIfTheWorkIgnoresCancellation() async {
    let started = Date()
    let value: Int? = await withTimeout(0.2) {
      // Ignores cancellation: a plain sleep loop that does not check it.
      let end = Date().addingTimeInterval(3)
      while Date() < end { usleep(10_000) }
      return 1
    }
    XCTAssertNil(value)
    XCTAssertLessThan(Date().timeIntervalSince(started), 2)
    let fast: Int? = await withTimeout(5) { 7 }
    XCTAssertEqual(fast, 7)
  }

  func testPendingPickSkipsAsksAnotherPushShowed() {
    let ask = Ask(
      askId: "x", title: "", body: "", variant: .active, window: "w", category: "ASK_DECIDE", sentAt: when)
    XCTAssertNil(PendingPick.take(pending: [], new: [ask], shown: ["x"], isGone: { _ in false }).0)
  }

  func testSilentSubscriptionIsContentAvailableOnly() {
    let silentSubscription = Subscriptions.silent()
    XCTAssertEqual(silentSubscription.subscriptionID, "bosun-ask-silent-v1")
    XCTAssertEqual(silentSubscription.recordType, "Ask")
    XCTAssertTrue(silentSubscription.querySubscriptionOptions.contains(.firesOnRecordCreation))
    let info = silentSubscription.notificationInfo
    XCTAssertEqual(info?.shouldSendContentAvailable, true)
    XCTAssertEqual(info?.shouldSendMutableContent, false)
    XCTAssertNil(info?.title)
    XCTAssertNil(info?.alertBody)
    XCTAssertNil(info?.alertLocalizationKey)
    XCTAssertNil(info?.titleLocalizationKey)
    XCTAssertNil(info?.soundName)
    XCTAssertNil(info?.category)
    XCTAssertLessThanOrEqual(info?.desiredKeys?.count ?? 0, 3, "CloudKit sends at most three desiredKeys")
    XCTAssertNil(silentSubscription.zoneID)
    XCTAssertEqual(
      SubscriptionKind.allCases.filter(\.needsAsksZone), [.database, .zone, .silentAsks],
      "only the kinds scoped to the Asks zone create it")
    let silentAsks = Subscriptions.make(.silentAsks) as? CKQuerySubscription
    XCTAssertEqual(silentAsks?.subscriptionID, "bosun-ask-silent-asks-v1")
    XCTAssertEqual(silentAsks?.zoneID?.zoneName, "Asks")
    XCTAssertEqual(silentAsks?.notificationInfo?.shouldSendContentAvailable, true)
    XCTAssertNil(silentAsks?.notificationInfo?.alertBody)
    XCTAssertEqual(SubscriptionIDs.silentAll, ["bosun-ask-silent-v1", "bosun-ask-silent-asks-v1"])
  }

  func testClosesSubscriptionIsSilentOnTheDefaultZonesClosesRecords() throws {
    let closes = try XCTUnwrap(Subscriptions.make(.closes) as? CKQuerySubscription)
    XCTAssertEqual(closes.subscriptionID, "bosun-closes-silent-v1")
    XCTAssertEqual(SubscriptionKind.closes.id, "bosun-closes-silent-v1")
    XCTAssertEqual(closes.recordType, "Closes")
    XCTAssertEqual(closes.predicate, NSPredicate(value: true))
    XCTAssertEqual(
      closes.querySubscriptionOptions, [.firesOnRecordCreation, .firesOnRecordUpdate],
      "the record is saved over again with each close")
    XCTAssertNil(closes.zoneID, "the whole database, so the default zone the record lives in")
    XCTAssertFalse(SubscriptionKind.closes.needsAsksZone)
    let info = try XCTUnwrap(closes.notificationInfo)
    XCTAssertTrue(info.shouldSendContentAvailable)
    XCTAssertFalse(info.shouldSendMutableContent)
    XCTAssertNil(info.title)
    XCTAssertNil(info.alertBody)
    XCTAssertNil(info.alertLocalizationKey)
    XCTAssertNil(info.soundName)
    XCTAssertNil(info.category)
    XCTAssertNil(info.desiredKeys, "the app reads the records; nothing rides along")
  }

  func testEffectIsNeverPushed() {
    for kind in SubscriptionKind.allCases {
      let keys = Subscriptions.make(kind).notificationInfo?.desiredKeys ?? []
      XCTAssertFalse(keys.contains("effect"), "\(kind) must not push effect")
    }
  }
}
