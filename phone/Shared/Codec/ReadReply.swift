import Foundation

/// What Siri says to "What does bosun need". Pure: `fetched` is whether CloudKit answered in time, so
/// "nothing waits" is only said when it did; a request the phone already knew is read either way.
enum ReadReply {
  /// The words every reply to a failed fetch starts with; the sentence ends with `problem`.
  static let problemStem = "There was a problem getting bosun's latest activity"
  static let problem = "\(problemStem)."

  // `now`, `calendar` and `locale` are passed separately, as every `SnoozeText` function takes them.
  // swiftlint:disable:next function_parameter_count
  static func text(
    latest: Ask?, snoozed: [SnoozeEntry], fetched: Bool, now: Date, calendar: Calendar,
    locale: Locale
  ) -> String {
    if let latest { return "\(from(latest))\(latest.title). \(latest.body)\(atMacNote(latest))" }
    guard let nextBack = snoozed.map(\.until).min() else {
      return fetched ? "bosun has nothing for you." : "\(problem) Try again in a moment."
    }
    let sentence = SnoozeText.snoozedBack(
      snoozed: snoozed.count, nextBack: nextBack, now: now, calendar: calendar, locale: locale)
    return "\(fetched ? "Nothing new." : problem) \(sentence)"
  }

  /// " It needs you at the Mac." for a request only the Mac can answer, so Siri doesn't leave you waiting to say yes.
  /// Not for a notice, which asks nothing.
  private static func atMacNote(_ ask: Ask) -> String {
    ask.needsMac && !ask.isNotice ? " It needs you at the Mac." : ""
  }

  /// "", or "From work-laptop: " when the ask is not the default deployment's.
  private static func from(_ ask: Ask) -> String {
    ask.deployment == Deployment.fallback ? "" : "From \(ask.deployment): "
  }
}

/// When "Approve in bosun" and "Answer in bosun" must not act. Pure: a failed fetch with no request known is a
/// guess, never "nothing open", so nothing is recorded and Siri says so.
enum VoiceAct {
  /// `reply` is Siri's "Send a message to bosun" (and a Reply to an announced notification).
  enum Action: Sendable { case approve, answer, reply }

  /// The reply when the phrase must not act, or nil when it acts (on `latest`, or on no open ask as today).
  static func refusal(_ action: Action, latest: Ask?, snoozed: Int, fetched: Bool) -> String? {
    let result = action == .approve ? "nothing was approved" : "your answer wasn't sent"
    if let latest, latest.isNotice { return "bosun's latest is only a notice, so \(result)." }
    if let latest { return latest.needsMac ? "That request needs you at the Mac, so \(result)." : nil }
    // A message reply acts on whatever ask it matched, or on none; only an at-the-Mac ask stops it.
    if action == .reply { return nil }
    if !fetched {
      return "\(ReadReply.problemStem), so \(result). Try again in a moment."
    }
    guard snoozed > 0 else { return nil }
    return action == .approve
      ? SnoozeText.approveNothing(snoozed: snoozed) : SnoozeText.answerNothing(snoozed: snoozed)
  }
}
