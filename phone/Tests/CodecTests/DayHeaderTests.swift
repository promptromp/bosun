import XCTest

@testable import BosunCodec

final class DayHeaderTests: XCTestCase {
    private var cal: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "UTC")!
        return c
    }
    private let us = Locale(identifier: "en_US")
    private func date(_ y: Int, _ m: Int, _ d: Int, _ h: Int = 12, _ min: Int = 0) -> Date {
        cal.date(from: DateComponents(year: y, month: m, day: d, hour: h, minute: min))!
    }
    private func text(_ day: Date, now: Date) -> String { DayHeader.text(day, now: now, calendar: cal, locale: us) }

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
        let t = text(date(2026, 11, 30), now: date(2026, 12, 2))
        XCTAssertEqual(t, "Mon, Nov 30")
        XCTAssertFalse(t.contains("2026"))
    }

    func testDayLastYearHasTheYear() {
        let t = text(date(2025, 12, 30), now: date(2026, 1, 2))
        XCTAssertTrue(t.contains("2025"), t)
    }
}
