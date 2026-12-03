import XCTest

@testable import BosunCodec

final class DayHeaderTests: XCTestCase {
  private var cal: Calendar {
    var calendar = Calendar(identifier: .gregorian)
    calendar.timeZone = TimeZone(identifier: "UTC")!
    return calendar
  }
  private let us = Locale(identifier: "en_US")
  private func date(_ year: Int, _ month: Int, _ day: Int, _ hour: Int = 12, _ min: Int = 0) -> Date {
    cal.date(from: DateComponents(year: year, month: month, day: day, hour: hour, minute: min))!
  }
  private func text(_ day: Date, now: Date) -> String {
    DayHeader.text(day, now: now, calendar: cal, locale: us)
  }

  func testTodayAndYesterday() {
    let now = date(2026, 12, 2, 15)
    XCTAssertEqual(text(date(2026, 12, 2, 1), now: now), "Today")
    XCTAssertEqual(text(date(2026, 12, 1, 23), now: now), "Yesterday")
  }

  func testYesterdayJustAfterMidnight() {
    let now = date(2026, 12, 2, 0, 5)
    XCTAssertEqual(text(date(2026, 12, 1, 23, 59), now: now), "Yesterday")
    XCTAssertEqual(text(date(2026, 12, 2, 0, 1), now: now), "Today")
    XCTAssertNotEqual(text(date(2026, 11, 30, 23, 59), now: now), "Yesterday")
  }

  func testEarlierDayThisYearHasNoYear() {
    let header = text(date(2026, 11, 30), now: date(2026, 12, 2))
    XCTAssertEqual(header, "Mon, Nov 30")
    XCTAssertFalse(header.contains("2026"))
  }

  func testDayLastYearHasTheYear() {
    let header = text(date(2025, 12, 30), now: date(2026, 1, 2))
    XCTAssertTrue(header.contains("2025"), header)
  }
}
