// Snooze, from the screen: a request set aside leaves the list, the badge and the card until its time.
// The screen moves first (the store write, then `recompute`), then the card, then the notices, and last
// what is only reported (the diagnostic upload, a CloudKit save with no bound on how long it takes, and the
// log line). The notices never wait on the upload, so a snooze made just before the phone locks still has its
// Back notice; and a Wake now withdraws its notice before anything slow.
import Foundation

extension PhoneModel {
  /// Sets `ask` aside until `until`. Nothing happens when `until` is no longer a valid end for it.
  func snooze(_ ask: Ask, until: Date) async {
    guard let entry = Snoozes.set(ask, until: until) else { return }
    recompute()
    let detail = await CardControl.refresh(path: "snooze", fetch: 0)
    // The demo build leaves no pending or delivered notifications behind (UI tests, screenshots). The
    // notices are made only while the snooze still holds: a wake, an answer or a dismissal in between leaves
    // no Back notice behind.
    if !demo, Snoozes.holds(askId: ask.askId, deployment: ask.deployment) {
      await Snoozes.announce(entry, for: ask)
    }
    await reportCard(detail)
    if !demo {
      Recorder.note("snooze", "askId=\(ask.askId) until=\(ISO.format(until))", source: Source.app)
    }
  }

  /// Shows a snoozed request again now.
  func wake(_ askId: String) async {
    Snoozes.clear(askId: askId)
    recompute()
    if !demo { Snoozes.withdraw(askId: askId) }
    let detail = await CardControl.refresh(path: "snooze", fetch: 0)
    await reportCard(detail)
    if !demo { Recorder.note("wake", "askId=\(askId)", source: Source.app) }
  }

  /// The card's update is reported for diagnostics (never in demo mode); nothing waits on this.
  private func reportCard(_ detail: String) async {
    guard !demo else { return }
    await Recorder.upload([Recorder.event("la-update", detail, source: Source.app)], source: Source.app)
  }
}
