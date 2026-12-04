import CloudKit
import XCTest

@testable import BosunCodec

final class CodecTests: XCTestCase {
  let when = Date(timeIntervalSince1970: 1_790_000_000.25)

  func testAskRoundTripsThroughCKRecord() {
    let ask = Ask(
      askId: "ask-1", title: "Merge?", body: "PR 12 is green", variant: .communication,
      window: "orchestrator", category: AskCategory.decideAuth, sentAt: when)
    let ckRecord = RecordCodec.record(ask)
    XCTAssertEqual(ckRecord.recordType, "Ask")
    XCTAssertEqual(ckRecord.recordID.recordName, "ask-1")
    XCTAssertEqual(ckRecord["meta"] as? String, "v2|communication|orchestrator|ASK_DECIDE_AUTH|default")
    XCTAssertEqual(RecordCodec.ask(ckRecord), ask)
  }

  func testAnswerAndEventRoundTrip() {
    let answer = Answer(
      id: "u1", askId: "ask-1", text: "yes", via: "siri-reply", at: when, locked: true, source: "intents")
    let ar = RecordCodec.record(answer)
    XCTAssertEqual(ar["locked"] as? Int64, 1)
    XCTAssertEqual(RecordCodec.answer(ar), answer)
    XCTAssertNil(RecordCodec.event(ar), "an Answer record is not an Event")

    let event = Event(
      id: "u2", name: "nse-received", detail: "latencyMs=900", at: when, source: "notify", locked: false)
    let er = RecordCodec.record(event)
    XCTAssertEqual(er["locked"] as? Int64, 0)
    XCTAssertEqual(RecordCodec.event(er), event)
    XCTAssertEqual(RecordCodec.record(Outgoing.event(event)).recordID.recordName, "u2")
  }

  func testAskFallsBackToMetaWhenFieldsAreMissing() {
    let ckRecord = CKRecord(recordType: "Ask", recordID: CKRecord.ID(recordName: "ask-2"))
    ckRecord["meta"] = "v1|timeSensitive|ci|ASK_DECIDE"
    let ask = RecordCodec.ask(ckRecord)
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
    XCTAssertEqual(
      RecordCodec.ask(CKRecord(recordType: "Ask", recordID: CKRecord.ID(recordName: "ask-u3")))?.variant,
      .unknown)
    XCTAssertEqual(
      PushCodec.parse(fields: ["meta": "v2|critical|ci|ASK_DECIDE|home"], recordName: "u4").meta?.variant,
      .unknown)
    // It survives the App Group's JSON caches.
    let ask = Ask(
      askId: "u5", title: "t", body: "b", variant: .unknown, window: "w", category: AskCategory.decide,
      sentAt: when)
    XCTAssertEqual(
      try JSONLines.decoder().decode(Ask.self, from: JSONLines.encoder().encode(ask)).variant, .unknown)
  }

  func testMetaPacksAndRejectsGarbage() {
    let meta = AskMeta(variant: .passive, window: "a|b", category: AskCategory.decide)
    XCTAssertEqual(meta.packed, "v2|passive|a/b|ASK_DECIDE|default")
    XCTAssertEqual(
      AskMeta(packed: meta.packed), AskMeta(variant: .passive, window: "a/b", category: "ASK_DECIDE"))
    XCTAssertEqual(
      AskMeta(packed: "v1|passive|w|ASK_DECIDE")?.deployment, "default", "build 4's v1 still parses")
    XCTAssertNil(AskMeta(packed: "v2|passive|w|ASK_DECIDE"), "v2 needs its fifth part")
    XCTAssertNil(AskMeta(packed: "v3|passive|w|ASK_DECIDE|x"))
    XCTAssertNil(AskMeta(packed: "nonsense"))
    XCTAssertNil(AskMeta(packed: nil))
    XCTAssertEqual(
      AskMeta(packed: "v1|bogus||NOPE"), AskMeta(variant: .unknown, window: "bosun", category: "ASK_DECIDE"))
  }

