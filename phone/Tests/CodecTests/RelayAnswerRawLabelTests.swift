import XCTest

@testable import BosunCodec

/// `--choice` carries bosun's own label, as the report gave it, while matching compares the cleaned labels the phone
/// shows; text that matches two cleaned labels picks neither.
final class RelayAnswerRawLabelTests: XCTestCase {
  private func args(_ text: String, _ ask: ReportAsk, via: String = "in-app-voice") -> AnswerArgs {
    let answer = Answer(
      id: "a-1", askId: "toolu-0009:1:s", text: text, via: via, at: Date(timeIntervalSince1970: 0),
      locked: false, source: "phone")
    return RelayAnswers.args(answer, for: ask)
  }

  func testATappedLabelWithASeparatorSendsTheRawLabel() throws {
    let ask = try RelayAnswerArgsTests.ask(["Keep | merge later", "Reset"])
    XCTAssertEqual(args("Keep / merge later", ask, via: ChoiceVia.inApp(1)), .choice("Keep | merge later"))
    XCTAssertEqual(
      args("Keep / merge later", ask), .choice("Keep | merge later"), "typed as the phone shows it")
  }

  func testATappedLongLabelSendsTheWholeLabel() throws {
    let long = "Rebase the invoice exporter branch onto main and rerun the suite"
    let ask = try RelayAnswerArgsTests.ask([long, "Leave it"])
    let shown = Choice.clean(long)
    XCTAssertEqual(shown.count, 40)
    XCTAssertEqual(args(shown, ask, via: ChoiceVia.inApp(1)), .choice(long))
    XCTAssertEqual(args("  " + shown + " ", ask), .choice(long), "the shown label, typed")
  }

  func testAnUntrimmedRawLabelIsSentAsBosunGaveIt() throws {
    let ask = try RelayAnswerArgsTests.ask(["  Keep current ", "Reset"])
    XCTAssertEqual(args("Keep current", ask, via: ChoiceVia.inApp(1)), .choice("  Keep current "))
  }

  func testLabelsSharingTheirFirst40CharactersAreTellableOnlyByIndex() throws {
    let prefix = "Deploy the invoice exporter to the stage"
    XCTAssertEqual(prefix.count, 40)
    let first = prefix + " and notify the team"
    let second = prefix + " and wait for the review"
    let ask = try RelayAnswerArgsTests.ask([first, second, "Cancel"])
    XCTAssertEqual(args(prefix, ask, via: ChoiceVia.inApp(1)), .choice(first))
    XCTAssertEqual(args(prefix, ask, via: ChoiceVia.inApp(2)), .choice(second))
    XCTAssertEqual(args(prefix, ask), .text(prefix), "typed, it names neither")
    XCTAssertEqual(args("option two", ask), .choice(second), "a reference by number is still one option")
  }

  func testAReferenceSendsTheRawLabelAtItsIndex() throws {
    let ask = try RelayAnswerArgsTests.ask(["Keep | merge later", "Reset"], recommended: 1)
    XCTAssertEqual(args("the recommended one", ask), .choice("Keep | merge later"))
    XCTAssertEqual(args("option 1", ask), .choice("Keep | merge later"))
  }
}
