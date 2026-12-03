import CloudKit
import XCTest

@testable import BosunCodec

final class CodecTests: XCTestCase {
    let when = Date(timeIntervalSince1970: 1_790_000_000.25)

    func testAskRoundTripsThroughCKRecord() {
        let ask = Ask(askId: "ask-1", title: "Merge?", body: "PR 12 is green", variant: .communication,
                      window: "orchestrator", category: AskCategory.decideAuth, sentAt: when)
        let r = RecordCodec.record(ask)
        XCTAssertEqual(r.recordType, "Ask")
        XCTAssertEqual(r.recordID.recordName, "ask-1")
        XCTAssertEqual(r["meta"] as? String, "v2|communication|orchestrator|ASK_DECIDE_AUTH|default")
        XCTAssertEqual(RecordCodec.ask(r), ask)
    }

    func testAnswerAndEventRoundTrip() {
        let a = Answer(id: "u1", askId: "ask-1", text: "yes", via: "siri-reply", at: when, locked: true, source: "intents")
        let ar = RecordCodec.record(a)
        XCTAssertEqual(ar["locked"] as? Int64, 1)
        XCTAssertEqual(RecordCodec.answer(ar), a)
        XCTAssertNil(RecordCodec.event(ar), "an Answer record is not an Event")

        let e = Event(id: "u2", name: "nse-received", detail: "latencyMs=900", at: when, source: "notify", locked: false)
        let er = RecordCodec.record(e)
        XCTAssertEqual(er["locked"] as? Int64, 0)
        XCTAssertEqual(RecordCodec.event(er), e)
        XCTAssertEqual(RecordCodec.record(Outgoing.event(e)).recordID.recordName, "u2")
    }

    func testAskFallsBackToMetaWhenFieldsAreMissing() {
        let r = CKRecord(recordType: "Ask", recordID: CKRecord.ID(recordName: "ask-2"))
        r["meta"] = "v1|timeSensitive|ci|ASK_DECIDE"
        let ask = RecordCodec.ask(r)
        XCTAssertEqual(ask?.askId, "ask-2")
        XCTAssertEqual(ask?.variant, .timeSensitive)
        XCTAssertEqual(ask?.window, "ci")
    }

    func testAnUnknownOrMissingVariantReadsAsUnknownFromEverySource() {
        // The record's own field, then meta's: either unknown, and none at all, is `.unknown` (item 10).
        let field = CKRecord(recordType: "Ask", recordID: CKRecord.ID(recordName: "ask-u1"))
        field["variant"] = "critical"
        field["meta"] = "v2|active|ci|ASK_DECIDE|home"
        XCTAssertEqual(RecordCodec.ask(field)?.variant, .unknown)
        let meta = CKRecord(recordType: "Ask", recordID: CKRecord.ID(recordName: "ask-u2"))
        meta["meta"] = "v2|critical|ci|ASK_DECIDE|home"
        XCTAssertEqual(RecordCodec.ask(meta)?.variant, .unknown)
        XCTAssertEqual(RecordCodec.ask(CKRecord(recordType: "Ask", recordID: CKRecord.ID(recordName: "ask-u3")))?.variant,
                       .unknown)
        XCTAssertEqual(PushCodec.parse(fields: ["meta": "v2|critical|ci|ASK_DECIDE|home"], recordName: "u4").meta?.variant,
                       .unknown)
        // It survives the App Group's JSON caches.
        let ask = Ask(askId: "u5", title: "t", body: "b", variant: .unknown, window: "w", category: AskCategory.decide,
                      sentAt: when)
        XCTAssertEqual(try JSONLines.decoder().decode(Ask.self, from: JSONLines.encoder().encode(ask)).variant, .unknown)
    }

    func testMetaPacksAndRejectsGarbage() {
        let m = AskMeta(variant: .passive, window: "a|b", category: AskCategory.decide)
        XCTAssertEqual(m.packed, "v2|passive|a/b|ASK_DECIDE|default")
        XCTAssertEqual(AskMeta(packed: m.packed), AskMeta(variant: .passive, window: "a/b", category: "ASK_DECIDE"))
        XCTAssertEqual(AskMeta(packed: "v1|passive|w|ASK_DECIDE")?.deployment, "default", "build 4's v1 still parses")
        XCTAssertNil(AskMeta(packed: "v2|passive|w|ASK_DECIDE"), "v2 needs its fifth part")
        XCTAssertNil(AskMeta(packed: "v3|passive|w|ASK_DECIDE|x"))
        XCTAssertNil(AskMeta(packed: "nonsense"))
        XCTAssertNil(AskMeta(packed: nil))
        XCTAssertEqual(AskMeta(packed: "v1|bogus||NOPE"), AskMeta(variant: .unknown, window: "bosun", category: "ASK_DECIDE"))
    }

