// The engine's answers: the phone's Answers to the open asks, each run once through `bosun phone answer`.
import Foundation

extension RelayEngine {
  static let answerTimeout: TimeInterval = 60

  func runAnswers() async {
    let open = openAsks
    guard !open.isEmpty else { return }
    let ids = open.map(\.id)
    let read = await reach("reading answers") { try await self.store.answers(askIds: ids) }
    guard case .success(let seen) = read else { return }
    let found = RelayAnswers.jobs(seen, open: open, state)
    update { $0.handledAnswers.formUnion(found.handled + found.refused.map(\.recordName)) }
    for item in found.refused where pass.stop == nil {
      await saveEvent("relay-answer", "\(item.answer.askId) refused")
    }
    for job in found.jobs where pass.stop == nil {
      await answer(job)
    }
  }

  /// `answering` is saved before bosun runs, so a crash or a timeout leaves the ask done, never retried. When
  /// that save fails the job is skipped, and tried again on the next poll.
  private func answer(_ job: AnswerJob) async {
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

  /// `phone answer <id> --choice <label>`, or `--text -` with the text on standard input.
  static func answerCommand(_ job: AnswerJob) -> (args: [String], input: String?) {
    switch job.args {
    case .choice(let label): (["phone", "answer", job.askId, "--choice", label], nil)
    case .text(let text): (["phone", "answer", job.askId, "--text", "-"], text)
    }
  }
}
