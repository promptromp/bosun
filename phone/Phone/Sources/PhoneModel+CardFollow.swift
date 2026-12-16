// The card follows Waiting (task:2026-12-16/tk4npc): whenever the list the app shows changes, the card's own refresh
// runs (`la-update path=list`), and once more after `CardPlan.answeredKept`, when an answered card moves on. The
// refresh reads the stores the list was made from (the requests cached, the Macs' closes, History), not the list in
// memory, which can be older than the card after the app was suspended. The launch and foreground refreshes may run
// before the app has read the Macs, so this is what brings the card level with the app's own read.
import Foundation

extension PhoneModel {
  /// What the card follows: the requests shown, and whether each one's answer is unsent or missed.
  var cardFollowKey: [String] {
    waiting.map { "\($0.askId):\($0.unsent != nil):\($0.missed != nil)" }
  }

  /// On a change of `cardFollowKey` (Tabs). Not in demo mode, which has no card.
  func followCard() {
    guard !demo else { return }
    CardRefresh.run(path: "list", fetch: 0)
    Task {
      try? await Task.sleep(for: .seconds(CardPlan.answeredKept + 1))
      CardRefresh.run(path: "list", fetch: 0)
    }
  }
}
