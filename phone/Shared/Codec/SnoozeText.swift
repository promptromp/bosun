import Foundation

/// The words Snooze shows and Siri says. Clock times are read in the given calendar's zone, so a
/// moment is the same `Date` wherever it is read; "tomorrow" means the calendar day after `now`'s.
enum SnoozeText {
  private static func clock(_ date: Date, calendar: Calendar, locale: Locale) -> String {
    ClockText.time(date, calendar: calendar, locale: locale)
  }

  private static func isToday(_ date: Date, now: Date, calendar: Calendar) -> Bool {
    calendar.isDate(date, inSameDayAs: now)
  }

  /// A choice's menu label: "In an hour (15:32)", "This evening (18:00)", "Tomorrow morning (09:00)".
  static func label(
    _ choice: SnoozeChoice, until: Date, now: Date, calendar: Calendar, locale: Locale
  ) -> String {
    let time = clock(until, calendar: calendar, locale: locale)
    let today = isToday(until, now: now, calendar: calendar)
    switch choice {
    case .hour: return "In an hour (\(time))"
    case .evening: return "\(today ? "This" : "Tomorrow") evening (\(time))"
    case .morning: return "\(today ? "This" : "Tomorrow") morning (\(time))"
    }
  }

  /// "until 17:00", or "until tomorrow 09:00".
  static func until(_ date: Date, now: Date, calendar: Calendar, locale: Locale) -> String {
    let time = clock(date, calendar: calendar, locale: locale)
    return isToday(date, now: now, calendar: calendar) ? "until \(time)" : "until tomorrow \(time)"
  }

  /// When a request expires, for a card too old for any choice: "Expires at 15:02".
  static func expires(sentAt: Date, now: Date, calendar: Calendar, locale: Locale) -> String {
    let expiry = sentAt.addingTimeInterval(WaitingRule.maxAge)
    let time = clock(expiry, calendar: calendar, locale: locale)
    return isToday(expiry, now: now, calendar: calendar)
      ? "Expires at \(time)" : "Expires tomorrow at \(time)"
  }

  /// What Siri reads when nothing is new but some are snoozed.
  static func readNothingNew(
    snoozed: Int, nextBack: Date, now: Date, calendar: Calendar, locale: Locale
  ) -> String {
    "Nothing new. "
      + snoozedBack(
        snoozed: snoozed, nextBack: nextBack, now: now, calendar: calendar, locale: locale)
  }

  /// "2 snoozed, the next back at 17:00." / "1 snoozed, back tomorrow at 09:00." (shared by Siri's replies).
  static func snoozedBack(
    snoozed: Int, nextBack: Date, now: Date, calendar: Calendar, locale: Locale
  ) -> String {
    let time = clock(nextBack, calendar: calendar, locale: locale)
    let when =
      isToday(nextBack, now: now, calendar: calendar) ? "at \(time)" : "tomorrow at \(time)"
    return "\(snoozed) snoozed, \(snoozed == 1 ? "" : "the next ")back \(when)."
  }

  static func approveNothing(snoozed: Int) -> String {
    "Nothing to approve. \(snoozed) snoozed."
  }

  static func answerNothing(snoozed: Int) -> String {
    "Nothing to answer. \(snoozed) snoozed."
  }
}
