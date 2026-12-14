// What settled a request handled elsewhere (task:2026-12-14/6km46j): bosun's Mac status lists, for each proposal or
// decision that left its report in the last day, the answer, where it was given and when
// (docs/design/phone-relay.md, "What settled a request"). The card and History then say "Approved at the Mac, 09:24"
// or "Answered at the Mac, 09:21: 6b" where they said only that the request was handled at the Mac.
import Foundation

/// One entry of a Mac status's `settled`: the answer (a word such as Approved, or with `choice` the option chosen or
/// the owner's own words), where (`mac`, or `phone` for another device) and when. Written by bosun, never the relay.
struct SettledAsk: Codable, Equatable, Sendable {
  static let phone = "phone"

  var ask: String
  var answer: String
  /// `mac` or `phone`; a word a later bosun adds reads as the Mac.
  var place: String
  var at: Date
  var choice: Bool = false

  private enum CodingKeys: String, CodingKey {
    case ask, answer
    case place = "where"
    case at, choice
  }

  init(ask: String, answer: String, place: String, at: Date, choice: Bool = false) {
    self.ask = ask
    self.answer = answer
    self.place = place
    self.at = at
    self.choice = choice
  }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    ask = try container.decode(String.self, forKey: .ask)
    answer = try container.decode(String.self, forKey: .answer)
    place = try container.decode(String.self, forKey: .place)
    at = try container.decode(Date.self, forKey: .at)
    choice = container.lenient(Bool.self, .choice) ?? false
  }
}

extension MacRows {
  /// The union of the Macs' `settled` lists, keyed as `closedMap` ("<Mac>|<askId>").
  static func settledMap(_ macs: [MacRecord]) -> [String: SettledAsk] {
    var out: [String: SettledAsk] = [:]
    for mac in macs {
      let name = Deployment.clean(mac.deployment)
      for settled in mac.status.settled { out[ClosedKey.key(deployment: name, askId: settled.ask)] = settled }
    }
    return out
  }
}

/// The calendar and locale a time is written in: the phone's own, or a test's.
struct TimeWords: Sendable {
  var calendar: Calendar = .current
  var locale: Locale = .current
}

enum SettledText {
  /// "Approved at the Mac, 09:24", "Rejected on another device, 09:24" or, for a choice, "Answered at the Mac, 09:21:
  /// 6b" (the answer last, so that a short line cuts the answer, never where or when).
  static func line(_ settled: SettledAsk, now: Date, words: TimeWords = TimeWords()) -> String {
    let place = settled.place == SettledAsk.phone ? "on another device" : "at the Mac"
    let when = when(settled.at, now: now, words: words)
    return settled.choice
      ? "Answered \(place), \(when): \(settled.answer)" : "\(settled.answer) \(place), \(when)"
  }

  /// The time today, "yesterday" and the time, else the day and the time.
  static func when(_ at: Date, now: Date, words: TimeWords) -> String {
    let (calendar, locale) = (words.calendar, words.locale)
    let time = Date.FormatStyle(
      date: .omitted, time: .shortened, locale: locale, calendar: calendar, timeZone: calendar.timeZone)
    if calendar.isDate(at, inSameDayAs: now) { return at.formatted(time) }
    let yesterday = calendar.date(byAdding: .day, value: -1, to: now) ?? now
    if calendar.isDate(at, inSameDayAs: yesterday) { return "yesterday \(at.formatted(time))" }
    return at.formatted(
      Date.FormatStyle(
        date: .abbreviated, time: .shortened, locale: locale, calendar: calendar, timeZone: calendar.timeZone)
    )
  }

  /// The line under a request in History that its Mac closed, while the Mac says what settled it (a day, as
  /// `closed`); nil for one this phone answered or dismissed, or that the Mac says nothing of.
  static func historyLine(
    _ entry: HistoryEntry, settled: [String: SettledAsk], now: Date, words: TimeWords = TimeWords()
  ) -> String? {
    switch entry.outcome {
    case .closedOnMac, .ended: break
    case .answered, .dismissed, .expired: return nil
    }
    guard let found = settled[ClosedKey.key(deployment: entry.deployment, askId: entry.askId)] else {
      return nil
    }
    return line(found, now: now, words: words)
  }
}