    func testPushParseReportsWhatIsMissing() {
        let full = PushCodec.parse(fields: ["meta": "v1|communication|orchestrator|ASK_DECIDE", "sentAt": when],
                                   recordName: "ask-3")
        XCTAssertEqual(full.askId, "ask-3")
        XCTAssertEqual(full.meta?.variant, .communication)
        XCTAssertEqual(full.sentAt, when)
        XCTAssertEqual(full.missing, [])

        let empty = PushCodec.parse(fields: nil, recordName: nil)
        XCTAssertEqual(empty.missing, ["recordID", "meta", "sentAt"])
    }

    func testLenientDateForms() {
        XCTAssertEqual(PushCodec.lenientDate(when), when)
        XCTAssertEqual(PushCodec.lenientDate(NSNumber(value: 800_000_000.0)), Date(timeIntervalSinceReferenceDate: 800_000_000))
        XCTAssertEqual(PushCodec.lenientDate("2026-09-21T12:00:00Z"), ISO.parse("2026-09-21T12:00:00.000Z"))
        XCTAssertNil(PushCodec.lenientDate("yesterday"))
        XCTAssertNil(PushCodec.lenientDate(nil))
        XCTAssertEqual(PushCodec.latencyMs(sentAt: when, now: when.addingTimeInterval(1.2345)), 1235)
    }

    func testJSONLinesRoundTripAndSkipTornLines() throws {
        let a = Answer(id: "u1", askId: "ask-1", text: "ship it", via: "action-text", at: when, locked: false, source: "app")
        let e = Event(id: "u2", name: "intent-run", detail: "AnswerBosun", at: when, source: "app", locked: true)
        let text = try [LogLine(answer: a), LogLine(event: e)].map { try JSONLines.line($0) }.joined(separator: "\n")
            + "\n{\"kind\":\"ev"
        XCTAssertFalse(try JSONLines.line(LogLine(answer: a)).contains("\n"), "one record, one line")
        let back = JSONLines.decodeAll(LogLine.self, from: text)
        XCTAssertEqual(back, [LogLine(answer: a), LogLine(event: e)])
        XCTAssertEqual(back[0].via, "action-text")
    }

    func testOutgoingIsCodable() throws {
        let o = Outgoing.answer(Answer(id: "u9", askId: "a", text: "t", via: "in-app", at: when, locked: false, source: "app"))
        let data = try JSONLines.encoder().encode(o)
        XCTAssertEqual(try JSONLines.decoder().decode(Outgoing.self, from: data), o)
        XCTAssertEqual(o.recordName, "u9")
    }

    func testVariantAndCategoryAreLenient() {
        XCTAssertEqual(Variant(lenient: "timeSensitive"), .timeSensitive)
        // Unknown or missing: presented as an ordinary request, but never quietened by card mode (item 10).
        XCTAssertEqual(Variant(lenient: "loud"), .unknown)
        XCTAssertEqual(Variant(lenient: nil), .unknown)
        XCTAssertEqual(Variant(lenient: "active"), .active)
        XCTAssertEqual(AskCategory.lenient("ASK_DECIDE_AUTH"), "ASK_DECIDE_AUTH")
        XCTAssertEqual(AskCategory.lenient("OTHER"), "ASK_DECIDE")
        XCTAssertTrue(Ask.newId(now: when).hasPrefix("ask-1790000000-"))
    }

    /// On the device a pushed sentAt was a bare number of seconds since 2001-01-01; read as
    /// Unix seconds it gave latencyMs=978307201299 for a push that took 1299 ms.
    func testPushedNumberIsSecondsSinceReferenceDate() {
        let sent = Date(timeIntervalSince1970: 1_790_000_000)
        let now = sent.addingTimeInterval(1.299)
        let pushed = NSNumber(value: sent.timeIntervalSinceReferenceDate)
        let parsed = PushCodec.parse(fields: ["sentAt": pushed, "meta": "v1|active|w|ASK_DECIDE"], recordName: "a")
        XCTAssertEqual(PushCodec.latencyMs(sentAt: parsed.sentAt!, now: now), 1299)
        // The old reading, as Unix seconds, reproduces the device's figure.
        let misread = Date(timeIntervalSince1970: pushed.doubleValue)
        XCTAssertEqual(PushCodec.latencyMs(sentAt: misread, now: now), 978_307_201_299)
    }

    func testAskRecordInAsksZone() {
        let ask = Ask(askId: "ask-z", title: "t", body: "b", variant: .active, window: "w",
                      category: AskCategory.decide, sentAt: when)
        XCTAssertEqual(RecordCodec.record(ask).recordID.zoneID.zoneName, CKRecordZone.ID.defaultZoneName)
        let r = RecordCodec.record(ask, zone: AsksZone.id)
        XCTAssertEqual(r.recordID.zoneID.zoneName, "Asks")
        XCTAssertEqual(r.recordID.recordName, "ask-z")
        XCTAssertEqual(RecordCodec.ask(r), ask)
    }

