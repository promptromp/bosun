// Starting the card: on request (Settings, Siri, Shortcuts, Diagnostics), and on its own with the app in the
// foreground while Settings' "Show the card" is on (`CardResume`). Every start runs inside `CardGate`.
import ActivityKit
import Foundation

extension CardControl {
  /// Starts a card showing the newest known ask (answered, if this phone answered it), or
  /// brings the live one up to date. Returns started, reused, off (Settings' "Show the card" is off: never a card,
  /// whoever asks), disabled or the error.
  static func start(by: String, fetch: Double = 2) async -> String {
    guard CardSwitchStore.load().card else { return "off" }
    let known = await knownAsks(fetch: fetch)
    return await CardGate.shared.run {
      if let card = observeLive() {
        if let next = CardPlan.next(state(card), known: known, answered: answeredMap(), by: by, at: Date()) {
          await set(card, next)
          return "reused id=\(card.id.prefix(8)) updated=\(next.askId):\(next.state.rawValue)"
        }
        return "reused id=\(card.id.prefix(8))"
      }
      guard enabled else { return "disabled" }
      return request(known: known, by: by)
    }
  }

  /// A new card showing the newest known ask (answered, if this phone answered it), or idle. Inside the gate.
  static func request(known: [Ask], by: String) -> String {
    let first =
      CardPlan.next(nil, known: known, answered: answeredMap(), by: by, at: Date())
      ?? .idle(by: by, at: Date())
    do {
      let card = try Card.request(
        attributes: BosunCardAttributes(deployment: first.deployment),
        content: ActivityContent(state: first, staleDate: nil), pushType: nil)
      CardMemory.save(activityId: card.id, first)
      CardShownStore.advance(after: first)
      CardSightingStore.saw(activityId: card.id, now: Date())
      watchEnd(card)
      return "started id=\(card.id.prefix(8)) askId=\(first.askId) state=\(first.state.rawValue)"
    } catch {
      return "error: \(error)"
    }
  }

  /// With no live card: a card for a request sent after everything cards have shown, while Settings' "Show the
  /// card" is on (`CardResume`). Only with the app in the foreground: iOS refuses a start from the background.
  /// Inside the gate.
  static func resume(known: [Ask], by: String) -> String {
    let on = CardSwitchStore.load().card
    guard CardResume.ask(on: on, cardLive: false, known: known, shownThrough: CardShownStore.load()) != nil
    else {
      return on ? "none resume=nothing-new" : "none resume=off"
    }
    guard enabled else { return "none resume=disabled" }
    return "resumed " + request(known: known, by: by)
  }
}
