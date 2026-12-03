// Snooze, from the screen: a request set aside leaves the list, the badge and the card until its time.
// The screen moves first (the store write, then `recompute`); the card and the notices follow, and the
// notice calls (UserNotifications) are never waited on before the request leaves the list.
import Foundation

extension PhoneModel {
  /// Sets `ask` aside until `until`. Nothing happens when `until` is no longer a valid end for it.
  func snooze(_ ask: Ask, until: Date) async {
    guard let entry = Snoozes.set(ask, until: until) else { return }
    recompute()
    await refreshCard()
    // The demo build leaves no pending or delivered notifications behind (UI tests, screenshots).
    guard !demo else { return }
    await Snoozes.announce(entry, for: ask)
    Recorder.note("snooze", "askId=\(ask.askId) until=\(ISO.format(until))", source: Source.app)
  }

  /// Shows a snoozed request again now.
  func wake(_ askId: String) async {
    Snoozes.clear(askId: askId)
    recompute()
    await refreshCard()
    guard !demo else { return }
    Snoozes.withdraw(askId: askId)
    Recorder.note("wake", "askId=\(askId)", source: Source.app)
  }

  /// The card moves off a request that is now snoozed (or back to one that woke).
  private func refreshCard() async {
    let detail = await CardControl.refresh(path: "snooze", fetch: 0)
    if !demo {
      await Recorder.upload([Recorder.event("la-update", detail, source: Source.app)], source: Source.app)
    }
  }
}
