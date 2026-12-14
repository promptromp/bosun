// The engine's answers: the phone's Answers to the open asks, each run once through `bosun phone answer`.
import Foundation

extension RelayEngine {
  static let answerTimeout: TimeInterval = 60

  /// The open asks' answers, and those to asks closed lately (`RelayAsks.lateWatch`), each of which came late.
  func runAnswers() async {
    let open = openAsks
    let closed = RelayAsks.lateWatch(state, now: clock.now())
    let ids = open.map(\.id) + closed
    guard !ids.isEmpty else { return }
    let read = await reach("reading answers") { try await self.store.answers(askIds: ids) }
    guard case .success(let seen) = read else { return }
    let found = RelayAnswers.jobs(seen, open: open, state, closed: Set(closed))
    update { $0.handledAnswers.formUnion(found.handled + found.refused.map(\.recordName)) }
    for item in found.refused where pass.stop == nil {
      await saveEvent("relay-answer", "\(item.answer.askId) refused")
    }
    await recordLate(found.late)
    for job in found.jobs where pass.stop == nil {
      await answer(job)
    }
  }

  /// Answers that came after their Mac closed the request: never run; the request's outcome becomes `late`, which the
  /// next report puts in the Mac record's `missed`, and then the Closes record is saved again to wake the phone.
  private func recordLate(_ late: [SeenAnswer]) async {
    guard !late.isEmpty else { return }
    update {
      for item in late {
        $0.answered[item.answer.askId] = .late
        $0.handledAnswers.insert(item.recordName)
      }
    }
    for item in late where pass.stop == nil {
      await saveEvent("relay-answer", "\(item.answer.askId) late")
    }
    reportAtNextTick()
  }

  /// `answering` is saved before bosun runs, so a crash or a timeout leaves the ask done, never retried. When
  /// that save fails the job is skipped, and tried again on the next poll.
  private func answer(_ job: AnswerJob) async {
    guard !job.note else { return await note(job) }
    let before = state.answered[job.askId]
    guard update({ $0.answered[job.askId] = .answering }) else {
      state.answered[job.askId] = before
      return
    }
    let command = Self.answerCommand(job)
    let result = await bosun.run(command.args, input: command.input, timeout: Self.answerTimeout)
    let outcome = RelayAnswers.outcome(of: result)
    update {
      $0.answered[job.askId] = outcome
      $0.handledAnswers.insert(job.recordName)
    }
    await saveEvent("relay-answer", "\(job.askId) \(outcome.rawValue)")
    reportAtNextTick()
  }

  /// Words about a proposal: run once, the ask's outcome left as it was, so that its Approve or Reject still runs.
  /// bosun records the note once per Answer record (`--answer`), so a run cut short and tried again is no second note.
  private func note(_ job: AnswerJob) async {
    let command = Self.answerCommand(job)
    let result = await bosun.run(command.args, input: command.input, timeout: Self.answerTimeout)
    let outcome = RelayAnswers.outcome(of: result)
    if outcome != .nothingTyped { update { $0.handledAnswers.insert(job.recordName) } }
    await saveEvent("relay-answer", "\(job.askId) note \(outcome.rawValue)")
  }

  /// `phone answer <id> --choice <label>`, or `--text -` with the text on standard input; both with the Answer
  /// record's name (`--answer`), which bosun keeps with a proposal's or a long command's answer, so that a retry of
  /// one it already took is told apart.
  static func answerCommand(_ job: AnswerJob) -> (args: [String], input: String?) {
    let record = ["--answer", job.recordName]
    switch job.args {
    case .choice(let label): return (["phone", "answer", job.askId, "--choice", label] + record, nil)
    case .text(let text): return (["phone", "answer", job.askId, "--text", "-"] + record, text)
    }
  }
}
