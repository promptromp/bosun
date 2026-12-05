import XCTest

@testable import BosunCodec

/// A request that reaches the phone late arrives quietly with its own text; a push with nothing new behind it
/// arrives quietly; only a fetch that failed keeps the generic alert.
final class LatenessTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)

  func ago(_ seconds: TimeInterval) -> Date { now.addingTimeInterval(-seconds) }

  func testLateIsPastTenMinutes() {
    XCTAssertEqual(Lateness.after, 600)
    XCTAssertFalse(Lateness.isLate(sentAt: ago(5), now: now))
    XCTAssertFalse(Lateness.isLate(sentAt: ago(600), now: now))
    XCTAssertTrue(Lateness.isLate(sentAt: ago(601), now: now))
    XCTAssertFalse(Lateness.isLate(sentAt: nil, now: now), "when in doubt, alert")
    let ahead = now.addingTimeInterval(30)
    XCTAssertFalse(Lateness.isLate(sentAt: ahead, now: now), "a Mac's clock a little ahead")
  }

  func testAFreshRequestAlertsWithItsOwnText() {
    let delivery = Delivery.of(fetch: .found, sentAt: ago(3), now: now)
    XCTAssertEqual(delivery, .alert)
    XCTAssertFalse(delivery.quiet)
    XCTAssertFalse(delivery.generic)
  }

  func testALateRequestIsQuietWithItsOwnText() {
    let delivery = Delivery.of(fetch: .found, sentAt: ago(6 * 3600 + 45 * 60), now: now)
    XCTAssertEqual(delivery, .late)
    XCTAssertTrue(delivery.quiet)
    XCTAssertFalse(delivery.generic)
    XCTAssertEqual(Delivery.of(fetch: .found, sentAt: nil, now: now), .alert, "an unknown sentAt is not late")
  }

  func testNothingNewIsQuietAndAFailedFetchAlerts() {
    let nothing = Delivery.of(fetch: .nothingNew, sentAt: nil, now: now)
    XCTAssertEqual(nothing, .nothingNew)
    XCTAssertTrue(nothing.quiet)
    XCTAssertTrue(nothing.generic)
    let failed = Delivery.of(fetch: .failed, sentAt: nil, now: now)
    XCTAssertEqual(failed, .fetchFailed)
    XCTAssertFalse(failed.quiet, "a real request may be behind it")
    XCTAssertTrue(failed.generic)
  }

  /// 2026-12-05: the relay created two proposals whose sentAt was 6¾ hours back; the extension dropped both as
  /// stale and showed the loud "bosun needs you", and the card alerted for both.
  func testTwoLateProposalsInOneFetchArriveQuietlyOneByOne() {
    func ask(_ id: String, _ sentAt: Date) -> Ask {
      Ask(
        askId: id, title: "Approve \(id)", body: "b", variant: .active, window: "orchestrator",
        category: AskCategory.decide, sentAt: sentAt)
    }
    let sent = ago(6 * 3600 + 45 * 60)
    let fetched = [ask("proposal:a", sent), ask("proposal:b", sent.addingTimeInterval(1))]
    let (first, left) = PendingPick.take(pending: [], new: fetched, isGone: { _ in false })
    XCTAssertEqual(first?.askId, "proposal:b")
    XCTAssertEqual(Delivery.of(fetch: .found, sentAt: first?.sentAt, now: now), .late)
    let (second, rest) = PendingPick.take(pending: left, new: [], isGone: { _ in false })
    XCTAssertEqual(second?.askId, "proposal:a")
    XCTAssertEqual(Delivery.of(fetch: .found, sentAt: second?.sentAt, now: now), .late)
    XCTAssertEqual(rest, [])
    let card = CardClaimFacts(
      cardLive: true, willShow: true, stillWaiting: true, askAnswered: false, sameAsAnsweredCard: false,
      late: Lateness.isLate(sentAt: sent, now: now))
    XCTAssertFalse(
      CardMode.cardShouldClaim(
        variant: .active, switches: CardSwitches(nse: true, bg: true, quietWhileCard: true), card: card))
  }

  func testAFreshRequestIsTakenBeforeABacklog() {
    func ask(_ id: String, _ seconds: TimeInterval) -> Ask {
      Ask(
        askId: id, title: id, body: "", variant: .active, window: "w", category: AskCategory.decide,
        sentAt: ago(seconds))
    }
    let backlog = [ask("old1", 3 * 3600), ask("old2", 2 * 3600)]
    let (shown, left) = PendingPick.take(pending: backlog, new: [ask("fresh", 2)], isGone: { _ in false })
    XCTAssertEqual(shown?.askId, "fresh")
    XCTAssertEqual(left.map(\.askId), ["old2", "old1"])
    let (next, _) = PendingPick.take(pending: left, new: [], isGone: { _ in false })
    XCTAssertEqual(Delivery.of(fetch: .found, sentAt: next?.sentAt, now: now), .late)
  }
}
