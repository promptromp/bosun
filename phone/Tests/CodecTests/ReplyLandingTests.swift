import XCTest

@testable import BosunCodec

/// A reply on an item's page from its send until bosun's answer (task:2026-12-08/2mr6nc): its faded bubble stays
/// until the thread shows it, so it never vanishes in between, and an open page reads its Mac often enough.
final class ReplyLandingTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)
  let itemId = "task:2026-12-07/kyg4gd"

  let words = "Add a test for an empty month"

  func reply(_ text: String? = nil, state: CommandState = .done, finished: Date?) -> PendingCompose {
    let text = text ?? words
    var command = Command(
      commandId: "1790000000-a1b2c3", deployment: "Home", action: .compose,
      args: ["text": text, "item": itemId],
      requestedAt: now.addingTimeInterval(-30))
    command.state = state
    command.finishedAt = finished
    return PendingCompose(command: command, saved: true)
  }

  func home(reported: Date, thread: [ComposedEntry] = [], listed: Bool = true) -> MacRecord {
    var status = MacStatus()
    var item = ComposedItem(id: itemId)
    item.thread = thread
    status.items = listed ? [item] : []
    return MacRecord(deployment: "Home", reportedAt: reported, status: status)
  }

  func testDoneIsNotEnoughTheThreadMustShowIt() {
    let done = reply(finished: now.addingTimeInterval(-10))
    let before = home(reported: now.addingTimeInterval(-20))
    XCTAssertFalse(FromYou.landed(done, macs: [before]), "a report from before bosun took it lacks the reply")
    XCTAssertEqual(FromYou.kept([done], macs: [before], now: now).map(\.id), [done.id])
  }

  func testAReportAfterItFinishedHasIt() {
    let done = reply(finished: now.addingTimeInterval(-10))
    XCTAssertTrue(FromYou.landed(done, macs: [home(reported: now.addingTimeInterval(-5))]))
    XCTAssertTrue(FromYou.kept([done], macs: [home(reported: now.addingTimeInterval(-5))], now: now).isEmpty)
  }

  func testYourWordsInTheThreadHaveIt() {
    let done = reply(" Add a test for an empty month\n", finished: nil)
    let listed = home(
      reported: now.addingTimeInterval(-60),
      thread: [ComposedEntry(at: now, from: .you, text: "Add a test for an empty month")])
    XCTAssertTrue(FromYou.landed(done, macs: [listed]))
    let bosunsWords = home(
      reported: now.addingTimeInterval(-60),
      thread: [ComposedEntry(at: now, from: .bosun, text: "Add a test for an empty month")])
    XCTAssertFalse(FromYou.landed(done, macs: [bosunsWords]), "only your lines count")
  }

  func testNotDoneNeverLands() {
    for state in [CommandState.requested, .running, .failed] {
      let sent = reply(state: state, finished: now.addingTimeInterval(-60))
      XCTAssertFalse(FromYou.landed(sent, macs: [home(reported: now)]), "\(state)")
    }
  }

  func testNowhereToShowItLetsItGo() {
    let done = reply(finished: now)
    XCTAssertTrue(FromYou.landed(done, macs: []), "its Mac forgotten")
    XCTAssertTrue(
      FromYou.landed(done, macs: [home(reported: now, listed: false)]), "its item no longer listed")
  }

  /// The demo Mac's steps, read every half second: the reply is always on the page, faded or in the thread, and
  /// bosun's answer follows.
  func testTheReplyNeverVanishesBetweenSendAndAnswer() {
    var command = Command(
      commandId: "1790000000-d4e5f6", deployment: "Home", action: .compose,
      args: ["text": "Add a test for an empty month", "item": "task:2026-12-07/kyg4gd"], requestedAt: now)
    var pending = [PendingCompose(command: command, saved: true)]
    var answered = false
    for step in 0...14 {
      let at = now.addingTimeInterval(Double(step) / 2)
      let macs = DemoData.withReplies(
        DemoData.withCompose(DemoData.macs(now: at), now: at), sent: [command], now: at)
      command = DemoData.taken(command, now: at)
      pending = FromYou.kept(
        pending.map { PendingCompose(command: DemoData.taken($0.command, now: at), saved: true) },
        macs: macs, now: at)
      let thread = FromYou.mac("Home", in: macs)?.status.items.first { $0.id == itemId }?.thread ?? []
      let inThread = thread.contains { $0.from == .you && $0.text == "Add a test for an empty month" }
      XCTAssertTrue(inThread || !pending.isEmpty, "the reply vanished at \(Double(step) / 2) s")
      XCTAssertFalse(inThread && !pending.isEmpty, "shown twice at \(Double(step) / 2) s")
      answered = thread.contains { $0.from == .bosun && $0.text == DemoData.replyAnswer }
    }
    XCTAssertTrue(answered)
  }

  func testAnOpenPageReadsOftenWhileSomethingMoves() {
    XCTAssertEqual(ThreadWatch.delay(replyOnItsWay: true, sinceChange: 3_600), ThreadWatch.replying)
    XCTAssertEqual(ThreadWatch.delay(replyOnItsWay: false, sinceChange: 0), ThreadWatch.lively)
    XCTAssertEqual(ThreadWatch.delay(replyOnItsWay: false, sinceChange: 299), ThreadWatch.lively)
    XCTAssertEqual(ThreadWatch.delay(replyOnItsWay: false, sinceChange: 300), ThreadWatch.quiet)
    XCTAssertLessThanOrEqual(ThreadWatch.replying, 10, "the relay takes commands every 10 s")
  }
}