    func testSubscriptionsAreFixedAndShaped() {
        let q = Subscriptions.query()
        XCTAssertEqual(q.subscriptionID, "bosun-ask-created-v1")
        XCTAssertEqual(q.notificationInfo?.desiredKeys, ["meta", "sentAt"])
        XCTAssertEqual(q.notificationInfo?.alertLocalizationArgs, ["body"])
        let d = Subscriptions.database()
        XCTAssertEqual(d.subscriptionID, "bosun-db-v1")
        let z = Subscriptions.zone()
        XCTAssertEqual(z.subscriptionID, "bosun-zone-asks-v1")
        XCTAssertEqual(z.zoneID.zoneName, "Asks")
        for info in [d.notificationInfo, z.notificationInfo] {
            XCTAssertEqual(info?.title, "bosun")
            XCTAssertEqual(info?.alertBody, "bosun needs you")
            XCTAssertEqual(info?.soundName, "default")
            XCTAssertEqual(info?.category, "ASK_DECIDE")
            XCTAssertEqual(info?.shouldSendMutableContent, true)
        }
        XCTAssertEqual(SubscriptionKind.allCases.map { Subscriptions.make($0).subscriptionID },
                       ["bosun-ask-created-v1", "bosun-db-v1", "bosun-zone-asks-v1", "bosun-ask-silent-v1",
                        "bosun-ask-silent-asks-v1"])
    }

