import XCTest

@testable import BosunCodec

/// What an Answer's text becomes for `bosun phone answer`: a tapped or exact label is that label, only a text
/// that is nothing but an option reference is matched, and anything else goes as the text itself.
final class RelayAnswerArgsTests: XCTestCase {
  static func ask(
    _ options: [String], recommended: Int? = nil, kind: String = "question", id: String = "toolu-0009:1:s"
  ) throws -> ReportAsk {
    var object: [String: Any] = [
      "id": id, "window": "acme-api", "kind": kind, "options": options, "since": "2026-12-04T09:20:30Z",
    ]
    if let recommended { object["recommended"] = recommended }
    return try JSONDecoder().decode(ReportAsk.self, from: JSONSerialization.data(withJSONObject: object))
  }

  private func answer(_ text: String, via: String = "in-app-voice", locked: Bool = false) -> Answer {
    Answer(
      id: "a-1", askId: "toolu-0009:1:s", text: text, via: via, at: Date(timeIntervalSince1970: 0),
      locked: locked, source: "phone")
  }

  private func args(_ text: String, _ ask: ReportAsk, via: String = "in-app-voice") -> AnswerArgs {
    RelayAnswers.args(answer(text, via: via), for: ask)
  }

  func testTappedOptionIsThatOption() throws {
    let ask = try Self.ask(["Keep current", "Reset", "Use the recommended settings"], recommended: 1)
    XCTAssertEqual(
      args("Use the recommended settings", ask, via: ChoiceVia.inApp(3)),
      .choice("Use the recommended settings"))
  }

  func testTappedShortAndNegativeLabelsAreChoices() throws {
    let labels = ["Yes", "No", "S3", "Don't retry", "Merge and delete the branch"]
    let ask = try Self.ask(labels)
    for (index, label) in labels.enumerated() {
      XCTAssertEqual(args(label, ask, via: ChoiceVia.inApp(index + 1)), .choice(label), label)
      XCTAssertEqual(args(label, ask), .choice(label), "\(label), typed exactly")
    }
  }

  func testLabelsWithOrdinalsAndNumbersAreTheirOwn() throws {
    let ask = try Self.ask(["Ship the first draft", "Wait for the last review", "Use option 2 of the plan"])
    for (index, label) in ask.options.enumerated() {
      XCTAssertEqual(args(label, ask, via: ChoiceVia.inApp(index + 1)), .choice(label), label)
      XCTAssertEqual(args(label, ask), .choice(label), "\(label), said exactly")
    }
  }

  func testALabelSharingWordsWithAShorterOneIsItself() throws {
    let ask = try Self.ask(["Retry", "Retry in the queue"])
    XCTAssertEqual(args("Retry in the queue", ask, via: ChoiceVia.inApp(2)), .choice("Retry in the queue"))
    XCTAssertEqual(args("Retry", ask, via: ChoiceVia.inApp(1)), .choice("Retry"))
    XCTAssertEqual(args("Retry", ask), .choice("Retry"))
  }

  func testTheTappedIndexCountsTheKeptOptions() throws {
    // "" is dropped as the phone's record drops it, so the third label is option 2 on the phone.
    let ask = try Self.ask(["CSV", "", "JSON"])
    XCTAssertEqual(args("JSON", ask, via: ChoiceVia.inApp(2)), .choice("JSON"))
  }

  func testATappedIndexThatDisagreesWithTheTextIsNotTrusted() throws {
    let ask = try Self.ask(["CSV", "JSON", "Parquet"])
    XCTAssertEqual(args("JSON", ask, via: ChoiceVia.inApp(3)), .choice("JSON"), "the exact label decides")
    XCTAssertEqual(args("something else", ask, via: ChoiceVia.inApp(1)), .text("something else"))
  }

  func testATextStartingWithAFullLengthLabelIsText() throws {
    let label = String(repeating: "m", count: Choice.labelLimit)
    let ask = try Self.ask([label, "Wait"])
    let longer = label + " but not today"
    XCTAssertEqual(args(longer, ask, via: ChoiceVia.inApp(1)), .text(longer))
    XCTAssertEqual(args(longer, ask), .text(longer))
  }

