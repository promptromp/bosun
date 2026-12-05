// An orchestrator proposal on the phone (docs/design/phone-relay.md, "Proposals on the phone"): bosun's report sends
// it as an ask of kind `proposal`, whose id `proposal:<item>:<version>` the phone knows it by, everywhere (the
// notification only has the id and `meta`). An answerable one is an approval behind Face ID whose no is Reject.
import Foundation

enum Proposal {
  /// The start of every proposal ask's id (bosun's `phone_ids.proposal_id`).
  static let idPrefix = "proposal:"
  /// bosun's no for a proposal (`bosun phone answer --choice Reject`), which the phone's buttons say too.
  static let rejectLabel = "Reject"

  static func isProposal(_ askId: String) -> Bool { askId.hasPrefix(idPrefix) }
}

/// Other… on a proposal (docs/design/phone-relay.md, "Other…: your own words about a proposal"): my words about it,
/// typed or dictated behind Face ID, which bosun records as a note and sends to the orchestrator, never an approval.
/// The proposal stays open, so Approve or Reject may still follow; an answerable proposal and one at the Mac alike.
enum ProposalNote {
  /// The Answer's `via` for words about a proposal; any other text to a proposal is refused.
  static let via = "in-app-other"
  /// bosun's limit for the words (lib/phone_notes.py's NOTE_MAX).
  static let limit = 1500

  static func isNote(_ answer: Answer) -> Bool {
    Proposal.isProposal(answer.askId) && answer.via == via
  }

  /// How much of my words the Waiting row shows under the proposal ("You wrote: …").
  static let shownOnRow = 120

  /// The row's line: what I last wrote about the proposal, cut to `shownOnRow` characters.
  static func wroteLine(_ text: String) -> String {
    let words = text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
    return "You wrote: " + (words.count > shownOnRow ? String(words.prefix(shownOnRow - 1)) + "…" : words)
  }

  typealias Notes = [String: String]

  /// The notes the phone keeps after one more: only the requests still listed, so they never outgrow Waiting.
  static func kept(_ notes: Notes, open: Set<String>, adding words: String, for id: String) -> Notes {
    notes.filter { open.contains($0.key) }.merging([id: words]) { _, new in new }
  }

  /// The words as bosun takes them: trimmed; nil when nothing is left or they are over the limit.
  static func words(_ text: String) -> String? {
    let said = text.trimmingCharacters(in: .whitespacesAndNewlines)
    return said.isEmpty || said.count > limit ? nil : said
  }
}

/// A proposal's "what it is about" line under the title ("GitHub PR · merge · acme/web#9"): one short line.
enum Subtitle {
  static let limit = 200

  static func clean(_ raw: String?) -> String {
    let words = (raw ?? "").split(whereSeparator: \.isWhitespace).joined(separator: " ")
    return String(words.prefix(limit))
  }
}

/// The notification category a request is shown with, which may differ from its record's: a proposal's approval
/// offers Approve and Reject only (bosun takes no typed answer to a proposal).
enum NotificationCategory {
  static let proposal = "ASK_PROPOSAL"

  static func of(askId: String, category: String) -> String {
    Proposal.isProposal(askId) && category == AskCategory.decideAuth ? proposal : category
  }
}
