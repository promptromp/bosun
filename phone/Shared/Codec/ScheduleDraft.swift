// The Schedule section's Edit sheet, pure: what a Mac's report lets the owner change, the draft they make of it, and
// the one `schedule` command that carries only what changed. The page shows the report; the sheet edits this draft;
// the command sheet then confirms it with Face ID (docs/design/phone.md, "Commands").
import Foundation

struct ScheduleDraft: Equatable, Sendable {
  /// The schedule as the Mac reported it, which the draft starts from and is compared with.
  let reported: Schedule
  let controls: MacControls
  /// The days as letters of `MacDays.letters`; never empty (`toggle` refuses to clear the last day).
  private(set) var days: String
  /// `HH:mm`, as the Mac's settings carry them.
  private(set) var start: String
  private(set) var awakeUntil: String

  /// nil when the Mac has reported no schedule, or nothing in it can change: then the page offers no Edit.
  init?(_ status: MacStatus) {
    guard let schedule = status.schedule else { return nil }
    reported = schedule
    controls = MacControls(status)
    days = schedule.days
    start = schedule.start
    awakeUntil = schedule.awakeUntil
    guard canChangeDays || canChangeStart || canChangeAwakeUntil || wakeLocked else { return nil }
  }

  /// The days and the start time move the Mac's wake, which needs its password when it says so: they are shown,
  /// locked, and never sent.
  var wakeLocked: Bool { controls.showPasswordNote }
  var canChangeDays: Bool { controls.days }
  var canChangeStart: Bool { controls.start && ClockTime.parse(reported.start) != nil }
  var canChangeAwakeUntil: Bool { controls.awakeUntil && ClockTime.parse(reported.awakeUntil) != nil }

  /// Flips a day; a locked one, an unknown letter, or the last day left, stays as it is.
  mutating func toggle(_ letter: Character) {
    guard canChangeDays, let next = MacDays.toggled(days, letter) else { return }
    days = next
  }

  mutating func setStart(hour: Int, minute: Int) {
    if canChangeStart { start = ClockTime.format(hour: hour, minute: minute) }
  }

  mutating func setAwakeUntil(hour: Int, minute: Int) {
    if canChangeAwakeUntil { awakeUntil = ClockTime.format(hour: hour, minute: minute) }
  }

  /// The keys that changed and may change: what the command sends, and all its sentence names.
  var args: [String: String] {
    var out: [String: String] = [:]
    if canChangeDays, MacDays.selected(days) != MacDays.selected(reported.days) {
      out["BOSUN_DAYS"] = MacDays.string(MacDays.selected(days))
    }
    if canChangeStart, start != reported.start { out["BOSUN_START_TIME"] = start }
    if canChangeAwakeUntil, awakeUntil != reported.awakeUntil { out["BOSUN_AWAKE_UNTIL"] = awakeUntil }
    return out
  }

  /// Review is on once something changed.
  var canReview: Bool { !args.isEmpty }

  /// The command the review confirms: one `schedule` for every change.
  func command(deployment: String, now: Date = Date()) -> Command {
    Command.draft(deployment: deployment, action: .schedule, args: args, now: now)
  }
}
