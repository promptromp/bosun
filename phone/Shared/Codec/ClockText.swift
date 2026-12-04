import Foundation

/// A time of day as the locale writes it, read in the calendar's zone: the one clock Snooze's words, Siri's
/// and Working's "as of" share.
enum ClockText {
  /// "09:00" and "18:00" in a 24-hour locale (en_GB), "9:00 AM" and "6:00 PM" in a 12-hour one (en_US).
  static func time(_ date: Date, calendar: Calendar, locale: Locale) -> String {
    let formatter = DateFormatter()
    formatter.locale = locale
    formatter.calendar = calendar
    formatter.timeZone = calendar.timeZone
    // "jj" is the locale's own hour style; its template gives a two-digit hour only where the locale writes one.
    formatter.dateFormat =
      DateFormatter.dateFormat(fromTemplate: "jjmm", options: 0, locale: locale) ?? "HH:mm"
    return formatter.string(from: date)
  }
}

/// The words of a Working row for a Mac whose report is not recent.
enum AsOfText {
  /// "as of 14:02" for a report from today, "as of yesterday 17:42" for an earlier day (a Mac's report older
  /// than a day is not shown at all, so only yesterday is possible).
  static func text(_ reportedAt: Date, now: Date, calendar: Calendar, locale: Locale) -> String {
    let time = ClockText.time(reportedAt, calendar: calendar, locale: locale)
    return calendar.isDate(reportedAt, inSameDayAs: now) ? "as of \(time)" : "as of yesterday \(time)"
  }
}