    func testPendingPickTakesNewestAndKeepsTheRest() {
        func ask(_ id: String, _ ago: TimeInterval) -> Ask {
            Ask(askId: id, title: id, body: "", variant: .active, window: "w", category: "ASK_DECIDE",
                sentAt: when.addingTimeInterval(-ago))
        }
        let (shown, left) = PendingPick.take(pending: [ask("old", 30)], new: [ask("new", 1), ask("mid", 10)], now: when)
        XCTAssertEqual(shown?.askId, "new")
        XCTAssertEqual(left.map(\.askId), ["mid", "old"])
        let (next, rest) = PendingPick.take(pending: left, new: [], now: when)
        XCTAssertEqual(next?.askId, "mid")
        XCTAssertEqual(rest.map(\.askId), ["old"])
        let (none, empty) = PendingPick.take(pending: [ask("stale", 3600)], new: [], now: when)
        XCTAssertNil(none, "older than ten minutes is dropped")
        XCTAssertEqual(empty, [])
        XCTAssertEqual(PendingPick.take(pending: [ask("a", 5)], new: [ask("a", 5)], now: when).1, [], "de-duplicated by askId")
        XCTAssertEqual(PendingPick.newer(ask("x", 5), ask("y", 50))?.askId, "x")
        XCTAssertEqual(PendingPick.newer(nil, ask("y", 50))?.askId, "y")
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

    func testDeploymentTravelsInMetaAndAnswers() {
        let ask = Ask(askId: "ask-d", title: "t", body: "b", variant: .timeSensitive, window: "ci",
                      category: AskCategory.decide, sentAt: when, deployment: "work-laptop")
        let r = RecordCodec.record(ask)
        XCTAssertEqual(r["meta"] as? String, "v2|timeSensitive|ci|ASK_DECIDE|work-laptop")
        XCTAssertNil(r["deployment"], "an Ask needs no new field: the deployment rides in meta")
        XCTAssertEqual(RecordCodec.ask(r)?.deployment, "work-laptop")
        XCTAssertEqual(PushCodec.parse(fields: ["meta": r["meta"]!], recordName: "ask-d").meta?.deployment, "work-laptop")

        let a = Answer(id: "u", askId: "ask-d", text: "ok", via: "in-app", at: when, locked: false, source: "app",
                       deployment: "work-laptop")
        XCTAssertEqual(RecordCodec.record(a)["deployment"] as? String, "work-laptop")
        XCTAssertEqual(RecordCodec.answer(RecordCodec.record(a)), a)
        XCTAssertNil(RecordCodec.legacyRecord(a)["deployment"], "for a Production schema without the field")
        XCTAssertEqual(RecordCodec.answer(RecordCodec.legacyRecord(a))?.deployment, "default")
        XCTAssertEqual(Deployment.clean("  a|b  "), "a/b")
        XCTAssertEqual(Deployment.clean(""), "default")
    }

    func testCachesWrittenBeforeDeploymentsStillDecode() throws {
        let old = #"{"askId":"a","title":"t","body":"b","variant":"active","window":"w","category":"ASK_DECIDE","sentAt":"2026-12-01T10:00:00Z"}"#
        XCTAssertEqual(try JSONLines.decoder().decode(Ask.self, from: Data(old.utf8)).deployment, "default")
        let oldAnswer = #"{"answer":{"_0":{"id":"u","askId":"a","text":"t","via":"in-app","at":"2026-12-01T10:00:00Z","locked":false,"source":"app"}}}"#
        guard case .answer(let a) = try JSONLines.decoder().decode(Outgoing.self, from: Data(oldAnswer.utf8)) else {
            return XCTFail("not an answer")
        }
        XCTAssertEqual(a.deployment, "default")
    }

    func testPendingPickSkipsAsksAnotherPushShowed() {
        let a = Ask(askId: "x", title: "", body: "", variant: .active, window: "w", category: "ASK_DECIDE", sentAt: when)
        XCTAssertNil(PendingPick.take(pending: [], new: [a], now: when, shown: ["x"]).0)
    }

    // MARK: Build 9

    func testSilentSubscriptionIsContentAvailableOnly() {
        let s = Subscriptions.silent()
        XCTAssertEqual(s.subscriptionID, "bosun-ask-silent-v1")
        XCTAssertEqual(s.recordType, "Ask")
        XCTAssertTrue(s.querySubscriptionOptions.contains(.firesOnRecordCreation))
        let info = s.notificationInfo
        XCTAssertEqual(info?.shouldSendContentAvailable, true)
        XCTAssertEqual(info?.shouldSendMutableContent, false)
        XCTAssertNil(info?.title)
        XCTAssertNil(info?.alertBody)
        XCTAssertNil(info?.alertLocalizationKey)
        XCTAssertNil(info?.titleLocalizationKey)
        XCTAssertNil(info?.soundName)
        XCTAssertNil(info?.category)
        XCTAssertLessThanOrEqual(info?.desiredKeys?.count ?? 0, 3, "CloudKit sends at most three desiredKeys")
        XCTAssertNil(s.zoneID)
        XCTAssertEqual(SubscriptionKind.allCases.filter(\.needsAsksZone), [.database, .zone, .silentAsks],
                       "only the kinds scoped to the Asks zone create it")
        let z = Subscriptions.make(.silentAsks) as? CKQuerySubscription
        XCTAssertEqual(z?.subscriptionID, "bosun-ask-silent-asks-v1")
        XCTAssertEqual(z?.zoneID?.zoneName, "Asks")
        XCTAssertEqual(z?.notificationInfo?.shouldSendContentAvailable, true)
        XCTAssertNil(z?.notificationInfo?.alertBody)
        XCTAssertEqual(SubscriptionIDs.silentAll, ["bosun-ask-silent-v1", "bosun-ask-silent-asks-v1"])
    }

    func testMetaV3OnlyWhenTheDonationIsNotV1() {
        let plain = AskMeta(variant: .communication, window: "orchestrator", category: AskCategory.decide,
                            deployment: "work")
        XCTAssertEqual(plain.packed, "v2|communication|orchestrator|ASK_DECIDE|work", "build 8 still reads it")
        for d in DonationVariant.allCases where d != .v1 {
            var m = plain
            m.donation = d
            XCTAssertEqual(m.packed, "v3|communication|orchestrator|ASK_DECIDE|work|\(d.rawValue)")
            XCTAssertEqual(AskMeta(packed: m.packed), m)
        }
        XCTAssertEqual(AskMeta(packed: "v3|active|w|ASK_DECIDE|work|bogus")?.donation, .v1, "unknown reads as v1")
        XCTAssertNil(AskMeta(packed: "v3|active|w|ASK_DECIDE|work"), "v3 needs its sixth part")
        XCTAssertEqual(AskMeta(packed: "v2|active|w|ASK_DECIDE|work")?.donation, .v1)

        let ask = Ask(askId: "a", title: "T", body: "B", variant: .communication, window: "ci",
                      category: AskCategory.decide, sentAt: when, deployment: "home", donation: .group)
        XCTAssertEqual(RecordCodec.ask(RecordCodec.record(ask)), ask, "the donation travels in meta, no new field")
        XCTAssertNil(RecordCodec.record(ask)["donation"])
    }

    func testPackedMetaHasABoundedLength() {
        let long = String(repeating: "x", count: 500)
        let m = AskMeta(variant: .timeSensitive, window: long, category: AskCategory.decideAuth,
                        deployment: long, donation: .group)
        // v3 | timeSensitive | 40 | ASK_DECIDE_AUTH | 40 | group, and five separators.
        XCTAssertEqual(m.packed.count, 2 + 13 + 40 + 15 + 40 + 5 + 5)
        XCTAssertLessThanOrEqual(m.packed.count, 120)
        XCTAssertEqual(AskMeta(packed: m.packed)?.window.count, 40)
        XCTAssertEqual(Deployment.clean(long).count, 40, "the cap is in the shared clean function")
        XCTAssertEqual(WindowName.clean("a|b"), "a/b")
    }

    func testEmailHandleIsAValidInvalidAddress() {
        XCTAssertEqual(DonationVariant.emailHandle(window: "orchestrator"), "orchestrator@bosun.invalid")
        XCTAssertEqual(DonationVariant.emailHandle(window: "My Repo/ci"), "my-repo-ci@bosun.invalid")
        XCTAssertEqual(DonationVariant.emailHandle(window: "  "), "bosun@bosun.invalid")
        XCTAssertEqual(DonationVariant(lenient: nil), .v1)
        XCTAssertEqual(DonationVariant(lenient: "me"), .me)
        XCTAssertEqual(DonationVariant.vocabulary(windows: ["ci", "Orchestrator", "", "api"]),
                       ["bosun", "orchestrator", "ci", "api"])
    }

    func testCachedAsksWithoutDonationStillDecode() throws {
        let json = #"{"askId":"a","title":"t","body":"b","variant":"active","window":"w","category":"ASK_DECIDE","#
            + #""sentAt":"2026-12-01T10:00:00Z","deployment":"work"}"#
        let ask = try JSONLines.decoder().decode(Ask.self, from: Data(json.utf8))
        XCTAssertEqual(ask.donation, .v1)
        XCTAssertEqual(ask.deployment, "work")
    }

    func testCardStateFromAnAskAndAnswered() {
        let ask = Ask(askId: "a1", title: String(repeating: "t", count: 100), body: String(repeating: "b", count: 300),
                      variant: .active, window: "ci", category: AskCategory.decide, sentAt: when, deployment: "work")
        let s = CardState.waiting(ask, by: "nse", at: when)
        XCTAssertEqual(s.state, .waiting)
        XCTAssertEqual(s.title.count, CardState.titleLimit)
        XCTAssertEqual(s.body.count, CardState.bodyLimit)
        XCTAssertTrue(s.body.hasSuffix("…"))
        XCTAssertEqual(s.deployment, "work")
        XCTAssertEqual(s.updatedBy, "nse")

        let later = when.addingTimeInterval(5)
        let done = s.answered("approve", by: "button", at: later)
        XCTAssertEqual(done.state, .answered)
        XCTAssertEqual(done.answer, "approve")
        XCTAssertEqual(done.askId, "a1")
        XCTAssertEqual(done.updatedAt, later)
        XCTAssertEqual(done.ask?.askId, "a1")
        XCTAssertEqual(done.ask?.deployment, "work")
        XCTAssertNil(CardState.idle(by: "app", at: when).ask)

        let data = try? JSONEncoder().encode(done)
        XCTAssertEqual(data.flatMap { try? JSONDecoder().decode(CardState.self, from: $0) }, done)
    }

    func testCardShowsOnlyANewerDifferentAsk() {
        func ask(_ id: String, _ offset: TimeInterval) -> Ask {
            Ask(askId: id, title: "t", body: "b", variant: .active, window: "w", category: AskCategory.decide,
                sentAt: when.addingTimeInterval(offset))
        }
        let s = CardState.waiting(ask("a", 0), by: "nse", at: when)
        XCTAssertEqual(s.decide(ask("a", 0)), .same, "the same push through the other path")
        XCTAssertEqual(s.decide(ask("old", -10)), .older)
        XCTAssertEqual(s.decide(ask("b", 1)), .show)
        XCTAssertEqual(CardState.idle(by: "app", at: when).decide(ask("old", -10)), .show)
    }

    func testCardVoiceLinkRoundTrips() throws {
        let url = try XCTUnwrap(CardLink.voice(askId: "ask-1 x"))
        XCTAssertEqual(url.scheme, "bosunpoc")
        XCTAssertEqual(CardLink.voiceAskId(url), "ask-1 x")
        XCTAssertNil(CardLink.voiceAskId(try XCTUnwrap(URL(string: "https://example.com/voice?askId=1"))))
        XCTAssertEqual(CardSwitches(), CardSwitches(nse: true, bg: true))
    }

    func testSpokenRecipientFindsItsAsk() {
        func ask(_ id: String, _ window: String, _ offset: TimeInterval) -> Ask {
            Ask(askId: id, title: "t", body: "b", variant: .communication, window: window, category: AskCategory.decide,
                sentAt: when.addingTimeInterval(offset))
        }
        let asks = [ask("o1", "orchestrator", 0), ask("o2", "orchestrator", 10), ask("c1", "ci", 20),
                    ask("r1", "invoice-exporter", 5)]
        XCTAssertEqual(RecipientMatch.pick(names: ["bosun"], asks: asks).ask?.askId, "c1", "bosun: the latest of any window")
        XCTAssertEqual(RecipientMatch.pick(names: ["bosun"], asks: asks).how, "bosun")
        XCTAssertEqual(RecipientMatch.pick(names: ["Orchestra"], asks: asks).ask?.askId, "o2", "Siri's mishearing")
        XCTAssertEqual(RecipientMatch.pick(names: ["orchestrator"], asks: asks).how, "window:orchestrator")
        XCTAssertEqual(RecipientMatch.pick(names: ["bosun · orchestrator"], asks: asks).ask?.askId, "o2")
        XCTAssertEqual(RecipientMatch.pick(names: ["Invoice Exporter"], asks: asks).ask?.askId, "r1")
        XCTAssertEqual(RecipientMatch.pick(names: ["orkestrator"], asks: asks).ask?.askId, "o2", "two edits apart")
        XCTAssertEqual(RecipientMatch.pick(names: ["CI"], asks: asks).ask?.askId, "c1", "exact, even when short")
        let other = RecipientMatch.pick(names: ["Mom"], asks: asks)
        XCTAssertEqual(other.ask?.askId, "c1", "no match: the latest ask, never none")
        XCTAssertEqual(other.how, "latest")
        XCTAssertNil(RecipientMatch.pick(names: ["bosun"], asks: []).ask)
        XCTAssertEqual(RecipientMatch.pick(names: [], asks: []).how, "none")
        XCTAssertFalse(RecipientMatch.matches("the", window: "theme"), "short words do not prefix-match")
        XCTAssertEqual(RecipientMatch.editDistance("", "abc"), 3)
        XCTAssertEqual(RecipientMatch.editDistance("kitten", "sitting"), 3)
    }

    func testSpokenNameIsDeploymentThenWindowWithoutDots() {
        XCTAssertEqual(SpokenName.sender(window: "orchestrator", deployment: "home"), "Home orchestrator")
        XCTAssertEqual(SpokenName.sender(window: "api-server", deployment: "work"), "Work api server")
        XCTAssertEqual(SpokenName.sender(window: "invoice_exporter", deployment: "work-laptop"),
                       "Work laptop invoice exporter")
        XCTAssertEqual(SpokenName.sender(window: "orchestrator", deployment: Deployment.fallback), "orchestrator",
                       "the unset deployment names the window alone")
        XCTAssertEqual(SpokenName.sender(window: "", deployment: "home"), "Home bosun")
        XCTAssertFalse(SpokenName.sender(window: "ci", deployment: "home").contains("·"))
    }

    // MARK: Build 10: choice asks

    func choiceAsk(_ options: [String], recommended: Int? = nil, body: String = "Which way?") -> Ask {
        Ask(askId: "ask-c", title: "Flaky upload test", body: body, variant: .active, window: "api-server",
            category: AskCategory.choice, sentAt: when, deployment: "work", options: options, recommended: recommended)
    }

    func testMetaV4CarriesOptionsAndTheRecommendation() {
        let ask = choiceAsk(["Retry in the client", "Retry in the queue", "Wait"], recommended: 2)
        XCTAssertEqual(ask.meta.packed,
                       "v4|active|api-server|ASK_CHOICE|work|v1|2|Retry in the client|Retry in the queue|Wait")
        XCTAssertEqual(RecordCodec.ask(RecordCodec.record(ask)), ask, "options travel in meta, no new field")
        XCTAssertEqual(ask.recommendedLabel, "Retry in the queue")
        let norec = choiceAsk(["A", "B"])
        XCTAssertEqual(norec.meta.packed, "v4|active|api-server|ASK_CHOICE|work|v1||A|B")
        XCTAssertNil(AskMeta(packed: norec.meta.packed)?.recommended)
        XCTAssertEqual(AskMeta(packed: "v4|active|w|ASK_CHOICE|d|me|9|A|B")?.recommended, nil, "out of range")
        XCTAssertEqual(AskMeta(packed: "v4|active|w|ASK_CHOICE|d|me|1|A|B")?.donation, .me)
        XCTAssertNil(AskMeta(packed: "v4|active|w|ASK_CHOICE|d|v1|1|A"), "one option is no choice")
        XCTAssertNil(AskMeta(packed: "v4|active|w|ASK_CHOICE|d|v1|1|1|2|3|4|5|6|7"), "at most six")
        // No options: still v2 (or v3), which builds 8 and 9 read.
        XCTAssertTrue(choiceAsk([]).meta.packed.hasPrefix("v2|"))
        XCTAssertTrue(choiceAsk(["only one"]).meta.packed.hasPrefix("v2|"), "one option packs as an approval")
        XCTAssertEqual(AskCategory.lenient("ASK_CHOICE_NOREC"), "ASK_CHOICE_NOREC")
    }

    func testChoiceLabelsAreCleanedAndCapped() {
        let long = String(repeating: "x", count: 90)
        let opts = Choice.options([" a|b ", "", long, "c", "d", "e", "f", "g"])
        XCTAssertEqual(opts.count, 6)
        XCTAssertEqual(opts[0], "a/b")
        XCTAssertEqual(opts[1].count, 40)
        XCTAssertEqual(Choice.options(["one", "  "]), [], "fewer than two left: no choice")
        XCTAssertEqual(Choice.category(options: ["a", "b"], recommended: 1), AskCategory.choice)
        XCTAssertEqual(Choice.category(options: ["a", "b"], recommended: nil), AskCategory.choiceNoRecommendation)
        XCTAssertEqual(Choice.category(options: ["a", "b"], recommended: 3), AskCategory.choiceNoRecommendation)
        XCTAssertNil(Choice.category(options: [], recommended: 1))
        XCTAssertEqual(Choice.body("Which way?", options: ["a", "b"], recommended: 2), "Which way?\nRecommended: b")
        XCTAssertEqual(Choice.body("", options: ["a", "b"], recommended: 1), "Recommended: a")
        XCTAssertEqual(Choice.body("Q", options: ["a", "b"], recommended: nil), "Q")
    }

    func testPushWithSixLongLabelsFitsAPNs() {
        let labels = (1...6).map { String(repeating: "\($0)", count: 60) }
        let ask = choiceAsk(labels, recommended: 6, body: String(repeating: "b", count: 1500))
        XCTAssertEqual(ask.meta.options.map(\.count), Array(repeating: 40, count: 6))
        XCTAssertLessThan(PushBudget.estimate(ask), PushBudget.apnsLimit,
                          "six 40-character labels, a title and a 1500-character body")
        let huge = choiceAsk(labels, recommended: 1, body: String(repeating: "é", count: 5000))
        XCTAssertGreaterThan(PushBudget.estimate(huge), PushBudget.apnsLimit)
        let fitted = PushBudget.fit(huge)
        XCTAssertLessThanOrEqual(PushBudget.estimate(fitted), PushBudget.target)
        XCTAssertTrue(fitted.body.hasSuffix("…"))
        XCTAssertEqual(fitted.options, huge.options, "options are never trimmed")
        XCTAssertEqual(PushBudget.fit(ask), ask, "what fits is left alone")
    }

    func testVoiceMatchesAnOption() {
        let opts = ["Retry in the client", "Retry in the queue", "Wait for the fix"]
        func m(_ s: String, rec: Int? = 2) -> Int? { OptionMatch.match(s, options: opts, recommended: rec)?.index }
        XCTAssertEqual(m("option two"), 2)
        XCTAssertEqual(m("Option 3."), 3)
        XCTAssertEqual(m("option to"), 2, "dictation's 'to' after 'option'")
        XCTAssertEqual(m("the second one"), 2)
        XCTAssertEqual(m("Let's go with the first one"), 1)
        XCTAssertEqual(m("the last one"), 3)
        XCTAssertEqual(m("two"), 2)
        XCTAssertEqual(m("3"), 3)
        XCTAssertEqual(m("retry in the queue"), 2)
        XCTAssertEqual(m("queue it"), 2, "a label's distinctive word")
        XCTAssertEqual(m("wait"), 3)
        XCTAssertEqual(m("use the recommended one"), 2)
        XCTAssertNil(m("use the recommended one", rec: nil))
        XCTAssertNil(m("retry"), "both retries: ambiguous")
        XCTAssertNil(m("option seven"))
        XCTAssertNil(m("ship it on Friday instead"), "free text")
        XCTAssertNil(m(""))
        XCTAssertNil(m("don't retry in the queue"), "a negation is sent as said, never inverted")
        XCTAssertNil(m("not option two"))
        XCTAssertNil(m("option two but only after lunch"), "a condition: sent as said")
        XCTAssertEqual(ChoiceVia.option(ChoiceVia.inApp(3)), 3)
        XCTAssertNil(ChoiceVia.option("action-recommended"))
        XCTAssertEqual(OptionMatch.match("option two", options: opts, recommended: nil)?.how, "number")
        XCTAssertEqual(OptionMatch.match("retry in the queue", options: opts, recommended: nil)?.how, "label")
    }

    func testCardCarriesTheChoice() throws {
        let ask = choiceAsk(["Retry in the client", "Retry in the queue", "Wait"], recommended: 2)
        let s = CardState.waiting(ask, by: "nse", at: when)
        XCTAssertTrue(s.isChoice)
        XCTAssertEqual(s.recommendedLabel, "Retry in the queue")
        XCTAssertEqual(s.ask?.options, ask.options)
        XCTAssertEqual(s.ask?.recommended, 2)
        XCTAssertEqual(s.ask?.category, AskCategory.choice)
        let link = try XCTUnwrap(CardLink.choose(askId: "ask-c"))
        XCTAssertEqual(CardLink.parse(link)?.target, .choose)
        XCTAssertEqual(CardLink.parse(link)?.askId, "ask-c")
        XCTAssertNil(CardLink.voiceAskId(link))
        // A build 9 card's stored state has no options.
        var build9 = try JSONSerialization.jsonObject(with: JSONEncoder().encode(CardState.idle(by: "app", at: when)))
            as? [String: Any] ?? [:]
        build9["options"] = nil
        build9["recommended"] = nil
        let old = try JSONDecoder().decode(CardState.self, from: JSONSerialization.data(withJSONObject: build9))
        XCTAssertEqual(old.options, [])
    }

    func testCardFreshnessCatchesAStaleAsk() {
        func ask(_ id: String, _ offset: TimeInterval, _ deployment: String = "home") -> Ask {
            Ask(askId: id, title: "t", body: "b", variant: .active, window: "w", category: AskCategory.decide,
                sentAt: when.addingTimeInterval(offset), deployment: deployment)
        }
        let card = CardState.waiting(ask("old", 0), by: "app", at: when)
        XCTAssertEqual(CardFreshness.check(card, known: [ask("old", 0)], answered: [], sameDeployment: true), .fresh)
        XCTAssertEqual(CardFreshness.check(card, known: [ask("new", 5)], answered: [], sameDeployment: true),
                       .newer(ask("new", 5)))
        XCTAssertEqual(CardFreshness.check(card, known: [ask("work", 5, "work")], answered: [], sameDeployment: true),
                       .fresh, "a button press: only the card's deployment counts")
        XCTAssertEqual(CardFreshness.check(card, known: [ask("work", 5, "work")], answered: [], sameDeployment: false),
                       .newer(ask("work", 5, "work")), "a refresh: any deployment's")
        XCTAssertEqual(CardFreshness.check(card, known: [ask("older", -5)], answered: ["old"], sameDeployment: true),
                       .answered)
        XCTAssertEqual(CardFreshness.check(card, known: [ask("a", 3), ask("b", 9), ask("c", 6)], answered: ["old"],
                                           sameDeployment: true), .newer(ask("b", 9)), "newer wins over answered")
        let idle = CardState.idle(by: "app", at: when)
        XCTAssertEqual(CardFreshness.check(idle, known: [ask("x", -100)], answered: [], sameDeployment: false),
                       .newer(ask("x", -100)))
        XCTAssertEqual(CardFreshness.check(idle, known: [], answered: [], sameDeployment: false), .fresh)
    }

    func testAnAnsweredAskNeverShowsAsWaiting() {
        func ask(_ id: String, _ offset: TimeInterval) -> Ask {
            Ask(askId: id, title: "Merge PR #15?", body: "b", variant: .active, window: "orchestrator",
                category: AskCategory.decide, sentAt: when.addingTimeInterval(offset), deployment: "home")
        }
        let later = when.addingTimeInterval(30)
        // Build 14's sequence: the launch refresh shows the new ask, the answer is recorded,
        // then the response refresh runs.
        let old = CardState.waiting(ask("local-old", -60), by: "app", at: when)
        let launch = CardPlan.next(old, known: [ask("c5537d", 0)], answered: [:], by: "launch", at: when)
        XCTAssertEqual(launch?.askId, "c5537d")
        XCTAssertEqual(launch?.state, .waiting)
        let answered = ["c5537d": "approve"]
        let response = CardPlan.next(launch, known: [ask("c5537d", 0)], answered: answered, by: "response", at: later)
        XCTAssertEqual(response?.state, .answered)
        XCTAssertEqual(response?.answer, "approve")
        XCTAssertNil(CardPlan.next(response, known: [ask("c5537d", 0)], answered: answered, by: "x", at: later),
                     "already answered: left alone")
        // The answer recorded before the launch refresh: shown answered at once.
        XCTAssertEqual(CardPlan.next(old, known: [ask("c5537d", 0)], answered: answered, by: "launch", at: when)?.state,
                       .answered)
        // Start (a new card) and a reported state that lags behind what this process set.
        let started = CardPlan.next(nil, known: [ask("a", -5), ask("c5537d", 0)], answered: answered, by: "app", at: later)
        XCTAssertEqual(started?.askId, "c5537d")
        XCTAssertEqual(started?.state, .answered)
        XCTAssertEqual(CardPlan.next(nil, known: [], answered: [:], by: "app", at: when)?.state, .idle)
        let stale = old
        XCTAssertEqual(CardPlan.current(reported: stale, remembered: launch), launch, "the later one wins")
        XCTAssertEqual(CardPlan.current(reported: response!, remembered: launch), response)
        XCTAssertEqual(CardPlan.current(reported: stale, remembered: nil), stale)
    }
}