  func testPushParseReportsWhatIsMissing() {
    let full = PushCodec.parse(
      fields: ["meta": "v1|communication|orchestrator|ASK_DECIDE", "sentAt": when],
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
    XCTAssertEqual(
      PushCodec.lenientDate(NSNumber(value: 800_000_000.0)), Date(timeIntervalSinceReferenceDate: 800_000_000)
    )
    XCTAssertEqual(PushCodec.lenientDate("2026-09-21T12:00:00Z"), ISO.parse("2026-09-21T12:00:00.000Z"))
    XCTAssertNil(PushCodec.lenientDate("yesterday"))
    XCTAssertNil(PushCodec.lenientDate(nil))
    XCTAssertEqual(PushCodec.latencyMs(sentAt: when, now: when.addingTimeInterval(1.2345)), 1235)
  }

  func testJSONLinesRoundTripAndSkipTornLines() throws {
    let answer = Answer(
      id: "u1", askId: "ask-1", text: "ship it", via: "action-text", at: when, locked: false, source: "app")
    let event = Event(
      id: "u2", name: "intent-run", detail: "AnswerBosun", at: when, source: "app", locked: true)
    let text =
      try [LogLine(answer: answer), LogLine(event: event)].map { try JSONLines.line($0) }.joined(
        separator: "\n")
      + "\n{\"kind\":\"ev"
    XCTAssertFalse(try JSONLines.line(LogLine(answer: answer)).contains("\n"), "one record, one line")
    let back = JSONLines.decodeAll(LogLine.self, from: text)
    XCTAssertEqual(back, [LogLine(answer: answer), LogLine(event: event)])
    XCTAssertEqual(back[0].via, "action-text")
  }

  func testOutgoingIsCodable() throws {
    let outgoing = Outgoing.answer(
      Answer(id: "u9", askId: "a", text: "t", via: "in-app", at: when, locked: false, source: "app"))
    let data = try JSONLines.encoder().encode(outgoing)
    XCTAssertEqual(try JSONLines.decoder().decode(Outgoing.self, from: data), outgoing)
    XCTAssertEqual(outgoing.recordName, "u9")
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
    let parsed = PushCodec.parse(
      fields: ["sentAt": pushed, "meta": "v1|active|w|ASK_DECIDE"], recordName: "a")
    XCTAssertEqual(PushCodec.latencyMs(sentAt: parsed.sentAt!, now: now), 1299)
    // The old reading, as Unix seconds, reproduces the device's figure.
    let misread = Date(timeIntervalSince1970: pushed.doubleValue)
    XCTAssertEqual(PushCodec.latencyMs(sentAt: misread, now: now), 978_307_201_299)
  }

  func testDeploymentTravelsInMetaAndAnswers() {
    let ask = Ask(
      askId: "ask-d", title: "t", body: "b", variant: .timeSensitive, window: "ci",
      category: AskCategory.decide, sentAt: when, deployment: "work-laptop")
    let ckRecord = RecordCodec.record(ask)
    XCTAssertEqual(ckRecord["meta"] as? String, "v2|timeSensitive|ci|ASK_DECIDE|work-laptop")
    XCTAssertNil(ckRecord["deployment"], "an Ask needs no new field: the deployment rides in meta")
    XCTAssertEqual(RecordCodec.ask(ckRecord)?.deployment, "work-laptop")
    XCTAssertEqual(
      PushCodec.parse(fields: ["meta": ckRecord["meta"]!], recordName: "ask-d").meta?.deployment,
      "work-laptop")

    let answer = Answer(
      id: "u", askId: "ask-d", text: "ok", via: "in-app", at: when, locked: false, source: "app",
      deployment: "work-laptop")
    XCTAssertEqual(RecordCodec.record(answer)["deployment"] as? String, "work-laptop")
    XCTAssertEqual(RecordCodec.answer(RecordCodec.record(answer)), answer)
    XCTAssertNil(RecordCodec.legacyRecord(answer)["deployment"], "for a Production schema without the field")
    XCTAssertEqual(RecordCodec.answer(RecordCodec.legacyRecord(answer))?.deployment, "default")
    XCTAssertEqual(Deployment.clean("  a|b  "), "a/b")
    XCTAssertEqual(Deployment.clean(""), "default")
  }

  func testCachesWrittenBeforeDeploymentsStillDecode() throws {
    let old =
      #"{"askId":"a","title":"t","body":"b","variant":"active","window":"w","category":"ASK_DECIDE","#
      + #""sentAt":"2026-12-01T10:00:00Z"}"#
    XCTAssertEqual(try JSONLines.decoder().decode(Ask.self, from: Data(old.utf8)).deployment, "default")
    let oldAnswer =
      #"{"answer":{"_0":{"id":"u","askId":"a","text":"t","via":"in-app","at":"2026-12-01T10:00:00Z","#
      + #""locked":false,"source":"app"}}}"#
    guard case .answer(let answer) = try JSONLines.decoder().decode(Outgoing.self, from: Data(oldAnswer.utf8))
    else {
      return XCTFail("not an answer")
    }
    XCTAssertEqual(answer.deployment, "default")
  }

  // MARK: Build 9

  func testMetaV3OnlyWhenTheDonationIsNotV1() {
    let plain = AskMeta(
      variant: .communication, window: "orchestrator", category: AskCategory.decide,
      deployment: "work")
    XCTAssertEqual(plain.packed, "v2|communication|orchestrator|ASK_DECIDE|work", "build 8 still reads it")
    for donation in DonationVariant.allCases where donation != .v1 {
      var changed = plain
      changed.donation = donation
      XCTAssertEqual(changed.packed, "v3|communication|orchestrator|ASK_DECIDE|work|\(donation.rawValue)")
      XCTAssertEqual(AskMeta(packed: changed.packed), changed)
    }
    XCTAssertEqual(AskMeta(packed: "v3|active|w|ASK_DECIDE|work|bogus")?.donation, .v1, "unknown reads as v1")
    XCTAssertNil(AskMeta(packed: "v3|active|w|ASK_DECIDE|work"), "v3 needs its sixth part")
    XCTAssertEqual(AskMeta(packed: "v2|active|w|ASK_DECIDE|work")?.donation, .v1)

    let ask = Ask(
      askId: "a", title: "T", body: "B", variant: .communication, window: "ci",
      category: AskCategory.decide, sentAt: when, deployment: "home", donation: .group)
    XCTAssertEqual(
      RecordCodec.ask(RecordCodec.record(ask)), ask, "the donation travels in meta, no new field")
    XCTAssertNil(RecordCodec.record(ask)["donation"])
  }

  func testPackedMetaHasABoundedLength() {
    let long = String(repeating: "x", count: 500)
    let meta = AskMeta(
      variant: .timeSensitive, window: long, category: AskCategory.decideAuth,
      deployment: long, donation: .group)
    // v3 | timeSensitive | 40 | ASK_DECIDE_AUTH | 40 | group, and five separators.
    XCTAssertEqual(meta.packed.count, 2 + 13 + 40 + 15 + 40 + 5 + 5)
    XCTAssertLessThanOrEqual(meta.packed.count, 120)
    XCTAssertEqual(AskMeta(packed: meta.packed)?.window.count, 40)
    XCTAssertEqual(Deployment.clean(long).count, 40, "the cap is in the shared clean function")
    XCTAssertEqual(WindowName.clean("a|b"), "a/b")
  }

  func testEmailHandleIsAValidInvalidAddress() {
    XCTAssertEqual(DonationVariant.emailHandle(window: "orchestrator"), "orchestrator@bosun.invalid")
    XCTAssertEqual(DonationVariant.emailHandle(window: "My Repo/ci"), "my-repo-ci@bosun.invalid")
    XCTAssertEqual(DonationVariant.emailHandle(window: "  "), "bosun@bosun.invalid")
    XCTAssertEqual(DonationVariant(lenient: nil), .v1)
    XCTAssertEqual(DonationVariant(lenient: "me"), .me)
    XCTAssertEqual(
      DonationVariant.vocabulary(windows: ["ci", "Orchestrator", "", "api"]),
      ["bosun", "orchestrator", "ci", "api"])
  }

  func testCachedAsksWithoutDonationStillDecode() throws {
    let json =
      #"{"askId":"a","title":"t","body":"b","variant":"active","window":"w","category":"ASK_DECIDE","#
      + #""sentAt":"2026-12-01T10:00:00Z","deployment":"work"}"#
    let ask = try JSONLines.decoder().decode(Ask.self, from: Data(json.utf8))
    XCTAssertEqual(ask.donation, .v1)
    XCTAssertEqual(ask.deployment, "work")
  }

  // MARK: - A request's effect

  private func effectAsk(_ effect: String) -> Ask {
    Ask(
      askId: "a1", title: "Push?", body: "b", variant: .active, window: "api",
      category: AskCategory.decide, sentAt: when, effect: effect)
  }

  func testEffectRoundTrip() {
    let ask = effectAsk("Pushes 3 commits. Nothing is merged.")
    XCTAssertEqual(RecordCodec.record(ask)["effect"] as? String, "Pushes 3 commits. Nothing is merged.")
    XCTAssertEqual(RecordCodec.ask(RecordCodec.record(ask))?.effect, "Pushes 3 commits. Nothing is merged.")
  }

  func testEffectNotWrittenWhenEmpty() {  // so a Production schema without the field still takes the record
    XCTAssertNil(RecordCodec.record(effectAsk(""))["effect"])
    XCTAssertNil(RecordCodec.record(effectAsk("  \n "))["effect"])
  }

  func testRecordWithoutEffectReadsEmpty() {
    let record = RecordCodec.record(effectAsk(""))
    XCTAssertNil(record["effect"])
    XCTAssertEqual(RecordCodec.ask(record)?.effect, "")
  }

  func testEffectCutAt300() {
    XCTAssertEqual(Effect.clean(String(repeating: "x", count: 301)).count, 300)
    XCTAssertTrue(Effect.clean(String(repeating: "x", count: 301)).hasSuffix("…"))
    XCTAssertEqual(Effect.clean(String(repeating: "x", count: 300)), String(repeating: "x", count: 300))
  }

  func testBlankEffectReadsAsAbsent() {
    XCTAssertEqual(Effect.clean(" \n\t "), "")
    XCTAssertEqual(Effect.clean(nil), "")
    XCTAssertEqual(Effect.clean("  Pushes.\n"), "Pushes.")
  }

  func testAskJSONWithoutEffectDecodes() throws {
    let json =
      #"{"askId":"a","title":"t","body":"b","variant":"active","window":"w","category":"ASK_DECIDE","#
      + #""sentAt":"2026-12-01T10:00:00Z"}"#
    let ask = try JSONLines.decoder().decode(Ask.self, from: Data(json.utf8))
    XCTAssertEqual(ask.effect, "")
  }

  func testAskJSONRoundTripKeepsEffect() throws {
    let ask = effectAsk("Pushes 3 commits.")
    let data = try JSONLines.encoder().encode(ask)
    XCTAssertEqual(try JSONLines.decoder().decode(Ask.self, from: data).effect, "Pushes 3 commits.")
  }
}
