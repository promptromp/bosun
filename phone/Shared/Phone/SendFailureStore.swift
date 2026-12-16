// The phone's last failed save to iCloud (task:2026-12-15/x89grr), kept in the App Group so that whichever process
// failed (the app, a notification's action, the card, Siri), the app's Waiting and Diagnostics can say why an answer
// is not sent yet; and when a failed retry last left the Mac a note of each kind.
import Foundation

enum LastSendFailureStore {
  private static let file = GroupMapFile<LastSendFailure>(
    url: { GroupFiles.lastSendFailure }, queue: DispatchQueue(label: "bosun.send-failure"))
  private static let key = "last"

  /// The last failure, nil once an answer went since. The demo sends nothing: none there, unless
  /// `-bosunDemoSendFailure` asks for one (a save that timed out, for the screenshots and the UI tests).
  static func load() -> LastSendFailure? {
    if BosunConfig.demo {
      guard ProcessInfo.processInfo.arguments.contains("-bosunDemoSendFailure") else { return nil }
      return LastSendFailure(failure: .timedOut(), at: Date())
    }
    return file.load()[key]
  }

  static func save(_ last: LastSendFailure) {
    guard !BosunConfig.demo else { return }
    file.save([key: last])
  }

  static func clear() {
    guard !BosunConfig.demo else { return }
    file.save([:])
  }
}

/// A failed retry of the outbox as an `outbox-flush` Event for the Mac, once per kind an hour
/// (`OutboxSend.notesFailure`). Queued only, never sent at once: it goes with the next record that gets through, and
/// the failure says nothing would get through now.
enum SendFailureNotes {
  private static let file = GroupMapFile<Date>(
    url: { GroupFiles.sendFailureNotes }, queue: DispatchQueue(label: "bosun.send-failure-notes"))

  static func note(_ result: FlushResult, path: String, now: Date = Date()) {
    guard !BosunConfig.demo, let failure = result.lastFailure else { return }
    var last = file.load()
    guard OutboxSend.notesFailure(tag: failure.tag, now: now, last: last) else { return }
    last[failure.tag] = now
    file.save(last)
    Recorder.event(
      "outbox-flush", "path=\(path) sent=\(result.sent) failed=\(result.failed) error=\(failure.tag)",
      source: Source.app)
  }
}
