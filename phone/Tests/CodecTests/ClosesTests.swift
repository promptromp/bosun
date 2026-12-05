import CloudKit
import XCTest

@testable import BosunCodec

/// The Closes record (one per Mac, the default zone), the closed-requests map the phone keeps from it and the Mac
/// records, and what a background read of them says to iOS.
final class ClosesTests: XCTestCase {
  private let when = Date(timeIntervalSince1970: 1_796_380_000)

  private func mac(_ name: String, at seconds: TimeInterval, closed: [String]) -> MacRecord {
    MacRecord(
      deployment: name, reportedAt: when.addingTimeInterval(seconds), status: MacStatus(closed: closed))
  }

  private func closes(_ name: String, at seconds: TimeInterval, closed: [String]) -> MacCloses {
    MacCloses(
      deployment: name, savedAt: when.addingTimeInterval(seconds),
      closed: Dictionary(uniqueKeysWithValues: closed.map { ($0, when) }))
  }

  // MARK: The record

  func testClosesRecordRoundTrip() throws {
    let record = MacCloses(
      deployment: "acme-laptop", savedAt: when,
      closed: [
        "toolu-1:4242:s": when.addingTimeInterval(-60), "toolu-2:4243:s": when.addingTimeInterval(-0.25),
      ])
    let ckRecord = RecordCodec.record(record)
    XCTAssertEqual(ckRecord.recordType, "Closes")
    XCTAssertEqual(ckRecord.recordID.recordName, "closes-acme-laptop")
    XCTAssertEqual(MacCloses.recordName("acme-laptop"), "closes-acme-laptop")
    XCTAssertEqual(
      ckRecord.recordID.zoneID.zoneName, CKRecordZone.ID.defaultZoneName,
      "never a custom zone: the alerting database subscription would fire")
    XCTAssertEqual(ckRecord["deployment"] as? String, "acme-laptop")
    XCTAssertEqual(ckRecord["savedAt"] as? Date, when)
    XCTAssertEqual(Set(ckRecord.allKeys()), ["deployment", "savedAt", "closed"])
    let decoded = try XCTUnwrap(RecordCodec.closes(ckRecord))
    XCTAssertEqual(decoded.deployment, "acme-laptop")
    XCTAssertEqual(decoded.savedAt, when)
    XCTAssertEqual(Set(decoded.closed.keys), ["toolu-1:4242:s", "toolu-2:4243:s"])
    let closedAt = try XCTUnwrap(decoded.closed["toolu-2:4243:s"])
    XCTAssertEqual(
      closedAt.timeIntervalSince1970, when.addingTimeInterval(-0.25).timeIntervalSince1970, accuracy: 0.001)
  }

