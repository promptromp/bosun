// Other… on a proposal (docs/design/phone-relay.md, "Other…: your own words about a proposal"): my words sent to the
// orchestrator through bosun, never an approval; the request stays in Waiting saying "You wrote: …".
import Foundation

extension PhoneModel {
  static let noteKey = "proposalNotes"

  /// My words about a proposal, at the Mac too; only a proposal takes them. Behind Face ID, since they go out as
  /// mine (demo mode sends nothing and skips it). Whether they were sent.
  @discardableResult
  func noteProposal(_ ask: Ask, text: String) async -> Bool {
    guard ask.isProposal, let words = ProposalNote.words(text) else { return false }
    let reason = "Send your words about \"\(ask.title)\" to the orchestrator"
    if !demo, let refused = await FaceID.confirm(reason: reason) {
      if !refused.isEmpty { notice = refused }
      return false
    }
    let outgoing = Recorder.proposalNote(askId: ask.askId, text: words, deployment: ask.deployment)
    proposalNotes = ProposalNote.kept(
      proposalNotes, open: Set(asks.map(\.askId)), adding: words, for: ask.askId)
    UserDefaults.standard.set(proposalNotes, forKey: Self.noteKey)
    if !demo { await Recorder.upload([outgoing], source: Source.app) }
    lastAction = "wrote about \(ask.askId): \(words)"
    return true
  }
}
