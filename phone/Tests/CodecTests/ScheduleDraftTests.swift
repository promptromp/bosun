import XCTest

@testable import BosunCodec

final class ScheduleDraftTests: XCTestCase {
  private func status(
    _ schedule: Schedule? = Schedule(days: "MTWRF", start: "08:30", awakeUntil: "18:00", startAtLogin: true),
    password: Bool = false
  ) -> MacStatus {
    var status = MacStatus()
    status.schedule = schedule
    status.wakeNeedsPassword = password
    return status
  }

  func testNoScheduleNoEdit() {
    XCTAssertNil(ScheduleDraft(status(nil)))
  }

  func testNothingChangeableNoEdit() {
    XCTAssertNil(ScheduleDraft(status(Schedule(days: "", start: "", awakeUntil: "", startAtLogin: nil))))
  }

  func testUnchangedDraftSendsNothing() throws {
    let draft = try XCTUnwrap(ScheduleDraft(status()))
    XCTAssertEqual(draft.args, [:])
    XCTAssertFalse(draft.canReview)
  }

  func testOnlyWhatChangedIsSent() throws {
    var draft = try XCTUnwrap(ScheduleDraft(status()))
    draft.toggle("S")
    draft.setStart(hour: 9, minute: 5)
    XCTAssertEqual(draft.args, ["BOSUN_DAYS": "MTWRFS", "BOSUN_START_TIME": "09:05"])
    XCTAssertTrue(draft.canReview)
    let command = draft.command(deployment: " Studio ")
    XCTAssertEqual(command.action, .schedule)
    XCTAssertEqual(command.deployment, "Studio")
    XCTAssertEqual(command.args, draft.args)
    XCTAssertNil(CommandText.problem(command))
    XCTAssertEqual(
      CommandText.sentence(command, mac: "Studio", updateVersion: nil),
      "Studio will change its schedule: days Mon–Sat, starts at 09:05.")
  }

  func testChangedBackIsNoChange() throws {
    var draft = try XCTUnwrap(ScheduleDraft(status()))
    draft.toggle("S")
    draft.toggle("S")
    draft.setAwakeUntil(hour: 18, minute: 0)
    XCTAssertEqual(draft.args, [:])
  }

  func testTheLastDayStays() throws {
    var draft = try XCTUnwrap(
      ScheduleDraft(status(Schedule(days: "M", start: "08:30", awakeUntil: "18:00", startAtLogin: nil))))
    draft.toggle("M")
    XCTAssertEqual(draft.days, "M")
    XCTAssertFalse(draft.canReview)
  }

  func testDaysInWeekOrderWhateverTheReportsOrder() throws {
    var draft = try XCTUnwrap(
      ScheduleDraft(status(Schedule(days: "FWM", start: "08:30", awakeUntil: "18:00", startAtLogin: nil))))
    XCTAssertEqual(draft.args, [:], "the same days in another order are no change")
    draft.toggle("T")
    XCTAssertEqual(draft.args["BOSUN_DAYS"], "MTWF")
  }

  func testThePasswordLocksTheWakeButNotAwakeUntil() throws {
    var draft = try XCTUnwrap(ScheduleDraft(status(password: true)))
    XCTAssertTrue(draft.wakeLocked)
    XCTAssertFalse(draft.canChangeDays)
    XCTAssertFalse(draft.canChangeStart)
    XCTAssertTrue(draft.canChangeAwakeUntil)
    draft.toggle("S")
    draft.setStart(hour: 7, minute: 0)
    XCTAssertEqual(draft.days, "MTWRF")
    XCTAssertEqual(draft.start, "08:30")
    XCTAssertFalse(draft.canReview, "a locked change is never sent")
    draft.setAwakeUntil(hour: 20, minute: 30)
    XCTAssertEqual(draft.args, ["BOSUN_AWAKE_UNTIL": "20:30"])
  }

  func testAnUnreadableTimeIsNotOffered() throws {
    var draft = try XCTUnwrap(
      ScheduleDraft(status(Schedule(days: "MTWRF", start: "8.30", awakeUntil: "18:00", startAtLogin: nil))))
    XCTAssertFalse(draft.canChangeStart)
    draft.setStart(hour: 9, minute: 0)
    XCTAssertEqual(draft.args, [:])
  }
}
