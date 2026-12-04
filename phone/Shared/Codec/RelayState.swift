// What the relay keeps between runs, in its state file: which asks it saved, which it closed, which
// answers it handled and how each ended, and when it last saved the Mac record. The file is read leniently:
// a key a later build added is ignored, and one an earlier build lacked takes its default.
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
  /// The last report's Mac id (`mac.id`, else `mac.name`), for commands while the report fails.
  var deployment: String?

  static let closedKept: TimeInterval = 86_400

  /// A new field goes here too, and is decoded with `decodeIfPresent` below.
  enum CodingKeys: String, CodingKey {
    case sent, closed, handledAnswers, answered, macDigest, macSavedAt, sweptAt, deployment
  }
}

// In an extension, so the struct keeps its synthesized `init()`.
extension RelayState {
  init(from decoder: any Decoder) throws {
    self.init()
    let keys = try decoder.container(keyedBy: CodingKeys.self)
    sent = try keys.decodeIfPresent([String: Date].self, forKey: .sent) ?? sent
    closed = try keys.decodeIfPresent([String: Date].self, forKey: .closed) ?? closed
    handledAnswers = try keys.decodeIfPresent(Set<String>.self, forKey: .handledAnswers) ?? handledAnswers
    // An outcome a later build added reads as `unknown`: done, and never answered again.
    let outcomes = try keys.decodeIfPresent([String: String].self, forKey: .answered) ?? [:]
    answered = outcomes.mapValues { AnswerOutcome(rawValue: $0) ?? .unknown }
    macDigest = try keys.decodeIfPresent(String.self, forKey: .macDigest) ?? macDigest
    macSavedAt = try keys.decodeIfPresent(Date.self, forKey: .macSavedAt) ?? macSavedAt
    sweptAt = try keys.decodeIfPresent(Date.self, forKey: .sweptAt) ?? sweptAt
    deployment = try keys.decodeIfPresent(String.self, forKey: .deployment) ?? deployment
  }

  /// The state file's bytes: ISO 8601 dates, sorted keys.
  static func encode(_ state: RelayState) throws -> Data {
    try JSONLines.encoder().encode(state)
  }

  /// The state in a state file, or nil when it doesn't decode (the caller sets the file aside).
  static func read(_ data: Data) -> RelayState? {
    try? JSONLines.decoder().decode(RelayState.self, from: data)
  }
}
