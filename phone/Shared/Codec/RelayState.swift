// What the relay keeps between runs, in its state file: which asks it saved, which it closed, which
// answers it handled and how each ended, and when it last saved the Mac record.
import Foundation

enum AnswerOutcome: String, Codable, Sendable {
  case answering, typed, nothingTyped, gone, refused, unknown
}

struct RelayState: Codable, Equatable, Sendable {
  /// Ask id -> when it was saved.
  var sent: [String: Date] = [:]
  /// Ask id -> when it was closed; an id stays 24 hours, so a late reader still learns it closed.
  var closed: [String: Date] = [:]
  /// Answer record names already dealt with.
  var handledAnswers: Set<String> = []
  /// Ask id -> how its answer ended.
  var answered: [String: AnswerOutcome] = [:]
  var macDigest: String?
  var macSavedAt: Date?
  var sweptAt: Date?
  /// The last report's `mac.name`, for commands while the report fails.
  var deployment: String?

  static let closedKept: TimeInterval = 86_400
}
