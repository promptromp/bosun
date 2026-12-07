import XCTest

@testable import BosunCodec

extension Result {
  var isSuccess: Bool { if case .success = self { return true } else { return false } }
}

final class MacControlsTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_100_000)

  func ask(_ id: String, _ mac: String, window: String = "api", ago: TimeInterval) -> Ask {
    Ask(
      askId: id, title: "t", body: "", variant: .active, window: window, category: AskCategory.decide,
      sentAt: now.addingTimeInterval(-ago), deployment: mac)
  }

  // MARK: Rows

  func testRowsUnionOfStatusesAndAsks() {
    let macs = Array(DemoData.macs(now: now).prefix(2))  // Home and Work
    let asks = [
      ask("a", "Home", ago: 120), ask("b", "Home", ago: 900), ask("c", "Cabin", window: "web", ago: 60),
    ]
    let rows = MacRows.build(macs: macs, asks: asks, waiting: [asks[0], asks[2]], now: now)
    XCTAssertEqual(rows.map(\.deployment), ["Cabin", "Home", "Work"])
    let home = rows[1]
    XCTAssertEqual(home.waiting, 1)
    XCTAssertEqual(home.lastRequest, now.addingTimeInterval(-120))
    XCTAssertTrue(home.fresh)
    XCTAssertEqual(home.windows, ["orchestrator", "api", "web"])
    let cabin = rows[0]
    XCTAssertNil(cabin.record)
    XCTAssertFalse(cabin.fresh)
    XCTAssertEqual(cabin.windows, ["web"])
    XCTAssertEqual(rows[2].waiting, 0)
    XCTAssertNil(rows[2].lastRequest)
  }

  func testRowsCleanNamesLikeTheMac() {
    let rec = MacRecord(deployment: " Home|x ", reportedAt: now, status: MacStatus())
    let rows = MacRows.build(macs: [rec], asks: [ask("a", "Home/x", ago: 5)], waiting: [], now: now)
    XCTAssertEqual(rows.map(\.deployment), ["Home/x"])
    XCTAssertNotNil(rows[0].record)
  }

  func testRowsComeOnlyFromReportsAndRequestsInTheFetchWindow() {
    // A request older than the window every reader fetches makes no row and no "last request" (item 12).
    let old = ask("old", "Attic", ago: WaitingRule.fetchWindow + 60)
    let recent = ask("new", "Home", ago: 60)
    let homeOld = ask("home-old", "Home", window: "legacy", ago: 21 * 86_400)
    let rows = MacRows.build(macs: [], asks: [old, recent, homeOld], waiting: [], now: now)
    XCTAssertEqual(rows.map(\.deployment), ["Home"])
    XCTAssertEqual(rows[0].lastRequest, recent.sentAt)
    XCTAssertEqual(rows[0].windows, ["api"])
    // A Mac that reported keeps its row with no request at all.
    let reported = MacRecord(deployment: "Attic", reportedAt: now, status: MacStatus())
    XCTAssertEqual(
      MacRows.build(macs: [reported], asks: [old], waiting: [], now: now).first?.lastRequest, nil)
  }

  func testStaleReportIsNotFresh() {
    let rec = MacRecord(deployment: "Home", reportedAt: now.addingTimeInterval(-901), status: MacStatus())
    XCTAssertFalse(MacRows.build(macs: [rec], asks: [], waiting: [], now: now)[0].fresh)
  }

  func testClosedMapKeysEachEntryByItsMac() {
    var first = MacStatus()
    first.closed = ["x", "y"]
    var second = MacStatus()
    second.closed = ["y", "z"]
    let macs = [
      MacRecord(deployment: "Home", reportedAt: now.addingTimeInterval(-10), status: first),
      MacRecord(deployment: "Work", reportedAt: now, status: second),
    ]
    XCTAssertEqual(
      MacRows.closedMap(macs), ["Home|x": "Home", "Home|y": "Home", "Work|y": "Work", "Work|z": "Work"])
    XCTAssertEqual(MacRows.closedMap([]), [:])
  }

  func testAMacClosesOnlyItsOwnRequests() {
    // Work's list names one of Home's request ids: Home's request stays waiting.
    var work = MacStatus()
    work.closed = ["home-ask"]
    let closed = MacRows.closedMap([MacRecord(deployment: "Work", reportedAt: now, status: work)])
    let homeAsk = ask("home-ask", "Home", ago: 60)
    let workAsk = ask("home-ask", "Work", ago: 60)
    let result = WaitingRule.split(
      asks: [homeAsk], records: WaitingRecords(history: [], answered: [], closed: closed),
      historyStartedAt: .distantPast, now: now)
    XCTAssertEqual(result.waiting.map(\.askId), ["home-ask"])
    XCTAssertTrue(result.add.isEmpty)
    XCTAssertFalse(
      WaitingRule.isGone(
        askId: "home-ask", deployment: "Home", sentAt: homeAsk.sentAt,
        records: WaitingRecords(history: [], answered: [], closed: closed), now: now))
    // The same id from Work itself is closed, and History names Work.
    let own = WaitingRule.split(
      asks: [workAsk], records: WaitingRecords(history: [], answered: [], closed: closed),
      historyStartedAt: .distantPast, now: now)
    XCTAssertTrue(own.waiting.isEmpty)
    XCTAssertEqual(own.add.first?.outcome, .closedOnMac(deployment: "Work"))
    XCTAssertTrue(
      WaitingRule.isGone(
        askId: "home-ask", deployment: "Work", sentAt: workAsk.sentAt,
        records: WaitingRecords(history: [], answered: [], closed: closed), now: now))
  }

  func testAnOldFormatClosedFileClosesNothing() {
    // Before per-Mac keys the file held request id -> Mac.
    let old = ["ask-1": "Home"]
    let homeAsk = ask("ask-1", "Home", ago: 60)
    XCTAssertEqual(
      WaitingRule.split(
        asks: [homeAsk], records: WaitingRecords(history: [], answered: [], closed: old),
        historyStartedAt: .distantPast,
        now: now
      )
      .waiting.count, 1)
  }

  func testDetailAndStateLine() {
    XCTAssertEqual(MacRows.detail(lastRequestAge: "2m ago", waiting: 2), "Last request 2m ago · 2 waiting")
    XCTAssertEqual(MacRows.detail(lastRequestAge: nil, waiting: 0), "No requests yet · 0 waiting")
    XCTAssertEqual(
      MacRows.stateLine(running: true, since: "9:00", reportedAge: "1m ago"),
      "Running since 9:00 · reported 1m ago")
    XCTAssertEqual(
      MacRows.stateLine(running: false, since: nil, reportedAge: "1m ago"), "Stopped · reported 1m ago")
    XCTAssertEqual(MacRows.stateLine(running: nil, since: nil, reportedAge: "1m ago"), "— · reported 1m ago")
  }

  // MARK: Days and times

  func testDaysMapping() {
    XCTAssertEqual(MacDays.selected("MTWRF"), Set("MTWRF"))
    XCTAssertEqual(MacDays.string(Set("FMW")), "MWF")
    XCTAssertEqual(MacDays.toggled("MTWRF", "S"), "MTWRFS")
    XCTAssertEqual(MacDays.toggled("MTWRF", "W"), "MTRF")
    XCTAssertEqual(MacDays.toggled("MTWRF", "U"), "MTWRFU")
    XCTAssertNil(MacDays.toggled("M", "M"), "the last day stays")
    XCTAssertNil(MacDays.toggled("MT", "x"))
    XCTAssertEqual(MacDays.selected("MxT"), Set("MT"))
  }

  func testDaysSummary() {
    XCTAssertEqual(MacDays.summary("MTWRF"), "Mon–Fri")
    XCTAssertEqual(MacDays.summary("MWF"), "Mon, Wed, Fri")
    XCTAssertEqual(MacDays.summary("MT"), "Mon, Tue")
    XCTAssertEqual(MacDays.summary("SU"), "Sat, Sun")
    XCTAssertEqual(MacDays.summary(""), "—")
  }

  func testClockTime() {
    XCTAssertEqual(ClockTime.format(hour: 8, minute: 5), "08:05")
    XCTAssertEqual(ClockTime.format(hour: 18, minute: 0), "18:00")
    XCTAssertEqual(ClockTime.format(hour: 30, minute: -3), "23:00")
    XCTAssertEqual(ClockTime.parse("08:30")?.hour, 8)
    XCTAssertEqual(ClockTime.parse("08:30")?.minute, 30)
    XCTAssertNil(ClockTime.parse("8:30"))
    XCTAssertNil(ClockTime.parse("24:00"))
    XCTAssertNil(ClockTime.parse("12:60"))
    XCTAssertNil(ClockTime.parse(""))
    XCTAssertNil(ClockTime.parse("+1:30"))
  }

  func testFormattedTimesPassTheMacTable() {
    for (hour, minute) in [(0, 0), (8, 5), (23, 59)] {
      let command = Command(
        commandId: "1", deployment: "Home", action: .schedule,
        args: ["BOSUN_START_TIME": ClockTime.format(hour: hour, minute: minute)], requestedAt: now)
      guard case .success = CommandTable.argv(command) else { return XCTFail("\(hour):\(minute)") }
    }
  }

  // MARK: Controls

  func status(_ scenario: String) -> MacStatus { DemoData.macStatus(scenario: scenario) ?? MacStatus() }

  func testControlsPerScenario() {
    let current = MacControls(status("current"))
    XCTAssertTrue(current.days && current.start && current.awakeUntil && current.startAtLogin)
    XCTAssertFalse(current.restart || current.update || current.startBosun || current.showPasswordNote)
    XCTAssertTrue(current.stop)

    XCTAssertTrue(MacControls(status("outdated")).restart)
    XCTAssertTrue(MacControls(status("update")).update)

    let stopped = MacControls(status("stopped"))
    XCTAssertTrue(stopped.startBosun)
    XCTAssertFalse(stopped.stop || stopped.restart)

    let password = MacControls(status("password"))
    XCTAssertFalse(password.days || password.start)
    XCTAssertTrue(password.awakeUntil && password.startAtLogin && password.showPasswordNote)
  }

  func testUnknownFieldsDisableTheirControls() {
    let empty = MacControls(MacStatus())
    XCTAssertFalse(empty.days || empty.start || empty.awakeUntil || empty.startAtLogin)
    XCTAssertFalse(empty.restart || empty.update || empty.stop || empty.startBosun || empty.showPasswordNote)
    var partial = MacStatus(
      running: true,
      schedule: Schedule(
        days: "MTWRF", start: "", awakeUntil: "18:00",
        startAtLogin: false))
    partial.agents = [AgentStatus(agent: "Claude Code", version: "2.1", windows: 1, outdated: 0)]
    let controls = MacControls(partial)
    XCTAssertTrue(controls.days && controls.awakeUntil)
    XCTAssertFalse(controls.start || controls.restart)
  }

  // MARK: The sheet

  func command(_ action: CommandAction, _ args: [String: String] = [:]) -> Command {
    Command(commandId: "1", deployment: "Home", action: action, args: args, requestedAt: now)
  }

  func testSentencesAndRunsLines() {
    XCTAssertEqual(
      CommandText.sentence(command(.refresh), mac: "Home", updateVersion: nil),
      "Home will restart its idle windows on the new version of their agent.")
    XCTAssertEqual(
      CommandText.sentence(command(.update), mac: "Home", updateVersion: "v2026.12.02"),
      "Home will update bosun to the newest version (v2026.12.02 is available).")
    XCTAssertEqual(
      CommandText.sentence(command(.update), mac: "Home", updateVersion: nil),
      "Home will update bosun to the newest version.")
    XCTAssertEqual(
      CommandText.sentence(command(.start), mac: "Work", updateVersion: nil), "Work will start bosun now.")
    XCTAssertTrue(
      CommandText.sentence(command(.stop, ["letFinish": "true"]), mac: "Home", updateVersion: nil)
        .contains("once its windows finish"))
    XCTAssertTrue(
      CommandText.sentence(command(.stop, ["letFinish": "false"]), mac: "Home", updateVersion: nil)
        .contains("now, windows included"))
    let sched = command(
      .schedule, ["BOSUN_DAYS": "MTWRF", "BOSUN_START_AT_LOGIN": "0", "BOSUN_START_TIME": "08:30"])
    XCTAssertEqual(
      CommandText.sentence(sched, mac: "Home", updateVersion: nil),
      "Home will change its schedule: days Mon–Fri, starts at 08:30, start at login off.")

    XCTAssertEqual(CommandText.runsLine(command(.refresh), mac: "Home"), "Runs `bosun refresh` on Home")
    XCTAssertEqual(
      CommandText.runsLine(command(.stop, ["letFinish": "false"]), mac: "Home"),
      "Runs `bosun quit --stop-now` on Home")
    XCTAssertEqual(
      CommandText.runsLine(command(.refresh, ["x": "1"]), mac: "Home"), "refresh takes no arguments")
  }

  func testDraftBuildsTheCommandTheSheetChecks() {
    let command = Command.draft(
      deployment: " Home|x ", action: .schedule, args: ["BOSUN_START_TIME": "08:30"], now: now)
    XCTAssertEqual(command.deployment, "Home/x")
    XCTAssertEqual(command.state, .requested)
    XCTAssertEqual(command.requestedAt, now)
    XCTAssertTrue(command.commandId.hasPrefix("\(Int(now.timeIntervalSince1970))-"))
    XCTAssertNil(CommandText.problem(command))
    let bad = Command.draft(
      deployment: "Home", action: .schedule, args: ["BOSUN_START_TIME": "25:00"], now: now)
    XCTAssertEqual(CommandText.problem(bad), "BOSUN_START_TIME must be HH:MM, 24-hour")
    XCTAssertEqual(
      CommandText.problem(Command.draft(deployment: "Home", action: .schedule)),
      "schedule needs at least one of \(CommandTable.scheduleKeys.joined(separator: ", "))")
    XCTAssertNil(CommandText.problem(Command.draft(deployment: "Home", action: .refresh)))
  }

  func testOneClockValidator() {
    for text in [
      "00:00", "08:30", "23:59", "24:00", "8:30", "12:60", "+1:30", "08:3", "", "08:30\n", "０８:30",
    ] {
      XCTAssertEqual(
        ClockTime.parse(text) != nil,
        CommandTable.argv(
          Command.draft(deployment: "H", action: .schedule, args: ["BOSUN_START_TIME": text], now: now)
        ).isSuccess, text)
    }
  }

  func testAnEmptyUpdateVersionReadsAsNone() {
    XCTAssertEqual(
      CommandText.sentence(command(.update), mac: "Home", updateVersion: ""),
      "Home will update bosun to the newest version.")
  }

  func testPollNoteAfterThreeFailuresInARow() {
    XCTAssertNil(CommandText.pollNote(failures: 0))
    XCTAssertNil(CommandText.pollNote(failures: 2))
    XCTAssertEqual(CommandText.pollNote(failures: 3), "Can't check on it right now")
    XCTAssertEqual(CommandText.pollNote(failures: 9), "Can't check on it right now")
    XCTAssertFalse(CommandText.cloudDown.contains("CKError"))
  }

  func testEveryActionHasWords() {
    for action in CommandAction.allCases {
      XCTAssertEqual(CommandText.buttonTitle(action), "\(CommandText.verb(action)) with Face ID")
    }
    XCTAssertEqual(CommandText.buttonTitle(.update), "Update with Face ID")
  }

  func testMessageSentence() {
    let message = command(.message, ["window": "api", "text": "ship it"])
    XCTAssertEqual(
      CommandText.sentence(message, mac: "Home", updateVersion: nil), "Send your message to “api” on Home.")
    XCTAssertEqual(CommandText.buttonTitle(.message), "Send with Face ID")
    XCTAssertEqual(
      CommandText.runsLine(message, mac: "Home"), "Runs `bosun send --no-item api -` on Home\n“ship it”")
    let long = command(.message, ["window": "api", "text": String(repeating: "x", count: 300)])
    XCTAssertEqual(
      CommandText.runsLine(long, mac: "Home"),
      "Runs `bosun send --no-item api -` on Home\n“\(String(repeating: "x", count: 200))…”")
    XCTAssertEqual(CommandText.runsLine(command(.message), mac: "Home"), "message needs window and text")
  }

  func testStateLines() {
    XCTAssertEqual(CommandText.stateLine(.requested, result: "", mac: "Home", macFresh: true), "Sent")
    XCTAssertEqual(
      CommandText.stateLine(.requested, result: "", mac: "Home", macFresh: false),
      "Waiting for Home to wake")
    XCTAssertEqual(CommandText.stateLine(.running, result: "", mac: "Home", macFresh: false), "Running")
    XCTAssertEqual(
      CommandText.stateLine(.done, result: "would run: bosun refresh", mac: "Home", macFresh: true), "Done")
    XCTAssertEqual(
      CommandText.stateLine(.done, result: "queued", mac: "Home", macFresh: true),
      "Delivered, it takes it when its turn ends", "a message a busy agent queued: final, not a bare Done")
    XCTAssertEqual(CommandText.stateLine(.done, result: "ok", mac: "Home", macFresh: true), "Done")
    XCTAssertEqual(
      CommandText.stateLine(.failed, result: "exit 1", mac: "Home", macFresh: true), "Failed: exit 1")
    XCTAssertEqual(CommandText.stateLine(.failed, result: "", mac: "Home", macFresh: true), "Failed")
    XCTAssertEqual(CommandText.stateLine(.expired, result: "", mac: "Home", macFresh: true), "Expired")
    XCTAssertEqual(CommandAction.allCases.count, 7)
    XCTAssertEqual(
      [CommandState.requested, .running, .done, .failed, .expired, .cancelled].map(CommandText.isFinal),
      [false, false, true, true, true, true])
  }
}
