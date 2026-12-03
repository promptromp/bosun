// What a Waiting card shows, as pure rules: its "what happens" line, which buttons it offers, how the
// list folds, and the short age. The cards (Phone/Sources/Waiting) only draw these.
import Foundation

/// The line under a card's title that says what answering does.
struct WhatHappens: Equatable, Sendable {
  var text: String
  /// The view shows this text on two lines at most (a request's own words, not the Mac's).
  var clamped: Bool

  /// The Mac's effect; else the recommendation; else, for an approval, its body; else nothing.
  static func of(_ ask: Ask) -> WhatHappens? {
    let effect = Effect.clean(ask.effect)
    if !effect.isEmpty { return WhatHappens(text: effect, clamped: false) }
    if let label = ask.recommendedLabel {
      return WhatHappens(text: "Recommended: \(label)", clamped: false)
    }
    guard !ask.isChoice else { return nil }
    let body = ask.body.trimmingCharacters(in: .whitespacesAndNewlines)
    return body.isEmpty ? nil : WhatHappens(text: body, clamped: true)
  }
}

/// The buttons of a card, as `AnswerButtons` picks them for each kind of request.
enum CardActions {
  enum Main: Equatable, Sendable {
    case approve
    case recommended(label: String, option: Int)
    case choose
  }

  enum Second: Equatable, Sendable {
    case deny
    case choose
  }

  static func of(_ ask: Ask) -> (main: Main, second: Second?) {
    guard ask.isChoice else { return (.approve, .deny) }
    if let label = ask.recommendedLabel, let option = ask.recommended {
      return (.recommended(label: label, option: option), .choose)
    }
    return (.choose, nil)
  }
}

/// A long list shows its first two and "Show N more"; it never folds just one.
enum WaitingFold {
  static let shown = 2

  static func visible(_ count: Int, unfolded: Bool) -> Int {
    unfolded || count <= shown + 1 ? count : shown
  }

  static func hidden(_ count: Int, unfolded: Bool) -> Int {
    count - visible(count, unfolded: unfolded)
  }
}

/// "now", "4 min", "2 h", "1 d": the age of a request, rounded down.
enum ShortDuration {
  static func text(since: Date, now: Date) -> String {
    let seconds = max(0, now.timeIntervalSince(since))
    switch seconds {
    case ..<60: return "now"
    case ..<3600: return "\(Int(seconds / 60)) min"
    case ..<86400: return "\(Int(seconds / 3600)) h"
    default: return "\(Int(seconds / 86400)) d"
    }
  }
}