  func testSpokenOptionReferencesAreChoices() throws {
    let ask = try Self.ask(["CSV", "JSON", "Parquet"], recommended: 3)
    XCTAssertEqual(args("option two", ask), .choice("JSON"))
    XCTAssertEqual(args("option two please", ask), .choice("JSON"))
    XCTAssertEqual(args("the second", ask), .choice("JSON"))
    XCTAssertEqual(args("2", ask), .choice("JSON"))
    XCTAssertEqual(args("the last one", ask), .choice("Parquet"))
    XCTAssertEqual(args("the recommended one", ask), .choice("Parquet"))
  }

  func testAReferenceWithMoreWordsIsTheWholeText() throws {
    let ask = try Self.ask(["CSV", "JSON", "Parquet"])
    let said = "option two, and also update the docs"
    XCTAssertEqual(args(said, ask), .text(said))
  }

  func testWordsOfALabelAreText() throws {
    let ask = try Self.ask(["Retry in the client", "Retry in the queue", "Wait"])
    XCTAssertEqual(args("retrying in the queue", ask), .text("retrying in the queue"))
  }

  func testTheRecommendedOneWithoutARecommendationIsText() throws {
    let ask = try Self.ask(["Keep current", "Use the recommended settings"])
    XCTAssertEqual(args("the recommended one", ask), .text("the recommended one"))
  }

  func testATappedApproveLabelIsThatLabel() throws {
    let ask = try Self.ask(["Approve", "Hold"])
    XCTAssertEqual(args("Approve", ask, via: ChoiceVia.inApp(1)), .choice("Approve"))
  }

  func testTextIsTrimmedWithItsInnerNewlinesKept() throws {
    let ask = try Self.ask(["CSV", "JSON"])
    XCTAssertEqual(args("  first line\nsecond line \n", ask), .text("first line\nsecond line"))
  }

  // MARK: Several asks in one call

  private func seen(_ name: String, _ text: String, ask: String, via: String, at: Double) -> SeenAnswer {
    let seconds = at
    let answer = Answer(
      id: name, askId: ask, text: text, via: via, at: Date(timeIntervalSince1970: 0), locked: false,
      source: "phone")
    return SeenAnswer(recordName: name, answer: answer, createdAt: Date(timeIntervalSince1970: seconds))
  }

  func testAMixOfAsksInOneCall() throws {
    let formats = try Self.ask(["CSV", "JSON", "Parquet"], recommended: 1, id: "ask-formats")
    let settings = try Self.ask(
      ["Keep current", "Reset", "Use the recommended settings"], recommended: 1, id: "ask-settings")
    let free = try Self.ask(["Retry", "Retry in the queue"], id: "ask-retry")
    let result = RelayAnswers.jobs(
      [
        seen("r1", "option two, and also update the docs", ask: "ask-formats", via: "in-app-voice", at: 1),
        seen("r2", "Use the recommended settings", ask: "ask-settings", via: ChoiceVia.inApp(3), at: 2),
        seen("r3", "Retry in the queue", ask: "ask-retry", via: ChoiceVia.inApp(2), at: 3),
      ], open: [formats, settings, free], RelayState())
    XCTAssertEqual(
      result.jobs,
      [
        AnswerJob(
          askId: "ask-formats", recordName: "r1", args: .text("option two, and also update the docs")),
        AnswerJob(askId: "ask-settings", recordName: "r2", args: .choice("Use the recommended settings")),
        AnswerJob(askId: "ask-retry", recordName: "r3", args: .choice("Retry in the queue")),
      ])
  }

  func testADuplicateOpenIdKeepsTheFirstAsk() throws {
    let first = try Self.ask(["CSV", "JSON"], id: "ask-dup")
    let second = try Self.ask(["Reset", "Keep"], id: "ask-dup")
    let result = RelayAnswers.jobs(
      [seen("r1", "JSON", ask: "ask-dup", via: ChoiceVia.inApp(2), at: 1)], open: [first, second],
      RelayState())
    XCTAssertEqual(result.jobs, [AnswerJob(askId: "ask-dup", recordName: "r1", args: .choice("JSON"))])
  }
}
