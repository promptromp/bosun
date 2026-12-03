import XCTest

@testable import BosunCodec

final class CardModeTests: XCTestCase {
    let now = Date(timeIntervalSince1970: 1_790_000_000)

    func sighting(started: TimeInterval = 60, seen: TimeInterval = 60) -> CardSighting {
        CardSighting(activityId: "a", startedAt: now.addingTimeInterval(-started), seenAt: now.addingTimeInterval(-seen))
    }

    func testFutureDatedSightingNeverQuietens() {
        XCTAssertFalse(CardMode.showing(sighting(started: 60, seen: -1), now: now))
        XCTAssertFalse(CardMode.showing(sighting(started: -1, seen: 60), now: now))
        XCTAssertFalse(CardMode.showing(sighting(started: -3600, seen: -3600), now: now))
        XCTAssertTrue(CardMode.showing(sighting(started: 0, seen: 0), now: now))
    }

    func testSightingAfterNewIdResetsStart() {
        let old = CardSighting(activityId: "a", startedAt: now.addingTimeInterval(-7200), seenAt: now.addingTimeInterval(-60))
        let fresh = CardSighting.after(saw: "b", now: now, previous: old)
        XCTAssertEqual(fresh, CardSighting(activityId: "b", startedAt: now, seenAt: now))
        XCTAssertEqual(CardSighting.after(saw: "a", now: now, previous: nil),
                       CardSighting(activityId: "a", startedAt: now, seenAt: now))
    }

    func testSightingAfterSameIdUpdatesOnlySeenAt() {
        let old = CardSighting(activityId: "a", startedAt: now.addingTimeInterval(-7200), seenAt: now.addingTimeInterval(-60))
        let next = CardSighting.after(saw: "a", now: now, previous: old)
        XCTAssertEqual(next, CardSighting(activityId: "a", startedAt: old.startedAt, seenAt: now))
    }

    func testSightingAfterSameIdWithFutureStartRestarts() {
        // A start dated in the future is not trusted: begin again from now.
        let odd = CardSighting(activityId: "a", startedAt: now.addingTimeInterval(500), seenAt: now)
        XCTAssertEqual(CardSighting.after(saw: "a", now: now, previous: odd),
                       CardSighting(activityId: "a", startedAt: now, seenAt: now))
    }

    // MARK: the NSE's decision

    let on = CardSwitches(nse: true, bg: true, quietWhileCard: true)

    func nse(_ v: Variant = .active, _ sw: CardSwitches? = nil, _ sg: CardSighting?? = nil, _ c: Claimant? = nil) -> NSEDecision {
        CardMode.nseDecision(variant: v, switches: sw ?? on, sighting: sg ?? sighting(), now: now, claimant: c)
    }

    func testNSEWaitsForTheCardOnlyWhenEverythingPointsToQuiet() {
        XCTAssertEqual(nse(), .awaitCard)
    }

    func testBgSwitchOffNeverQuiet() {
        let off = CardSwitches(nse: true, bg: false, quietWhileCard: true)
        XCTAssertEqual(nse(.active, off), .alert)
        XCTAssertEqual(nse(.active, off, .some(sighting()), .cardAlerted), .alert)
    }

    func testCardModeOffAlertsAsUsual() {
        XCTAssertEqual(nse(.active, CardSwitches(nse: true, bg: true, quietWhileCard: false)), .alert)
    }

    func testNoOrStaleSightingAlertsWithoutWaiting() {
        XCTAssertEqual(nse(.active, nil, .some(nil)), .alertAndClaim)
        XCTAssertEqual(nse(.active, nil, .some(sighting(seen: 61 * 60))), .alertAndClaim)
        XCTAssertEqual(nse(.active, nil, .some(sighting(started: 8 * 3600 + 60))), .alertAndClaim)
        XCTAssertEqual(nse(.active, nil, .some(sighting(seen: -5))), .alertAndClaim)
    }

    func testOnlyAnAlertedCardMakesItPassive() {
        XCTAssertEqual(nse(.active, nil, nil, .cardAlerted), .passive)
        XCTAssertEqual(nse(.active, nil, nil, .cardPending), .awaitCard)
    }

    func after(_ r: ClaimResult, _ c: Claimant?) -> NSEDecision { CardMode.nseAfterClaim(result: r, claimant: c) }

    func testAfterTheWait() {
        XCTAssertEqual(after(.won, nil), .alert)
        XCTAssertEqual(after(.won, .notification), .alert)
        XCTAssertEqual(after(.lost, .cardAlerted), .passive)
        XCTAssertEqual(after(.lost, .cardPending), .alert)
        XCTAssertEqual(after(.lost, nil), .alert)
        XCTAssertEqual(after(.error, .cardAlerted), .alert)
        XCTAssertEqual(after(.error, nil), .alert)
    }

    func testTheWaitIsThreeSeconds() {
        XCTAssertEqual(CardMode.claimWait, 3)
    }

    func testNotificationClaimedAlerts() {
        XCTAssertEqual(nse(.active, nil, nil, .notification), .alert)
    }

