import XCTest

@testable import BosunCodec

/// Build 10: choice asks.
final class ChoiceTests: XCTestCase {
  let when = Date(timeIntervalSince1970: 1_790_000_000.25)

  func choiceAsk(_ options: [String], recommended: Int? = nil, body: String = "Which way?") -> Ask {
    Ask(
      askId: "ask-c", title: "Flaky upload test", body: body, variant: .active, window: "api-server",
      category: AskCategory.choice, sentAt: when, deployment: "work", options: options,
      recommended: recommended)
  }

  func testMetaV4CarriesOptionsAndTheRecommendation() {
    let ask = choiceAsk(["Retry in the client", "Retry in the queue", "Wait"], recommended: 2)
    XCTAssertEqual(
      ask.meta.packed,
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
    XCTAssertEqual(
      Choice.category(options: ["a", "b"], recommended: nil), AskCategory.choiceNoRecommendation)
    XCTAssertEqual(Choice.category(options: ["a", "b"], recommended: 3), AskCategory.choiceNoRecommendation)
    XCTAssertNil(Choice.category(options: [], recommended: 1))
    XCTAssertEqual(
      Choice.body("Which way?", options: ["a", "b"], recommended: 2), "Which way?\nRecommended: b")
    XCTAssertEqual(Choice.body("", options: ["a", "b"], recommended: 1), "Recommended: a")
    XCTAssertEqual(Choice.body("Q", options: ["a", "b"], recommended: nil), "Q")
  }

  func testPushWithSixLongLabelsFitsAPNs() {
    let labels = (1...6).map { String(repeating: "\($0)", count: 60) }
    let ask = choiceAsk(labels, recommended: 6, body: String(repeating: "b", count: 1500))
    XCTAssertEqual(ask.meta.options.map(\.count), Array(repeating: 40, count: 6))
    XCTAssertLessThan(
      PushBudget.estimate(ask), PushBudget.apnsLimit,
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
    func m(_ text: String, rec: Int? = 2) -> Int? {
      OptionMatch.match(text, options: opts, recommended: rec)?.index
    }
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
    let cardState = CardState.waiting(ask, by: "nse", at: when)
    XCTAssertTrue(cardState.isChoice)
    XCTAssertEqual(cardState.recommendedLabel, "Retry in the queue")
    XCTAssertEqual(cardState.ask?.options, ask.options)
    XCTAssertEqual(cardState.ask?.recommended, 2)
    XCTAssertEqual(cardState.ask?.category, AskCategory.choice)
    let link = try XCTUnwrap(CardLink.choose(askId: "ask-c"))
    XCTAssertEqual(CardLink.parse(link)?.target, .choose)
    XCTAssertEqual(CardLink.parse(link)?.askId, "ask-c")
    XCTAssertNil(CardLink.voiceAskId(link))
    // A build 9 card's stored state has no options.
    var build9 =
      try JSONSerialization.jsonObject(with: JSONEncoder().encode(CardState.idle(by: "app", at: when)))
      as? [String: Any] ?? [:]
    build9["options"] = nil
    build9["recommended"] = nil
    let old = try JSONDecoder().decode(CardState.self, from: JSONSerialization.data(withJSONObject: build9))
    XCTAssertEqual(old.options, [])
  }
}