  func testClosedFieldIsSortedJSONWithISODates() {
    let json = MacCloses.closedJSON(["b": when, "a": when])
    XCTAssertEqual(json, #"{"a":"2026-12-04T10:26:40.000Z","b":"2026-12-04T10:26:40.000Z"}"#)
    XCTAssertEqual(MacCloses.closedJSON([:]), "{}")
  }

  func testClosedFieldIsReadLeniently() {
    XCTAssertEqual(MacCloses.decodeClosed("not json"), [:])
    XCTAssertEqual(MacCloses.decodeClosed(#"["a"]"#), [:], "not an object")
    let read = MacCloses.decodeClosed(#"{"a":"2026-12-04T10:26:40Z","b":"yesterday","c":7}"#)
    XCTAssertEqual(read, ["a": when], "an entry whose time doesn't read is dropped, the rest kept")
  }

  func testClosesRecordNeedsItsTypeDeploymentAndTime() {
    let other = CKRecord(recordType: "Mac", recordID: CKRecord.ID(recordName: "closes-x"))
    other["deployment"] = "x"
    other["savedAt"] = when
    XCTAssertNil(RecordCodec.closes(other))
    let noTime = CKRecord(recordType: "Closes", recordID: CKRecord.ID(recordName: "closes-x"))
    noTime["deployment"] = "x"
    XCTAssertNil(RecordCodec.closes(noTime))
    let noList = CKRecord(recordType: "Closes", recordID: CKRecord.ID(recordName: "closes-x"))
    noList["deployment"] = "x"
    noList["savedAt"] = when
    XCTAssertEqual(RecordCodec.closes(noList)?.closed, [:], "a missing list reads as none")
  }

  // MARK: The closed map: per Mac, the newer of its Mac and Closes records

  func testNoClosesRecordKeepsTheMacRecordsList() {
    let store = ClosedSources.store(macs: [mac("acme-laptop", at: 0, closed: ["a"])], closes: [])
    XCTAssertEqual(store, ["acme-laptop|a": "acme-laptop"])
    XCTAssertEqual(
      store, MacRows.closedMap([mac("acme-laptop", at: 0, closed: ["a"])]), "the same map as before Closes")
  }

  func testANewerClosesRecordAddsWhatTheMacRecordHasNotSaidYet() {
    let store = ClosedSources.store(
      macs: [mac("acme-laptop", at: 0, closed: ["a"])],
      closes: [closes("acme-laptop", at: 1, closed: ["a", "b"])])
    XCTAssertEqual(Set(store.keys), ["acme-laptop|a", "acme-laptop|b"])
  }

  func testAReopenedRequestLeavesTheMap() {
    // The relay listed `b` again: it saved its Closes record without it, the Mac record still has it.
    let store = ClosedSources.store(
      macs: [mac("acme-laptop", at: 0, closed: ["a", "b"])],
      closes: [closes("acme-laptop", at: 1, closed: ["a"])])
    XCTAssertEqual(Set(store.keys), ["acme-laptop|a"], "never a union, which would hide an open request")
  }

  func testAStaleClosesRecordLosesToANewerMacRecord() {
    // A relay that stopped writing Closes (an older version again) still saves its Mac record.
    let store = ClosedSources.store(
      macs: [mac("acme-laptop", at: 600, closed: ["c"])],
      closes: [closes("acme-laptop", at: 0, closed: ["a", "b"])])
    XCTAssertEqual(Set(store.keys), ["acme-laptop|c"])
  }

  func testATieGoesToTheClosesRecord() {
    let store = ClosedSources.store(
      macs: [mac("acme-laptop", at: 0, closed: [])], closes: [closes("acme-laptop", at: 0, closed: ["a"])])
    XCTAssertEqual(Set(store.keys), ["acme-laptop|a"])
  }

  func testEachMacIsDecidedOnItsOwn() {
    let store = ClosedSources.store(
      macs: [mac("acme-laptop", at: 0, closed: ["a"]), mac("home", at: 0, closed: ["h"])],
      closes: [closes("acme-laptop", at: 1, closed: ["a", "b"]), closes("attic", at: 0, closed: ["t"])])
    XCTAssertEqual(
      store,
      ["acme-laptop|a": "acme-laptop", "acme-laptop|b": "acme-laptop", "home|h": "home", "attic|t": "attic"],
      "a Mac with only a Closes record counts it")
  }

  func testNamesAreCleanedAsTheMacRecordsAre() {
    let store = ClosedSources.store(
      macs: [mac(" acme|laptop ", at: 0, closed: ["a"])],
      closes: [closes("acme|laptop", at: 1, closed: ["b"])])
    XCTAssertEqual(store, ["acme/laptop|b": "acme/laptop"])
  }

  func testTheWholeMapIsTheSameWhoeverComputesIt() {
    // The closes push merges, then the app's own read of the Macs writes the map whole: nothing it merged is lost.
    let macs = [mac("acme-laptop", at: 0, closed: ["a"])]
    let records = [closes("acme-laptop", at: 1, closed: ["a", "b"])]
    let background = ClosedSources.store(macs: macs, closes: records)
    let foreground = ClosedSources.store(macs: macs, closes: records)
    XCTAssertEqual(background, foreground)
  }

  func testWithoutTheMacRecordsTheClosesAreOnlyAdded() {
    let store = ClosedSources.adding(
      closes: [closes("acme-laptop", at: 1, closed: ["b"])],
      to: ["home|h": "home", "acme-laptop|a": "acme-laptop"])
    XCTAssertEqual(
      store, ["home|h": "home", "acme-laptop|a": "acme-laptop", "acme-laptop|b": "acme-laptop"],
      "a reopen waits for the next whole read")
  }

  func testNewestRecordPerMacWins() {
    let older = closes("acme-laptop", at: 0, closed: ["a"])
    let pushed = closes("acme-laptop", at: 5, closed: ["a", "b"])
    XCTAssertEqual(ClosedSources.newest([older, pushed, closes("home", at: 0, closed: [])]).count, 2)
    XCTAssertEqual(
      ClosedSources.newest([pushed, older]).first?.closed.count, 2, "the pushed copy beats a lagging query")
  }

  // MARK: What a background read says to iOS

  func testOutcomeResult() {
    XCTAssertEqual(
      ClosesOutcome(macsRead: true, closesRead: true, records: 1, closed: 2, added: 1).result, .newData)
    XCTAssertEqual(
      ClosesOutcome(macsRead: true, closesRead: true, records: 1, closed: 2, added: 0).result, .noData)
    XCTAssertEqual(
      ClosesOutcome(macsRead: false, closesRead: true, records: 1, closed: 1, added: 1).result, .newData)
    XCTAssertEqual(
      ClosesOutcome(macsRead: true, closesRead: false, records: 0, closed: 1, added: 0).result, .failed)
    XCTAssertEqual(ClosesOutcome.notRead.result, .noData, "nothing asked of iCloud (no container)")
    XCTAssertEqual(ClosesOutcome.timedOut.result, .failed)
  }

  func testOutcomeDetail() {
    XCTAssertEqual(
      ClosesOutcome(macsRead: true, closesRead: true, records: 2, closed: 3, added: 1).detail,
      "closes=ok records=2 closed=3 added=1")
    XCTAssertEqual(
      ClosesOutcome(macsRead: false, closesRead: true, records: 1, closed: 1, added: 0).detail,
      "closes=macs-failed records=1 closed=1 added=0")
    XCTAssertEqual(
      ClosesOutcome(macsRead: true, closesRead: false, records: 0, closed: 1, added: 0).detail,
      "closes=closes-failed records=0 closed=1 added=0")
    XCTAssertEqual(ClosesOutcome.notRead.detail, "closes=none")
    XCTAssertEqual(ClosesOutcome.timedOut.detail, "closes=timeout")
  }

  func testAddedCountsOnlyNewKeys() {
    XCTAssertEqual(ClosedSources.added(before: ["m|a": "m"], after: ["m|a": "m", "m|b": "m"]), 1)
    XCTAssertEqual(ClosedSources.added(before: ["m|a": "m", "m|b": "m"], after: ["m|a": "m"]), 0)
  }

  func testClosedAskIdsForNotifications() {
    XCTAssertEqual(ClosedSources.askIds(["m|a": "m", "home|b|c": "home"]), ["a", "b|c"])
  }

  func testNotificationsOfAnyClosedRequestMatch() {
    let delivered: [(id: String, askId: String?)] = [("n1", "a"), ("n2", "b"), ("n3", nil), ("n4", "a")]
    XCTAssertEqual(NotificationMatch.ids(delivered, askIds: ["a", "z"]), ["n1", "n4"])
    XCTAssertEqual(NotificationMatch.ids(delivered, askIds: []), [])
  }

  // MARK: Which background push it is

  func testSilentRoute() {
    XCTAssertEqual(SilentRoute.of("bosun-closes-silent-v1"), .closes)
    XCTAssertEqual(SilentRoute.of("bosun-ask-silent-asks-v1"), .asks)
    XCTAssertEqual(SilentRoute.of("bosun-ask-silent-v1"), .asks)
    XCTAssertEqual(SilentRoute.of("bosun-db-v1"), .other)
    XCTAssertEqual(SilentRoute.of(nil), .other)
    XCTAssertFalse(SubscriptionIDs.silentAll.contains(SubscriptionIDs.closes), "the asks path parses an Ask")
  }
}
