// What a Waiting card shows, as pure rules: its "what happens" line, which buttons it offers, how the
// list folds, and the short age. The cards (Phone/Sources/Waiting) only draw these.
import Foundation

/// The line under a card's title that says what answering does.
struct WhatHappens: Equatable, Sendable {
  var text: String
  /// The view shows this text on two lines at most (a request's own words, not the Mac's).
  var clamped: Bool

  /// The line of a request only the Mac can answer.
  static let atMac = "Answer it at the Mac. bosun never answers this one for you."

  /// Why a phone answer missed, for a request back in Waiting; else the Mac's effect; else, for a request only the
  /// Mac can answer, where to answer it; else the recommendation; else its body; else nothing.
  static func of(_ ask: Ask) -> WhatHappens? {
    if let missed = ask.missed { return WhatHappens(text: AnswerMiss.line(missed), clamped: false) }
    let effect = Effect.clean(ask.effect)
    if !effect.isEmpty { return WhatHappens(text: effect, clamped: false) }
    if ask.needsMac { return WhatHappens(text: atMac, clamped: false) }
    if let label = ask.recommendedLabel {
      return WhatHappens(text: "Recommended: \(label)", clamped: false)
    }
    let body = ask.body.trimmingCharacters(in: .whitespacesAndNewlines)
    return body.isEmpty ? nil : WhatHappens(text: body, clamped: true)
  }
}

/// The buttons of a card for each kind of request.
enum CardActions {
  enum Main: Equatable, Sendable {
    case approve
    case recommended(label: String, option: Int)
    case choose
    /// No answer button: the request is the agent's own dialog, and the card says it needs the Mac.
    case atMac
  }

  /// What the card says in place of the answer buttons.
  static let atMacLabel = "Needs you at the Mac"

  enum Second: Equatable, Sendable {
    case deny
    case choose
  }

  /// What the no button says: Reject for a proposal, as bosun calls that answer; Deny for every other request.
  static func denyLabel(_ ask: Ask) -> String { denyLabel(askId: ask.askId) }
  static func denyLabel(askId: String) -> String {
    Proposal.isProposal(askId) ? Proposal.rejectLabel : "Deny"
  }

  static func of(_ ask: Ask) -> (main: Main, second: Second?) {
    if ask.needsMac { return (.atMac, nil) }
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
