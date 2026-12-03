import XCTest

@testable import BosunCodec

/// Spoken names, and which ask a recipient Siri heard is for.
final class SpokenNameTests: XCTestCase {
  let when = Date(timeIntervalSince1970: 1_790_000_000.25)

  func testSpokenRecipientFindsItsAsk() {
    func ask(_ id: String, _ window: String, _ offset: TimeInterval) -> Ask {
      Ask(
        askId: id, title: "t", body: "b", variant: .communication, window: window,
        category: AskCategory.decide,
        sentAt: when.addingTimeInterval(offset))
    }
    let asks = [
      ask("o1", "orchestrator", 0), ask("o2", "orchestrator", 10), ask("c1", "ci", 20),
      ask("r1", "invoice-exporter", 5),
    ]
    XCTAssertEqual(
      RecipientMatch.pick(names: ["bosun"], asks: asks).ask?.askId, "c1", "bosun: the latest of any window")
    XCTAssertEqual(RecipientMatch.pick(names: ["bosun"], asks: asks).how, "bosun")
    XCTAssertEqual(
      RecipientMatch.pick(names: ["Orchestra"], asks: asks).ask?.askId, "o2", "Siri's mishearing")
    XCTAssertEqual(RecipientMatch.pick(names: ["orchestrator"], asks: asks).how, "window:orchestrator")
    XCTAssertEqual(RecipientMatch.pick(names: ["bosun · orchestrator"], asks: asks).ask?.askId, "o2")
    XCTAssertEqual(RecipientMatch.pick(names: ["Invoice Exporter"], asks: asks).ask?.askId, "r1")
    XCTAssertEqual(
      RecipientMatch.pick(names: ["orkestrator"], asks: asks).ask?.askId, "o2", "two edits apart")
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
    XCTAssertEqual(
      SpokenName.sender(window: "invoice_exporter", deployment: "work-laptop"),
      "Work laptop invoice exporter")
    XCTAssertEqual(
      SpokenName.sender(window: "orchestrator", deployment: Deployment.fallback), "orchestrator",
      "the unset deployment names the window alone")
    XCTAssertEqual(SpokenName.sender(window: "", deployment: "home"), "Home bosun")
    XCTAssertFalse(SpokenName.sender(window: "ci", deployment: "home").contains("·"))
  }
}