    func testTimeSensitiveAndOthersNeverQuiet() {
        for v in [Variant.timeSensitive, .communication, .passive] {
            XCTAssertEqual(nse(v, nil, nil, .cardAlerted), .alert)
            XCTAssertEqual(nse(v), .alert)
        }
    }

    // MARK: the card's decision

    func claim(_ v: Variant = .active, _ sw: CardSwitches? = nil, live: Bool = true, willShow: Bool = true,
               waiting: Bool = true, askAnswered: Bool = false, sameAnswered: Bool = false) -> Bool {
        CardMode.cardShouldClaim(variant: v, switches: sw ?? on, cardLive: live, willShow: willShow,
                                 stillWaiting: waiting, askAnswered: askAnswered, sameAsAnsweredCard: sameAnswered)
    }

    func testCardClaimsOnlyForALiveCardShowingAWaitingOrdinaryRequest() {
        XCTAssertTrue(claim())
        XCTAssertFalse(claim(.timeSensitive))
        XCTAssertFalse(claim(.active, CardSwitches(nse: true, bg: false, quietWhileCard: true)))
        XCTAssertFalse(claim(.active, CardSwitches(nse: true, bg: true, quietWhileCard: false)))
        XCTAssertFalse(claim(live: false))
        XCTAssertFalse(claim(willShow: false))
        XCTAssertFalse(claim(waiting: false))
    }

    func testAnsweredCards() {
        // A new request over a card that shows an earlier answered one: claims.
        XCTAssertTrue(claim(sameAnswered: false))
        // The card already shows this request, answered: does not.
        XCTAssertFalse(claim(sameAnswered: true))
        // This request was answered already: does not.
        XCTAssertFalse(claim(askAnswered: true))
    }

    // MARK: unknown variants (item 10)

    func testAnUnknownVariantIsNeverQuietened() {
        XCTAssertEqual(nse(.unknown), .alert)
        XCTAssertEqual(nse(.unknown, nil, nil, .cardAlerted), .alert)
        XCTAssertFalse(claim(.unknown))
    }

    // MARK: the card records its alert only when it knows it went out (item 1)

    func testCardMarksAlertedOnlyWhenWonUncancelledAndStillLive() {
        XCTAssertTrue(CardMode.cardMayMarkAlerted(claim: .won, cancelled: false, cardStillLive: true))
        XCTAssertFalse(CardMode.cardMayMarkAlerted(claim: .won, cancelled: true, cardStillLive: true),
                       "the update was cut short by its timeout")
        XCTAssertFalse(CardMode.cardMayMarkAlerted(claim: .won, cancelled: false, cardStillLive: false),
                       "the card ended under the update")
        XCTAssertFalse(CardMode.cardMayMarkAlerted(claim: .error, cancelled: false, cardStillLive: true),
                       "a claim that could not be judged: the card alerts, and so does the notification")
        XCTAssertFalse(CardMode.cardMayMarkAlerted(claim: .lost, cancelled: false, cardStillLive: true))
        XCTAssertFalse(CardMode.cardMayMarkAlerted(claim: nil, cancelled: false, cardStillLive: true))
    }

    func testRestampedKeepsTheContentAndMovesTheStamp() {
        let ask = Ask(askId: "a1", title: "t", body: "b", variant: .active, window: "ci", category: AskCategory.decide,
                      sentAt: now.addingTimeInterval(-60), deployment: "home")
        let shown = CardState.waiting(ask, by: "nse", at: now.addingTimeInterval(-30))
        let again = shown.restamped(by: "bg", at: now)
        XCTAssertEqual(again.updatedAt, now)
        XCTAssertEqual(again.updatedBy, "bg")
        XCTAssertNotEqual(again, shown, "an alerting update never sends the very state the card already has")
        var back = again
        back.updatedAt = shown.updatedAt
        back.updatedBy = shown.updatedBy
        XCTAssertEqual(back, shown)
    }

    func testOldCardSwitchesDecode() throws {
        let s = try JSONDecoder().decode(CardSwitches.self, from: Data(#"{"nse":false,"bg":true}"#.utf8))
        XCTAssertFalse(s.nse)
        XCTAssertTrue(s.bg)
        XCTAssertFalse(s.quietWhileCard)
        XCTAssertEqual(CardSwitches(), CardSwitches(nse: true, bg: true, quietWhileCard: false))
    }

    func testNotificationMatch() {
        let delivered: [(id: String, askId: String?)] = [("n1", "ask-1"), ("n2", "ask-2"), ("n3", nil), ("n4", "ask-1")]
        XCTAssertEqual(NotificationMatch.ids(delivered, askId: "ask-1"), ["n1", "n4"])
    }

    func testMacFreshness() {
        XCTAssertTrue(MacFreshness.fresh(reportedAt: now.addingTimeInterval(-899), now: now))
        XCTAssertFalse(MacFreshness.fresh(reportedAt: now.addingTimeInterval(-901), now: now))
    }
}
