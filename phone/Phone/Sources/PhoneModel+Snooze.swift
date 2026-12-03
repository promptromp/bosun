// Snooze, from the screen: a request set aside leaves the list, the badge and the card until its time.
import Foundation

extension PhoneModel {
  /// Sets `ask` aside until `until`.
  func snooze(_ ask: Ask, until: Date) async {
    await Snoozes.snooze(ask, until: until)
    await snoozesChanged()
    if !demo {
      Recorder.note("snooze", "askId=\(ask.askId) until=\(ISO.format(until))", source: Source.app)
    }
  }

  /// Shows a snoozed request again now.
  func wake(_ askId: String) async {
    Snoozes.wake(askId: askId)
    await snoozesChanged()
    if !demo { Recorder.note("wake", "askId=\(askId)", source: Source.app) }
  }

  /// Waiting is worked out again, and the card moves off a request that is now snoozed (or back to one that woke).
  private func snoozesChanged() async {
    recompute()
    let detail = await CardControl.refresh(path: "snooze", fetch: 0)
    if !demo {
      await Recorder.upload([Recorder.event("la-update", detail, source: Source.app)], source: Source.app)
    }
  }
}
