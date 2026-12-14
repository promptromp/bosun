// What the relay keeps between runs, in its state file: which asks it saved, which it closed, which
// answers it handled and how each ended, and when it last saved the Mac record. The file is read leniently:
// a key a later build added is ignored, and one an earlier build lacked takes its default.
import Foundation

enum AnswerOutcome: String, Codable, Sendable {
  case answering, typed, nothingTyped, gone, refused, unknown
  /// The phone's answer came after its Mac had closed the request (answered there, or gone from its window): never
  /// run, and listed in the Mac's `missed` as `late` so the phone says so (task:2026-12-14/yfcxr4).
  case late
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
  /// Command id -> the command this relay claimed, without its arguments: `running` while it runs, then its
  /// outcome until the finish lands in iCloud. It is never run again.
  var claimed: [String: Command] = [:]
  /// Command id -> the command, without its arguments, while this relay asks iCloud for the claim. One found here
  /// later had an unknown claim (its reply lost, or the relay gone): it is finished as failed, never run.
  var claiming: [String: Command] = [:]
  /// The `closed` the Closes record last saved holds (nil before the first save), so it is saved again only when the
  /// set changes (`RelayAsks.closesDue`).
  var closesSaved: [String: Date]?
  /// The asks whose `late` answer the last saved Mac record lists in `missed`, and those a Closes record has been saved
  /// for since: the Closes record is saved again (its silent push wakes the phone, which then reads the Mac record)
  /// for a late answer only once the Mac record holds it (`RelayAsks.lateClosesDue`).
  var lateInMac: Set<String> = []
  var lateSaved: Set<String> = []

  static let closedKept: TimeInterval = 86_400
  static let restartedResult = "the relay restarted before it finished"
  static let lostResult = "the relay lost track of this command; it didn't run"

  /// A new field goes here too, and is decoded with `decodeIfPresent` below.
  enum CodingKeys: String, CodingKey {
    case sent, closed, handledAnswers, answered, macDigest, macSavedAt, sweptAt, deployment, claimed, claiming
    case closesSaved, lateInMac, lateSaved
  }

  /// At start: a claim still `running` was left by a relay that died before it finished, and a `claiming` entry by
  /// one that died before it knew whether iCloud gave it the claim. Both end as failed and are finished on the next
  /// commands pass, never run.
  mutating func failInterruptedClaims(at now: Date) {
    for id in claimed.keys where claimed[id]?.state == .running {
      claimed[id]?.state = .failed
      claimed[id]?.result = Self.restartedResult
      claimed[id]?.finishedAt = now
    }
    for id in claiming.keys.sorted() { failClaiming(id, at: now) }
  }

  /// A claim whose answer is unknown: it moves to `claimed` as failed, so its finish is sent (and retried) as any
  /// other claim's, and it is never run.
  mutating func failClaiming(_ id: String, at now: Date) {
    guard var lost = claiming.removeValue(forKey: id) else { return }
    lost.state = .failed
    lost.result = Self.lostResult
    lost.finishedAt = now
    claimed[id] = lost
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
    // Lenient: claims this build can't read are dropped rather than setting the whole file aside.
    claimed = ((try? keys.decodeIfPresent([String: Command].self, forKey: .claimed)) ?? nil) ?? claimed
    claiming = ((try? keys.decodeIfPresent([String: Command].self, forKey: .claiming)) ?? nil) ?? claiming
    closesSaved = try keys.decodeIfPresent([String: Date].self, forKey: .closesSaved)
    lateInMac = try keys.decodeIfPresent(Set<String>.self, forKey: .lateInMac) ?? lateInMac
    lateSaved = try keys.decodeIfPresent(Set<String>.self, forKey: .lateSaved) ?? lateSaved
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
