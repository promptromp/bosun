// Answers and the outbox (`Outbox`, Shared/Phone/Recorder.swift): an answer's upload as the app does it, and the
// outbox sent again by hand (Status' Retry outbox, a request's Send now). Until it is sent, an answer keeps its
// request in Waiting, "Not sent yet" (`Ask.unsent`, task:2026-12-12/mnqp5c).
import Foundation

extension PhoneModel {
  /// An answer's upload, then the card and Waiting as it left them: "Answered" and gone once it went, still "Not sent
  /// yet" if not (the Outbox keeps it for the next try).
  func uploadAnswer(_ outgoing: Outgoing, askId: String) async {
    await Recorder.upload([outgoing], source: Source.app)
    await CardControl.markSent(askId: askId, by: "app")
    recompute()
  }

  /// Status' Retry outbox, and Send now on a request whose answer is not sent yet: the card follows (a "Not sent yet"
  /// turns to "Answered"), and Waiting is worked out again, where the request leaves once its answer went.
  func flushOutbox() async {
    let (sent, failed) = await Outbox.flush()
    lastAction = "outbox: sent \(sent), failed \(failed)"
    if !demo, sent > 0 {
      Recorder.note("outbox-flush", "path=app sent=\(sent) failed=\(failed)", source: Source.app)
      CardRefresh.run(path: "outbox", fetch: 0)
    }
    recompute()
    await refresh()
  }
}
