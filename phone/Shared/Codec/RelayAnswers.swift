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
  /// Words about a proposal (ProposalNote): run with the record as `--answer`, and never the ask's outcome.
  var note: Bool = false
}

/// What one poll's Answers come to: the jobs to run, the Answers already settled, the ones refused, and the first
/// Answer to each request closed lately (`RelayAsks.lateWatch`), which came after its Mac closed it: never run, and
/// its request's outcome becomes `late`.
struct RelayAnswerPlan: Equatable, Sendable {
  var jobs: [AnswerJob]
  var handled: [String]
  var refused: [SeenAnswer]
  var late: [SeenAnswer] = []
}

enum RelayAnswers {
  /// One job per open ask: its earliest unhandled Answer by createdAt, skipping asks whose outcome is done.
  /// Every other Answer seen for a done or closed ask is returned in `handled`; one that lost to the
  /// earliest for an ask still waiting is neither run nor handled, so it waits. A locked Answer, or one to an
  /// ask at the Mac, is `refused`: never run, and it uses up only itself, so a later Answer may still run. A long
  /// command (`CommandAsk`) is at the Mac but for the request view's own answer, which is run. Words about a
  /// proposal (ProposalNote) are their own job, at the Mac too, and leave the ask waiting for its Approve or
  /// Reject; any other text to a proposal is refused, as bosun would. `closed`: the asks closed lately whose answers
  /// are still read (`RelayAsks.lateWatch`); the earliest Answer to one is `late`, words about a proposal excepted.
  static func jobs(
    _ seen: [SeenAnswer], open: [ReportAsk], _ state: RelayState, closed: Set<String> = []
  ) -> RelayAnswerPlan {
    let asks = Dictionary(open.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
    let ordered = seen.sorted { ($0.createdAt, $0.recordName) < ($1.createdAt, $1.recordName) }
    var plan = RelayAnswerPlan(jobs: [], handled: [], refused: [])
    var running: Set<String> = []
    var lateFor = closed
    for item in ordered where !state.handledAnswers.contains(item.recordName) {
      let askId = item.answer.askId
      guard let ask = asks[askId], !isDone(state.answered[askId]) else {
        if asks[askId] == nil, !ProposalNote.isNote(item.answer), lateFor.remove(askId) != nil {
          plan.late.append(item)
        } else {
          plan.handled.append(item.recordName)
        }
        continue
      }
      if ProposalNote.isNote(item.answer) {
        if let words = ProposalNote.words(item.answer.text), !item.answer.locked {
          plan.jobs.append(
            AnswerJob(askId: askId, recordName: item.recordName, args: .text(words), note: true))
        } else {
          plan.refused.append(item)
        }
        continue
      }
      if item.answer.locked || (ask.atMac && !fromCommandView(item.answer, ask)) {
        plan.refused.append(item)
        continue
      }
      let made = args(item.answer, for: ask)
      if Proposal.isProposal(askId), case .text = made {
        plan.refused.append(item)
        continue
      }
      guard running.insert(askId).inserted else { continue }
      plan.jobs.append(AnswerJob(askId: askId, recordName: item.recordName, args: made))
    }
    return plan
  }

  /// The answer the request's view gives a long command (`CommandAsk.via`), for an ask bosun sent as one.
  private static func fromCommandView(_ answer: Answer, _ ask: ReportAsk) -> Bool {
    ask.answerableCommand && answer.via == CommandAsk.via
  }

  /// In order: the tapped option, when its label is the text; an exact, unique label; "approve" -> ask.yes and
  /// "deny" -> ask.no (only when the ask has them); a text that is nothing but an option reference ("option
  /// two", "the second", "2", "the recommended one"), matched by OptionMatch; else the text, trimmed. A text
  /// with more words than a reference is never matched, so the window never gets an answer that wasn't given.
  /// Matching compares the labels the phone shows; `--choice` carries the report's own label at that index, which
  /// is what bosun takes. A text equal to two shown labels (a shared 40-character prefix) names neither.
  static func args(_ answer: Answer, for ask: ReportAsk) -> AnswerArgs {
    let said = answer.text.trimmingCharacters(in: .whitespacesAndNewlines)
    // The kept options, which the phone's `in-app-option-N` counts; `shown` as compared, trimmed after the cut.
    let kept = Choice.kept(ask.options)
    let shown = kept.map { $0.label.trimmingCharacters(in: .whitespacesAndNewlines) }
    if let index = tapped(answer.via, said, shown) ?? exactLabel(said, shown) {
      return .choice(kept[index].raw)
    }
    switch said.lowercased() {
    case "approve": if let yes = ask.yes { return .choice(yes) }
    case "deny": if let no = ask.no { return .choice(no) }
    default: break
    }
    if let index = referenced(said, shown, recommended: ask.recommended) { return .choice(kept[index].raw) }
    return .text(said)
  }

  /// The index of the option a text that is nothing but a reference names; never one picked by a label's words.
  private static func referenced(_ said: String, _ shown: [String], recommended: Int?) -> Int? {
    guard OptionMatch.isReference(said),
      let found = OptionMatch.match(said, options: shown, recommended: recommended), found.how != "label",
      shown.indices.contains(found.index - 1)
    else { return nil }
    return found.index - 1
  }

  /// The text as the phone shows a label, or nil when cleaning would cut it (a longer text is never a label).
  private static func asLabel(_ said: String) -> String? {
    let cleaned = Choice.clean(said)
    return cleaned.count == said.count ? cleaned.trimmingCharacters(in: .whitespacesAndNewlines) : nil
  }

  /// The index the phone's `via` names, when its label is the text.
  private static func tapped(_ via: String, _ said: String, _ shown: [String]) -> Int? {
    guard let option = ChoiceVia.option(via), shown.indices.contains(option - 1),
      asLabel(said) == shown[option - 1]
    else { return nil }
    return option - 1
  }

  /// The index of the one label equal to the text; none when two are.
  private static func exactLabel(_ said: String, _ shown: [String]) -> Int? {
    guard let cleaned = asLabel(said) else { return nil }
    let equal = shown.indices.filter { shown[$0] == cleaned }
    return equal.count == 1 ? equal[0] : nil
  }

  /// The outcome of a `bosun phone answer` run: one that never started typed nothing, so a later Answer may try.
  static func outcome(of result: RunResult) -> AnswerOutcome {
    result.started ? outcome(exit: result.exit) : .nothingTyped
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
