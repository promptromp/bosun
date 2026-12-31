// What a Waiting card shows, as pure rules: its "what happens" line, which buttons it offers, how the
// list folds, and the short age. The cards (Phone/Sources/Waiting) only draw these.
import Foundation

/// The line under a card's title that says what answering does.
struct WhatHappens: Equatable, Sendable {
  var text: String
  /// The view shows this text on two lines at most (a request's own words, not the Mac's).
  var clamped: Bool

  /// What Other… on a proposal does, under its words.
  static let proposalNote =
    "Your words go to the orchestrator as a note about this proposal, never as an approval. It may revise the "
    + "proposal, which comes back here to approve."

  /// The line of a request only the Mac can answer.
  static let atMac = "Answer it at the Mac. bosun never answers this one for you."
  /// The line of a long command (`CommandAsk`), answered only from its own page.
  static let command = "Open it to read the whole command, then approve or reject it with Face ID."

  /// That this phone's answer is not sent yet; else why a phone answer missed, for a request back in Waiting; else a
  /// notice's own words, whole; else the Mac's effect; else, for a request only the Mac can answer, where to answer
  /// it; else its body; else nothing. A choice with a recommendation has no body line: its row names the option
  /// (`Recommendation`), and More shows the body.
  static func of(_ ask: Ask) -> WhatHappens? {
    if let unsent = ask.unsent {
      return WhatHappens(text: AnswerUnsent.line(unsent, attempt: ask.unsentTry), clamped: false)
    }
    if let missed = ask.missed { return WhatHappens(text: AnswerMiss.line(missed), clamped: false) }
    if ask.isNotice { return Notice.words(ask).map { WhatHappens(text: $0, clamped: false) } }
    let effect = Effect.clean(ask.effect)
    if !effect.isEmpty { return WhatHappens(text: effect, clamped: false) }
    if ask.isCommand { return WhatHappens(text: command, clamped: false) }
    if ask.needsMac { return WhatHappens(text: atMac, clamped: false) }
    if Recommendation.of(ask) != nil { return nil }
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
    /// bosun only tells me something (`Notice`): a quiet note, and no answer.
    case notice
    /// A long command (`CommandAsk`): one button that opens its page, where it is read whole and answered.
    case review
    /// This phone answered it and the answer is not sent yet (`Ask.unsent`): a note and Send now, never a second
    /// answer.
    case unsent
  }

  /// What the card says in place of the answer buttons.
  static let atMacLabel = "Needs you at the Mac"
  /// The button a long command has in place of the answer buttons, and what the Lock Screen card says.
  static let reviewLabel = "Review command"

  /// The main button of a choice with a recommendation: the option itself is on the row, never on the button
  /// (the same words as the notification's action and Siri's phrase).
  static let useRecommended = "Use recommended"

  /// The button on a proposal's card that opens its page with the Other… box open, for my own words about it.
  static let otherLabel = "Other…"

  /// Whether the card offers Other…: on a proposal, as its page does (never an answer, so a command or a request
  /// only the Mac answers has none).
  static func offersOther(_ ask: Ask) -> Bool {
    offersOther(askId: ask.askId) && !ask.isCommand && ask.takesAnswer
  }
  static func offersOther(askId: String) -> Bool { Proposal.isProposal(askId) }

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
    if ask.unsent != nil { return (.unsent, nil) }
    if ask.isNotice { return (.notice, nil) }
    if ask.isCommand { return (.review, nil) }
    if ask.needsMac { return (.atMac, nil) }
    guard ask.isChoice else { return (.approve, .deny) }
    if let label = ask.recommendedLabel, let option = ask.recommended {
      return (.recommended(label: label, option: option), .choose)
    }
    return (.choose, nil)
  }
}

/// A choice request's recommendation as its row shows it (option A, docs/design/apps-look.md): the option in
/// full, which the row cuts to two lines, and what More opens: the request's own words and the other options.
struct Recommendation: Equatable, Sendable {
  var label: String
  /// The other options, in their order.
  var others: [String]
  /// The request's body, without the "Recommended: …" line a notification's body ends with; "" if none.
  var detail: String

  /// What VoiceOver reads for it, after the title.
  var spoken: String { "Recommended: \(label)" }

  /// Nil for an approval, a choice without a recommendation, a request only the Mac can answer, and one whose answer
  /// is not sent yet.
  static func of(_ ask: Ask) -> Recommendation? {
    guard ask.takesAnswer, let index = ask.recommended, let label = ask.recommendedLabel else { return nil }
    let others = ask.options.enumerated().filter { $0.offset != index - 1 }.map(\.element)
    return Recommendation(label: label, others: others, detail: detail(ask.body, label: label))
  }

  private static func detail(_ body: String, label: String) -> String {
    var lines = body.trimmingCharacters(in: .whitespacesAndNewlines).components(separatedBy: "\n")
    if lines.last?.trimmingCharacters(in: .whitespaces) == "Recommended: \(label)" { lines.removeLast() }
    return lines.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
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

/// The line under a proposal's or a decision's title that says what it is and why it came up: the first line of
/// its body, where bosun puts the recap the orchestrator stored with it (`ledger propose --recap`, a decision's
/// details); a proposal without one leads with what Approve does on which item, its fallback. The page shows the
/// whole body. A request of an agent's own has no such line: its body is the agent's text.
enum CardRecap {
  /// The start of a decision ask's id (bosun's `phone_ids.decision_id`).
  static let decisionIdPrefix = "decision:"

  static func line(_ ask: Ask) -> String? {
    guard Proposal.isProposal(ask.askId) || ask.askId.hasPrefix(decisionIdPrefix), !ask.isCommand else {
      return nil
    }
    return ask.body.split(whereSeparator: \.isNewline)
      .map { $0.trimmingCharacters(in: .whitespaces) }
      .first { !$0.isEmpty }
  }
}
