// What the outbox (the records owed to iCloud, Shared/Phone/Recorder.swift) means for Waiting, and the order a retry
// sends it in. Pure, so `swift test` covers it.
import Foundation

enum OutboxRule {
  /// This phone's answers still in the outbox, by ask id, with their words (`Ask.unsent`): the last one queued for
  /// an id wins. Words about a proposal (`ProposalNote.via`) are never its answer, and the ids no request owns
  /// (empty, "none", "unknown": an answer Siri gave with no request at hand) have no request to keep waiting.
  static func unsent(_ pending: [Outgoing]) -> [String: String] {
    var words: [String: String] = [:]
    let answers = pending.compactMap { outgoing -> Answer? in
      guard case .answer(let answer) = outgoing else { return nil }
      return answer
    }
    for answer in answers.sorted(by: { $0.at < $1.at }) {
      guard answer.via != ProposalNote.via, !["", "none", "unknown"].contains(answer.askId) else { continue }
      words[answer.askId] = answer.text
    }
    return words
  }

  /// What a retry sends, in order: the answers first, then the events, each oldest first, leaving out the records
  /// the caller sends itself (`excluding`, by record name). Answers first, because the outbox exists for them: an
  /// intent's few seconds go to what bosun waits on before the log of how the phone got there.
  static func order(_ pending: [Outgoing], excluding: Set<String> = []) -> [Outgoing] {
    let left = pending.filter { !excluding.contains($0.recordName) }
    func rank(_ outgoing: Outgoing) -> (Int, Date) {
      switch outgoing {
      case .answer(let answer): return (0, answer.at)
      case .event(let event): return (1, event.at)
      }
    }
    return left.sorted { rank($0) < rank($1) }
  }
}
