// The card's refresh, and the asks it works from, with the Macs' closes read beside the requests (`ClosesCatchUp`):
// whatever moves the card from the background (the closes push, a launch, a notification response, a card button)
// first learns what the Macs closed since, so a request answered at the Mac leaves the card without the app being
// opened.
import ActivityKit
import CloudKit
import Foundation

extension CardControl {
  /// The asks this phone knows: the last fetch's (`RecentAsksCache`), every conversation's latest, the cached latest,
  /// and CloudKit's recent ones (`RecentAsks`, the fetch Waiting and Siri use too) if they come within `fetch` seconds
  /// (only where there is a container: not in the widget); later sources win the de-dup. Within the same seconds, the
  /// Macs' closes are read and the closed map written (`ClosesCatchUp`; `pushed`: the Closes record a push named), so
  /// what is shown leaves out what a Mac closed since. Only what is still shown: never a dismissed, closed, answered,
  /// expired or snoozed request.
  static func known(fetch: Double, pushed: CKRecord.ID? = nil) async -> (asks: [Ask], closes: ClosesOutcome) {
    var asks = RecentAsksCache.load() + Conversations.all() + [LatestAsk.load()].compactMap { $0 }
    var closes = ClosesOutcome.notRead
    let container = BosunConfig.containerID
    if fetch > 0, !container.isEmpty {
      async let fetched: [Ask]? = withTimeout(fetch) {
        try? await RecentAsks.fetch(
          CKContainer(identifier: container).privateCloudDatabase, source: Source.app, answersGrace: 0.3)
      }
      async let caught = ClosesCatchUp.run(timeout: fetch, pushed: pushed)
      asks += await fetched ?? []
      closes = await caught
    }
    var byId: [String: Ask] = [:]
    for ask in asks { byId[ask.askId] = ask }
    return (WaitingSet.shown(Array(byId.values)).shown, closes)
  }

  /// Brings the live card up to date whenever the app gets time (launch, a notification response, foreground, a
  /// closes push). The CloudKit reads happen before the gate, so they do not hold other changes. `resume`: the app is
  /// in the foreground, so with no live card one may start (`resume(known:by:)`). Returns the `la-update` detail, with
  /// what the read of the closes came to when there was one, and that outcome.
  static func refreshReporting(
    path: String, fetch: Double, resume: Bool = false, pushed: CKRecord.ID? = nil
  ) async -> (detail: String, closes: ClosesOutcome) {
    let census = census()
    let started = Date()
    let (known, closes) = await known(fetch: fetch, pushed: pushed)
    let result: String = await CardGate.shared.run {
      guard let card = observeLive() else { return resume ? Self.resume(known: known, by: path) : "none" }
      return await move(card, known: known, by: path)
    }
    let ms = Int(Date().timeIntervalSince(started) * 1000)
    let read = closes.kind == .notRead ? "" : " \(closes.detail)"
    return ("path=\(path) \(census) result=\(result) known=\(known.count)\(read) ms=\(ms)", closes)
  }

  /// The card brought up to date from the app's own Waiting list, as the app shows it after a good read of the
  /// requests (task:2026-12-16/tk4npc): the list is the whole truth, so a waiting card whose request it no longer
  /// lists moves on as one that has left Waiting does. No network, and never a new card. The `la-update` detail.
  static func follow(shown: [Ask], by path: String) async -> String {
    let census = census()
    let result: String = await CardGate.shared.run {
      guard let card = observeLive() else { return "none" }
      return await move(card, known: shown, by: path, listed: true)
    }
    return "path=\(path) \(census) result=\(result) known=\(shown.count)"
  }

  /// The card's "Answered" turned into "Already handled at the Mac" when its Mac lists the answer as late.
  private static func late(_ current: CardState, known: [Ask], by path: String) -> CardState? {
    let more = CardPlan.more(for: current, known: known)
    return CardHandled.late(
      current, missed: MissedAsksStore.load(), settled: SettledAsksStore.load(), more: more, by: path,
      at: Date())
  }

  /// The refresh's move of a live card (inside the gate): to the plan's next state, else off a snoozed request or one
  /// that has left Waiting (closed at its Mac included), else set again when iOS reports something else. Before any
  /// of these but a newer request, an answer of this phone's that came after its Mac closed the request (the relay's
  /// `late`) turns the card's "Answered" into where it was handled (`CardHandled.late`).
  /// `listed`: `known` is the app's own list (`follow`), so a request it leaves out has left Waiting.
  private static func move(
    _ card: Card, known: [Ask], by path: String, listed: Bool = false
  ) async -> String {
    let current = state(card)
    let reported = reported(card)
    let planned = CardPlan.next(current, known: known, answered: answeredMap(), by: path, at: Date())
    let stays = planned.map { $0.askId == current.askId } ?? true
    if stays, let handled = late(current, known: known, by: path) {
      await set(card, handled)
      return "handled askId=\(current.askId) reason=late"
    }
    guard let next = planned else {
      // The card shows a request that was snoozed: it moves to the next one waiting, or goes idle.
      if current.state == .waiting, Snoozes.holds(askId: current.askId, deployment: current.deployment) {
        await set(card, CardPlan.nextWaiting(current, known: known, by: path, at: Date()))
        return "moved askId=\(current.askId) reason=snoozed"
      }
      // The card shows a request that has left Waiting (closed at its Mac, dismissed, expired): it moves to the next
      // one waiting, or goes idle.
      let unlisted = listed && !known.contains { $0.askId == current.askId }
      let hasLeftWaiting =
        current.state == .waiting
        && (unlisted
          || WaitingSet.isGone(askId: current.askId, deployment: current.deployment, sentAt: current.sentAt))
      if hasLeftWaiting {
        let next = CardPlan.nextWaiting(current, known: known, by: path, at: Date())
        await set(card, next)
        let moved = next.state == .idle ? "idled" : "moved to=\(next.askId)"
        return "\(moved) askId=\(current.askId) reason=not-waiting"
      }
      // iOS still reports something other than what this phone set: set it again.
      if card.content.state != current {
        await set(card, current)
        return "reapplied askId=\(current.askId) state=\(current.state.rawValue) \(reported)"
      }
      return "fresh askId=\(current.askId) state=\(current.state.rawValue) \(reported)"
    }
    await set(card, next)
    return
      "ok askId=\(next.askId) state=\(next.state.rawValue) was=\(current.askId):\(current.state.rawValue) "
      + reported
  }
}
