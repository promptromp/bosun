// Answers and the outbox (`Outbox`, Shared/Phone/Recorder.swift): an answer's upload as the app does it, and the
// outbox sent again by hand (Status' Retry outbox, a request's Send now). Until it is sent, an answer keeps its
// request in Waiting, "Not sent yet" (`Ask.unsent`, task:2026-12-12/mnqp5c), with why the last save failed
// (`Ask.unsentTry`, task:2026-12-15/x89grr).
import Foundation

extension PhoneModel {
  /// An answer's upload, then the card and Waiting as it left them: "Answered" and gone once it went, still "Not sent
  /// yet" if not, with why (the Outbox keeps it for the next try).
  func uploadAnswer(_ outgoing: Outgoing, askId: String) async {
    await Recorder.upload([outgoing], source: Source.app)
    await CardControl.markSent(askId: askId, by: "app")
    recompute()
  }

  /// Status' Retry outbox, and Send now on a request whose answer is not sent yet: "Sending…" while it runs (at most
  /// one save's timeout, `OutboxSend.flush`), then the card follows (a "Not sent yet" turns to "Answered"), and
  /// Waiting is worked out again, where the request leaves once its answer went or says why it did not. A failure
  /// leaves the Mac an `outbox-flush` Event, once per kind an hour (`SendFailureNotes`).
  func flushOutbox() async {
    guard !outboxSending else { return }
    outboxSending = true
    recompute()
    let result = await Outbox.flush()
    outboxSending = false
    lastAction = Self.flushLine(result)
    if !demo {
      if result.sent > 0 {
        Recorder.note(
          "outbox-flush", "path=app sent=\(result.sent) failed=\(result.failed)", source: Source.app)
        CardRefresh.run(path: "outbox", fetch: 0)
      }
      SendFailureNotes.note(result, path: "app")
    }
    recompute()
    await refresh()
  }

  /// Diagnostics' caption after a retry: the counts, and the last failure's reason and tag.
  static func flushLine(_ result: FlushResult) -> String {
    var line = "outbox: sent \(result.sent), failed \(result.failed)"
    if let failure = result.lastFailure { line += ": \(failure.reason) (\(failure.tag))" }
    return line
  }

  /// Diagnostics' outboxLastError row: the tag, when, and the error's own text.
  static func describe(_ last: LastSendFailure?) -> String {
    guard let last else { return "none" }
    return "\(last.failure.tag) at \(last.at.ISO8601Format()): \(last.failure.detail)"
  }
}
