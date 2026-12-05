import XCTest

@testable import BosunCodec

/// The card coming back on its own: the "Show the card" setting, and a swipe meaning "not now" (a card starts again
/// only for a request newer than everything a card has shown).
final class CardResumeTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_200_000)

  func ask(_ id: String, ago: TimeInterval) -> Ask {
    Ask(
      askId: id, title: "T \(id)", body: "", variant: .active, window: "api", category: AskCategory.decide,
      sentAt: now.addingTimeInterval(-ago), deployment: "home")
  }

  func resume(on: Bool = true, live: Bool = false, _ known: [Ask], through: Date?) -> String? {
    CardResume.ask(on: on, cardLive: live, known: known, shownThrough: through)?.askId
  }

  // MARK: When a card starts on its own

  func testANewRequestStartsTheCard() {
    XCTAssertEqual(resume([ask("a", ago: 600), ask("b", ago: 60)], through: nil), "b", "the newest one")
  }

  /// The card was swiped away (or expired) while it showed `a`: `a` and the older `b` don't bring it back.
  func testRequestsACardAlreadyShowedDoNotBringItBack() {
    let through = now.addingTimeInterval(-60)
    XCTAssertNil(resume([ask("a", ago: 60), ask("b", ago: 600)], through: through))
  }

  func testARequestAfterTheSwipeBringsItBack() {
    let through = now.addingTimeInterval(-600)
    XCTAssertEqual(resume([ask("a", ago: 600), ask("c", ago: 30)], through: through), "c")
  }

  func testNothingWaitingStartsNothing() {
    XCTAssertNil(resume([], through: nil))
  }

  func testTheSettingOffStartsNothing() {
    XCTAssertNil(resume(on: false, [ask("a", ago: 60)], through: nil))
  }

  func testALiveCardIsUpdatedNotStartedAgain() {
    XCTAssertNil(resume(live: true, [ask("a", ago: 60)], through: nil))
  }

  // MARK: What a card has shown through

  func testShowingARequestMovesTheMarkToItsTime() {
    let shown = CardState.waiting(ask("a", ago: 60), by: "app", at: now)
    XCTAssertEqual(CardResume.through(nil, after: shown), now.addingTimeInterval(-60))
    let answered = shown.answered("Yes", by: "app", at: now)
    XCTAssertEqual(CardResume.through(nil, after: answered), now.addingTimeInterval(-60))
  }

  func testTheMarkNeverMovesBack() {
    let later = now.addingTimeInterval(-30)
    let older = CardState.waiting(ask("a", ago: 600), by: "app", at: now)
    XCTAssertEqual(CardResume.through(later, after: older), later)
  }

  /// An idle card shows no request: its stamp is the time it went idle, not a request's.
  func testAnIdleCardMovesNothing() {
    XCTAssertNil(CardResume.through(nil, after: .idle(by: "app", at: now)))
    let mark = now.addingTimeInterval(-600)
    XCTAssertEqual(CardResume.through(mark, after: .idle(by: "app", at: now)), mark)
  }

  // MARK: The setting

  func testTheSettingIsOnUnlessTurnedOff() throws {
    XCTAssertTrue(CardSwitches().card)
    let older = try JSONDecoder().decode(CardSwitches.self, from: Data(#"{"nse":true,"bg":false}"#.utf8))
    XCTAssertTrue(older.card, "a phone that never saved it")
    XCTAssertFalse(older.bg)
    var off = CardSwitches()
    off.card = false
    let back = try JSONDecoder().decode(CardSwitches.self, from: JSONEncoder().encode(off))
    XCTAssertFalse(back.card)
  }
}
