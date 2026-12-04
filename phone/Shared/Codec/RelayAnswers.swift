// Which Answer the relay acts on for each open ask, and what it becomes: the arguments of
// `bosun phone answer` and the meaning of its exit codes. Pure; the engine does the running.
import Foundation

/// An Answer record read from iCloud, with the record's name and creation date.
struct SeenAnswer: Equatable, Sendable {
  var recordName: String
  var answer: Answer
  var createdAt: Date
}

enum AnswerArgs: Equatable, Sendable {
  case choice(String)
  case text(String)
}

struct AnswerJob: Equatable, Sendable {
  var askId: String
  var recordName: String
  var args: AnswerArgs
}

enum RelayAnswers {
  /// One job per open ask: its earliest unhandled Answer by createdAt, skipping asks whose outcome is done.
  /// Every other Answer seen for a done or closed ask is returned in `handled`; one that lost to the
  /// earliest for an ask still waiting is neither run nor handled, so it waits.
  static func jobs(
    _ seen: [SeenAnswer], open: [ReportAsk], _ state: RelayState
  ) -> (jobs: [AnswerJob], handled: [String]) {
    let asks = Dictionary(open.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
    let ordered = seen.sorted { ($0.createdAt, $0.recordName) < ($1.createdAt, $1.recordName) }
    var jobs: [AnswerJob] = []
    var handled: [String] = []
    var running: Set<String> = []
    for item in ordered where !state.handledAnswers.contains(item.recordName) {
      let askId = item.answer.askId
      guard let ask = asks[askId], !isDone(state.answered[askId]) else {
        handled.append(item.recordName)
        continue
      }
      guard running.insert(askId).inserted else { continue }
      jobs.append(AnswerJob(askId: askId, recordName: item.recordName, args: args(item.answer, for: ask)))
    }
    return (jobs, handled)
  }

  /// "approve" -> ask.yes, "deny" -> ask.no (only when the ask has them); a match by OptionMatch
  /// against options -> .choice; else .text.
  static func args(_ answer: Answer, for ask: ReportAsk) -> AnswerArgs {
    let said = answer.text.trimmingCharacters(in: .whitespacesAndNewlines)
    switch said.lowercased() {
    case "approve": if let yes = ask.yes { return .choice(yes) }
    case "deny": if let no = ask.no { return .choice(no) }
    default: break
    }
    let found = OptionMatch.match(said, options: ask.options, recommended: ask.recommended)
    if let label = found.flatMap({ ask.options[safe: $0.index - 1] }) { return .choice(label) }
    return .text(said.isEmpty ? "" : answer.text)
  }

  /// The outcome for a `bosun phone answer` exit code (nil = unknown, a timeout or a crash).
  static func outcome(exit: Int32?) -> AnswerOutcome {
    switch exit {
    case 0: .typed
    case 1: .nothingTyped
    case 3: .gone
    case 4: .refused
    default: .unknown
    }
  }

  /// True for typed, gone, refused, unknown and answering; false for nothingTyped (and no outcome yet).
  static func isDone(_ outcome: AnswerOutcome?) -> Bool {
    guard let outcome else { return false }
    return outcome != .nothingTyped
  }
}

extension Array {
  fileprivate subscript(safe index: Int) -> Element? { indices.contains(index) ? self[index] : nil }
}
