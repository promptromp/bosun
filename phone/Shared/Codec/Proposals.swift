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
