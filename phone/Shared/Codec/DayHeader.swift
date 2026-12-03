import Foundation

enum DayHeader {
  /// "Today", "Yesterday", then "Mon, Nov 30" in the user's locale (the year only when it is not this year).
  static func text(
    _ day: Date, now: Date = Date(), calendar: Calendar = .current,
    locale: Locale = .current
  ) -> String {
    if calendar.isDate(day, inSameDayAs: now) { return "Today" }
    let yesterday = calendar.date(byAdding: .day, value: -1, to: now)
    if let yesterday, calendar.isDate(day, inSameDayAs: yesterday) { return "Yesterday" }
    var style = Date.FormatStyle(locale: locale, calendar: calendar).weekday(.abbreviated).month(.abbreviated)
      .day()
    if !calendar.isDate(day, equalTo: now, toGranularity: .year) { style = style.year() }
    return day.formatted(style)
  }
}
