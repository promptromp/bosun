// The outbox sent again whenever the app gets time: at launch, as before, and now each time it comes to the front
// (task:2026-12-12/mnqp5c). An answer whose upload never finished (task:2026-12-12/3skyc8) used to wait for the next
// launch, which might not come for days; Waiting said nothing of it meanwhile.
import Foundation

enum OutboxRetry {
  /// Sends what the outbox holds (answers first, `OutboxRule.order`), in the background. Once something went: a note
  /// for the Mac; once an answer went, the card brought up to date (a "Not sent yet" turns to "Answered") and
  /// Waiting worked out again, where the request leaves. `noteFailures`: say so when nothing went too (once per
  /// launch; each time the app comes to the front offline would pile notes in the outbox they are about).
  static func run(path: String, noteFailures: Bool = false) {
    guard !AppMode.demo else { return }
    Task.detached {
      let before = Outbox.unsentAnswers().count
      let (sent, failed) = await Outbox.flush()
      guard sent > 0 || (noteFailures && failed > 0) else { return }
      Recorder.note("outbox-flush", "path=\(path) sent=\(sent) failed=\(failed)", source: Source.app)
      guard Outbox.unsentAnswers().count < before else { return }
      CardRefresh.run(path: "outbox", fetch: 0)
      await MainActor.run { NotificationCenter.default.post(name: .bosunAsksChanged, object: nil) }
    }
  }
}
