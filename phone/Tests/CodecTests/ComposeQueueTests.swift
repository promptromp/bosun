import XCTest

@testable import BosunCodec

/// The phone's pending composes and Waiting's From you: where each stands, which rows show, what is kept.
final class ComposeQueueTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)

  func pending(
    _ id: String = "1790000000-a1b2c3", args: [String: String] = ["text": "add a total row"],
    state: CommandState = .requested, result: String = "", saved: Bool = true, age: TimeInterval = 60
  ) -> PendingCompose {
    var command = Command(
      commandId: id, deployment: "Home", action: .compose, args: args,
      requestedAt: now.addingTimeInterval(-age))
    command.state = state
    command.result = result
    return PendingCompose(command: command, saved: saved)
  }

  func mac(_ name: String = "Home", ago: TimeInterval = 60, items: [ComposedItem] = []) -> MacRecord {
    var status = MacStatus()
    status.compose = 1
    status.actions = ["compose"]
    status.items = items
    return MacRecord(deployment: name, reportedAt: now.addingTimeInterval(-ago), status: status)
  }

  func item(
    _ id: String, command: String = "", open: Bool = true, since: TimeInterval = 600,
    updated: TimeInterval = 300
  ) -> ComposedItem {
    var item = ComposedItem(id: id)
    item.command = command
    item.open = open
    item.since = now.addingTimeInterval(-since)
    item.updated = now.addingTimeInterval(-updated)
    return item
  }

  // MARK: Stages

  func testStages() {
    XCTAssertEqual(pending(saved: false).stage(mac: mac(), now: now), .waitingForNetwork)
    XCTAssertEqual(pending().stage(mac: mac(), now: now), .filing)
    let asleep = mac(ago: 7200)
    XCTAssertEqual(pending().stage(mac: asleep, now: now), .queued(lastReport: asleep.reportedAt))
    XCTAssertEqual(pending().stage(mac: nil, now: now), .queued(lastReport: nil))
    XCTAssertEqual(pending(state: .running).stage(mac: asleep, now: now), .filing)
    XCTAssertEqual(
      pending(state: .done, result: "filed task:2026-12-07/kyg4gd accepted").stage(mac: mac(), now: now),
      .filed(item: "task:2026-12-07/kyg4gd"))
    XCTAssertEqual(pending(state: .done, result: "ok").stage(mac: mac(), now: now), .filed(item: nil))
    XCTAssertEqual(
      pending(state: .failed, result: "bosun refused the text (exit 4)").stage(mac: mac(), now: now),
      .notFiled(reason: "bosun refused the text (exit 4)"))
    XCTAssertEqual(pending(state: .expired).stage(mac: mac(), now: now), .notSent)
    XCTAssertEqual(pending(state: .cancelled).stage(mac: mac(), now: now), .cancelled)
  }

  func testStillRequestedAfterADayIsNotSent() {
    XCTAssertEqual(
      pending(age: 86_400).stage(mac: mac(ago: 90_000), now: now), .queued(lastReport: now - 90_000))
    XCTAssertEqual(pending(age: 86_401).stage(mac: mac(ago: 90_000), now: now), .notSent)
  }

  func testWords() {
    XCTAssertEqual(pending(saved: false).words(mac: mac(), macName: "Home", now: now), "waiting for network")
    XCTAssertEqual(pending().words(mac: mac(), macName: "Home", now: now), "filing")
    XCTAssertEqual(
      pending().words(mac: mac(ago: 7200), macName: "Home", now: now),
      "queued \u{00B7} Home last reported 2 h ago")
    XCTAssertEqual(
      pending().words(mac: nil, macName: "Home", now: now), "queued \u{00B7} Home has not reported")
    XCTAssertEqual(
      pending(state: .expired).words(mac: mac(), macName: "Home", now: now), "not sent after 24 h")
    XCTAssertEqual(
      pending(state: .failed, result: "x (exit 2)").words(mac: mac(), macName: "Home", now: now),
      "not filed: x (exit 2)")
  }

  func testCancelAndResend() {
    XCTAssertTrue(pending().canCancel)
    XCTAssertFalse(pending(saved: false).canCancel, "not in iCloud yet: nothing to cancel there")
    XCTAssertFalse(pending(state: .running).canCancel, "the Mac claimed it")
    XCTAssertFalse(pending().canResend(mac: mac(), now: now))
    XCTAssertTrue(pending(state: .failed).canResend(mac: mac(), now: now))
    XCTAssertTrue(pending(state: .expired).canResend(mac: mac(), now: now))
    XCTAssertTrue(pending(age: 90_000).canResend(mac: mac(), now: now))
    XCTAssertFalse(pending(state: .done).canResend(mac: mac(), now: now))
  }

  // MARK: From you

  func testPendingFirstThenItemsNewestFirst() {
    let older = pending("1789990000-aaaaaa", age: 600)
    let newer = pending("1790000000-bbbbbb", age: 30)
    let home = mac(items: [
      item("task:2026-12-07/aaaaab", since: 900), item("task:2026-12-07/aaaaac", since: 100),
    ])
    let work = mac("Work", items: [item("task:2026-12-07/aaaaad", since: 500)])
    let rows = FromYou.rows(pending: [older, newer], macs: [home, work], now: now)
    XCTAssertEqual(
      rows.map(\.id),
      [
        "pending-1790000000-bbbbbb", "pending-1789990000-aaaaaa", "item-Home-task:2026-12-07/aaaaac",
        "item-Work-task:2026-12-07/aaaaad", "item-Home-task:2026-12-07/aaaaab",
      ])
  }

  func testAListedComposeShowsAsItsItem() {
    let compose = pending()
    let home = mac(items: [item("task:2026-12-07/kyg4gd", command: "cmd-1790000000-a1b2c3")])
    XCTAssertEqual(
      FromYou.rows(pending: [compose], macs: [home], now: now).map(\.id), ["item-Home-task:2026-12-07/kyg4gd"]
    )
    XCTAssertEqual(FromYou.item(for: compose, macs: [home])?.id, "task:2026-12-07/kyg4gd")
    let elsewhere = mac("Work", items: [item("task:2026-12-07/kyg4gd", command: "cmd-1790000000-a1b2c3")])
    XCTAssertNil(FromYou.item(for: compose, macs: [elsewhere]), "only its own Mac's items")
  }

  func testRepliesAndCancelledShowNowhere() {
    let reply = pending(args: ["text": "x", "item": "task:2026-12-07/kyg4gd"])
    XCTAssertEqual(FromYou.rows(pending: [reply, pending(state: .cancelled)], macs: [mac()], now: now), [])
  }

  func testClosedItemsShowForADay() {
    let home = mac(items: [
      item("task:2026-12-07/aaaaab", open: false, since: 90_000, updated: 86_000),
      item("task:2026-12-07/aaaaac", open: false, since: 90_000, updated: 86_401),
      item("task:2026-12-07/aaaaad", open: true, since: 900_000, updated: 900_000),
    ])
    XCTAssertEqual(
      FromYou.rows(pending: [], macs: [home], now: now).map(\.id),
      ["item-Home-task:2026-12-07/aaaaab", "item-Home-task:2026-12-07/aaaaad"], "newest filed first")
    var timeless = ComposedItem(id: "task:2026-12-07/aaaaae")
    timeless.open = false
    XCTAssertFalse(FromYou.shown(timeless, now: now))
  }

  func testKept() {
    let listed = pending("1790000000-aaaaaa")
    let home = mac(items: [item("task:2026-12-07/kyg4gd", command: "cmd-1790000000-aaaaaa")])
    let waiting = pending("1790000000-bbbbbb")
    let cancelled = pending("1790000000-cccccc", state: .cancelled)
    var landedReply = pending(
      "1790000000-dddddd", args: ["text": "x", "item": "task:2026-12-07/kyg4gd"], state: .done)
    landedReply.command.finishedAt = now.addingTimeInterval(-120)  // Home reported since
    let failedRecently = pending("1790000000-eeeeee", state: .failed, age: 3600)
    let failedLongAgo = pending("1790000000-ffffff", state: .failed, age: 8 * 86_400)
    let offline = pending("1790000000-gggggg", saved: false, age: 8 * 86_400)
    let kept = FromYou.kept(
      [listed, waiting, cancelled, landedReply, failedRecently, failedLongAgo, offline], macs: [home],
      now: now)
    XCTAssertEqual(kept.map(\.id), ["1790000000-bbbbbb", "1790000000-eeeeee", "1790000000-gggggg"])
  }

  func testTargetsAreTheMacsThatTakeComposeNewestFirst() {
    var old = mac("Old", ago: 30)
    old.status.actions = []
    let rows = FromYou.targets([mac("Home", ago: 600), old, mac("Work", ago: 60)])
    XCTAssertEqual(rows.map(\.deployment), ["Work", "Home"])
  }

  // MARK: Readings

  func testReadings() {
    var base = item("task:2026-12-07/kyg4gd")
    base.state = "accepted"
    XCTAssertEqual(ItemReading.of(base, seen: nil), .open(state: "accepted"))
    var working = base
    working.workingIn = "api"
    XCTAssertEqual(ItemReading.of(working, seen: nil), .working(window: "api"))
    var replied = working
    let first = now.addingTimeInterval(-100)
    replied.thread = [
      .init(at: first, from: .bosun, text: "a"), .init(at: now - 50, from: .you, text: "b"),
      .init(at: now - 10, from: .bosun, text: "c"),
    ]
    XCTAssertEqual(ItemReading.of(replied, seen: nil), .unread(2))
    XCTAssertEqual(ItemReading.of(replied, seen: first), .unread(1))
    XCTAssertEqual(ItemReading.of(replied, seen: ItemReading.newest(replied)), .working(window: "api"))
    var needs = replied
    needs.children = [ComposedChild(id: "out:x/abcdef", needsYou: true)]
    XCTAssertEqual(ItemReading.of(needs, seen: nil), .needsYou, "a child that waits on you counts")
    var closed = base
    closed.open = false
    closed.state = "done"
    closed.workingIn = "api"
    XCTAssertEqual(ItemReading.of(closed, seen: nil), .closed(state: "done"))
    XCTAssertEqual(
      [
        ItemReading.needsYou, .unread(1), .unread(3), .working(window: "api"), .closed(state: "done"),
        .open(state: ""),
      ]
      .map(\.words),
      ["waits on you", "1 reply", "3 replies", "with api", "done", "filed"])
  }
}
