// The card follows Waiting (task:2026-12-16/tk4npc): whenever the list the app shows changes, after a good read of
// the requests, the live card is brought up to date from that list (`CardControl.follow`), and once more after
// `CardPlan.answeredKept`, when an answered card moves on. The card's own refreshes (launch, foreground, pushes) read
// the requests and the Macs' closes themselves, and may run before the app has read them.
import Foundation

/// What the card last followed, and whether the requests were ever read (an empty list before that says nothing).
@MainActor
enum CardFollowMemo {
  static var asksRead = false
  static var last: [String]?
}

extension PhoneModel {
  /// After `recompute`: follows the list when it changed since the last follow. Not in demo mode (no card there),
  /// nor before the requests were read, nor after a failed read.
  func followCard() {
    guard !demo, CardFollowMemo.asksRead, asksError == nil else { return }
    let key = waiting.map { "\($0.askId):\($0.unsent != nil):\($0.missed != nil)" }
    guard key != CardFollowMemo.last else { return }
    CardFollowMemo.last = key
    let shown = waiting
    Task { [weak self] in
      await Self.follow(shown)
      try? await Task.sleep(for: .seconds(CardPlan.answeredKept + 1))
      // The list as it is by then: it may have changed since.
      guard let self, asksError == nil else { return }
      await Self.follow(waiting)
    }
  }

  nonisolated private static func follow(_ shown: [Ask]) async {
    let detail = await CardControl.follow(shown: shown, by: "list")
    await Recorder.upload([Recorder.event("la-update", detail, source: Source.app)], source: Source.app)
  }
}
