import Foundation

/// What Siri says to "What does bosun need". Pure: `fetched` is whether CloudKit answered in time, so
/// "nothing waits" is only said when it did; a request the phone already knew is read either way.
enum ReadReply {
  static let problem = "There was a problem getting bosun's latest activity."

  // `now`, `calendar` and `locale` are passed separately, as every `SnoozeText` function takes them.
  // swiftlint:disable:next function_parameter_count
  static func text(
    latest: Ask?, snoozed: [SnoozeEntry], fetched: Bool, now: Date, calendar: Calendar,
    locale: Locale
  ) -> String {
    if let latest { return "\(from(latest))\(latest.title). \(latest.body)" }
    guard let nextBack = snoozed.map(\.until).min() else {
      return fetched ? "bosun has nothing for you." : "\(problem) Try again in a moment."
    }
    let sentence = SnoozeText.snoozedBack(
      snoozed: snoozed.count, nextBack: nextBack, now: now, calendar: calendar, locale: locale)
    return "\(fetched ? "Nothing new." : problem) \(sentence)"
  }

  /// "", or "From work-laptop: " when the ask is not the default deployment's.
  private static func from(_ ask: Ask) -> String {
    ask.deployment == Deployment.fallback ? "" : "From \(ask.deployment): "
  }
}
