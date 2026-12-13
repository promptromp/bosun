// The Live Activity card (build 9): its attributes, and starting, updating and ending it
// through ActivityKit. Compiled into the app, the NSE and the widget extension. No APNs
// push key: the card changes only from on-device code, woken by CloudKit's pushes.
//
// Build 11: every change runs one at a time (`CardGate`), reads the card's state as the
// later of what the system reports and what this phone last set (`CardMemory`), and
// decides what to show with the pure `CardPlan`, which consults this phone's answers.
// `CardGate` and `CardMemory` have files of their own beside this one, and starting a card `CardStart.swift`.
import ActivityKit
import CloudKit
import Foundation
import os

struct BosunCardAttributes: ActivityAttributes {
  typealias ContentState = CardState
  /// The deployment the card was started for (the ask's own is in the content state).
  var deployment: String
}

enum CardControl {
  typealias Card = Activity<BosunCardAttributes>

  static var enabled: Bool { ActivityAuthorizationInfo().areActivitiesEnabled }

  /// `activities` also lists ended cards (still on the Lock Screen): the live one is the
  /// first active or stale one.
  static func live() -> Card? {
    Card.activities.first { isLive($0.activityState) }
  }

  static func isLive(_ state: ActivityState) -> Bool {
    switch state {
    case .active, .stale: return true
    default: return false
    }
  }

  static func describe(_ state: ActivityState) -> String {
    switch state {
    case .active: return "active"
    case .ended: return "ended"
    case .dismissed: return "dismissed"
    case .stale: return "stale"
    default: return "other"
    }
  }

  /// The card's state: the later of what the system reports and what this phone set.
  static func state(_ card: Card) -> CardState {
    CardPlan.current(reported: card.content.state, remembered: CardMemory.load(activityId: card.id))
  }

  /// The live card's state, if there is a live card.
  static func liveState() -> CardState? { live().map(state) }

  /// Remembers, then shows, a new state. `alert`: an alerting update (sound, the card expands),
  /// titled with the sender's name and the ask's title; card mode's, on the background path only.
  static func set(_ card: Card, _ state: CardState, alert: Bool = false) async {
    CardMemory.save(activityId: card.id, state)
    CardShownStore.advance(after: state)
    let content = ActivityContent(state: state, staleDate: nil)
    if alert {
      // Dynamic text through an interpolation, never as a localization key.
      let sender = SpokenName.sender(window: state.window, deployment: state.deployment)
      let configuration = AlertConfiguration(
        title: LocalizedStringResource("\(sender)"),
        body: LocalizedStringResource("\(state.title)"), sound: .default)
      await card.update(content, alertConfiguration: configuration)
    } else {
      await card.update(content)
    }
  }

  // MARK: Sighting (card mode): what the app last saw of the card, for the NSE

  private static let watched = OSAllocatedUnfairLock(initialState: Set<String>())

  /// The live card, recorded as seen; none recorded as no card (a stale sighting would
  /// quieten notifications for up to an hour with no card on screen). Only for the app's
  /// own process: the NSE cannot see the card, and finding none there says nothing.
  static func observeLive() -> Card? {
    guard let card = live() else {
      CardSightingStore.clear()
      return nil
    }
    CardSightingStore.saw(activityId: card.id, now: Date())
    watchEnd(card)
    return card
  }

  /// Clears the sighting when this card ends or is dismissed (while the process runs).
  static func watchEnd(_ tracked: Card) {
    let id = tracked.id
    guard watched.withLock({ $0.insert(id).inserted }) else { return }
    Task {
      // Looked up by id: the activity itself is not Sendable.
      guard let card = Card.activities.first(where: { $0.id == id }) else {
        CardSightingStore.clear(activityId: id)
        watched.withLock { _ = $0.remove(id) }
        return
      }
      for await state in card.activityStateUpdates where !isLive(state) {
        CardSightingStore.clear(activityId: id)
        break
      }
      watched.withLock { _ = $0.remove(id) }
    }
  }

  /// `count=N states=[active,ended]`, for every log line about the card.
  static func census() -> String {
    let all = Card.activities
    return "count=\(all.count) states=[\(all.map { describe($0.activityState) }.joined(separator: ","))]"
  }

  /// `reported=<askId>:<state>`: what iOS itself reports, beside the state judged.
  static func reported(_ card: Card) -> String {
    let contentState = card.content.state
    return "reported=\(contentState.askId):\(contentState.state.rawValue)"
  }

  /// What the live card shows, for the log (the Mac reads it through `watch`).
  static func seen() -> String {
    guard let card = live() else { return "\(census()) live=none" }
    let cardState = state(card)
    return
      "\(census()) state=\(cardState.state.rawValue) askId=\(cardState.askId) updatedBy=\(cardState.updatedBy) "
      + "updatedAt=\(ISO.format(cardState.updatedAt)) deployment=\(cardState.deployment) \(reported(card))"
  }

  static func answeredMap() -> [String: String] {
    var map: [String: String] = [:]
    for entry in AnsweredAsks.load() { map[entry.askId] = entry.text }
    return map
  }

  /// Shows `ask` on the live card: ok, same (it already shows this ask), older (it shows a
  /// newer one) or none. Answered, if this phone answered it.
  /// `inApp`: the app's own process, which records what it sees of the card (the NSE cannot see it) and,
  /// in card mode, claims the request's one alert (`CardClaims`): the card alerts only if it wins the
  /// claim, and never for a request that has left Waiting (which is not shown either).
  static func show(_ ask: Ask, by: String, inApp: Bool = false) async -> String {
    await CardGate.shared.run {
      guard let card = inApp ? observeLive() : live() else { return "none" }
      let current = state(card)
      let decision = current.decide(ask)
      let waiting = !WaitingSet.isGone(askId: ask.askId, deployment: ask.deployment, sentAt: ask.sentAt)
      guard waiting else { return "gone" }
      // A snoozed request stays off the card (`staleness` ignores snoozes: it can still be answered).
      guard !Snoozes.holds(askId: ask.askId, deployment: ask.deployment) else { return "skip reason=snoozed" }
      let claims =
        inApp
        && CardMode.cardShouldClaim(
          variant: ask.variant, switches: CardSwitchStore.load(),
          card: CardClaimFacts(
            cardLive: true, willShow: decision != .older, stillWaiting: waiting,
            askAnswered: answeredMap()[ask.askId] != nil,
            sameAsAnsweredCard: decision == .same && current.state == .answered,
            late: Lateness.isLate(sentAt: ask.sentAt, now: Date())))
      // Two steps: `cardPending` before the update, `cardAlerted` once it is known to have alerted (the NSE
      // stays quiet only for the second). Won, or a claim that could not be judged: alert (when in doubt).
      let claim = claims ? CardClaims.claim(askId: ask.askId, by: .cardPending) : nil
      let alert = claim.map { $0 != .lost } ?? false
      let claimed = claim.map { "claim=\($0) claimAgeMs=\(ageMs(ask))" } ?? "claim=none"
      if decision == .same {
        guard alert else { return "\(decision.rawValue) \(claimed)" }
        // A fresh stamp, so the alerting update never carries the very state the card already has.
        await set(card, current.restamped(by: by, at: Date()), alert: true)
        let marked = markAlerted(ask, claim: claim, card: card.id)
        return "same+alert \(claimed) \(marked) alertedAgeMs=\(ageMs(ask))"
      }
      guard decision == .show else { return "\(decision.rawValue) \(claimed)" }
      var next = CardState.waiting(ask, by: by, at: Date())
      if let text = answeredMap()[ask.askId] {
        next = next.answered(text, by: by, at: Date(), unsent: Outbox.unsentAnswers()[ask.askId] != nil)
      }
      await set(card, next, alert: alert)
      guard alert else { return "ok \(claimed)" }
      let marked = markAlerted(ask, claim: claim, card: card.id)
      return "ok+alert \(claimed) \(marked) alertedAgeMs=\(ageMs(ask))"
    }
  }

  /// After an alerting update: records `cardAlerted` only when it is known the alert went out (the pure
  /// `CardMode.cardMayMarkAlerted`): a won claim, this task not cancelled (`pathUpdate`'s timeout cancels it,
  /// and `CardGate.run` runs in the caller's task), and the card still live (looked up by id: an update to an
  /// ended card returns without alerting). Else the claim stays pending and the NSE alerts as usual.
  private static func markAlerted(_ ask: Ask, claim: ClaimResult?, card id: String) -> String {
    let live = Card.activities.first { $0.id == id }.map { isLive($0.activityState) } ?? false
    let cancelled = Task.isCancelled
    guard CardMode.cardMayMarkAlerted(claim: claim, cancelled: cancelled, cardStillLive: live) else {
      return claim == .won ? "marked=no cancelled=\(cancelled) live=\(live)" : "marked=no"
    }
    CardClaims.mark(askId: ask.askId, as: .cardAlerted)
    return "marked=yes"
  }

  /// Milliseconds since the request was sent, for the timing lines both sides log.
  private static func ageMs(_ ask: Ask) -> Int { Int(Date().timeIntervalSince(ask.sentAt) * 1000) }

  /// After an answer (already recorded in AnsweredAsks): the card moves to answered if it
  /// shows that ask, with how many others still wait (its Next), else is brought up to date. Both from the
  /// waiting set this phone has at hand, without the network (`knownAsks(fetch: 0)`). ok, other-ask or none.
  /// "Not sent yet" while the answer is in the outbox: call it again after the upload, which turns it to
  /// "Answered" once the answer went (`CardState.unsent`).
  static func markAnswered(askId: String, text: String, by: String) async -> String {
    let known = await knownAsks(fetch: 0)
    return await CardGate.shared.run {
      guard let card = live() else { return "none" }
      let current = state(card)
      guard current.askId == askId else {
        if let next = CardPlan.next(current, known: known, answered: answeredMap(), by: by, at: Date()) {
          await set(card, next)
        }
        return "other-ask"
      }
      let unsent = known.contains { $0.askId == askId && $0.unsent != nil }
      await set(
        card,
        current.answered(
          text, by: by, at: Date(), more: CardPlan.more(for: current, known: known), unsent: unsent))
      return "ok"
    }
  }

  /// The answered card's Next: shows the newest request still waiting other than `askId` (as waiting), or idle
  /// when none is left. Never an alerting update (these requests alerted when they came), no claim and no card
  /// mode change. none (no live card), moved (the card no longer shows `askId` answered: a newer request came,
  /// or Next already ran), `ok askId=<shown> more=<n>` or idle.
  static func showNext(after askId: String, by: String) async -> String {
    let known = await knownAsks(fetch: 1.5)
    return await CardGate.shared.run {
      guard let card = live() else { return "none" }
      let current = state(card)
      guard current.state == .answered, current.askId == askId else { return "moved" }
      let next = CardPlan.nextWaiting(current, known: known, by: by, at: Date())
      await set(card, next)
      guard next.state != .idle else { return "idle" }
      return "ok askId=\(next.askId) more=\(CardPlan.more(for: next, known: known))"
    }
  }

  /// Ends every card that is not ended yet, removed from the Lock Screen at once.
  static func endAll(by: String) async -> Int {
    await CardGate.shared.run {
      var count = 0
      CardSightingStore.clear()
      for card in Card.activities where isLive(card.activityState) {
        let final = CardState.idle(by: by, at: Date(), deployment: card.attributes.deployment)
        await card.end(ActivityContent(state: final, staleDate: nil), dismissalPolicy: .immediate)
        count += 1
      }
      return count
    }
  }

  /// The asks this phone knows, still shown (`known(fetch:pushed:)`, CardControl+Closes.swift).
  static func knownAsks(fetch: Double) async -> [Ask] { await known(fetch: fetch).asks }

  /// Brings the live card up to date; the `la-update` detail (`refreshReporting`, CardControl+Closes.swift).
  static func refresh(path: String, fetch: Double, resume: Bool = false) async -> String {
    await refreshReporting(path: path, fetch: fetch, resume: resume).detail
  }

  /// For a card button: nil to act on the press, else why not (and the card is moved to
  /// what is current). A newer ask from the card's deployment, or an answered ask, or a
  /// card that has moved on since it was drawn, makes the press stale.
  static func staleness(askId: String, known: [Ask]) async -> String? {
    await CardGate.shared.run {
      let answered = answeredMap()
      // No live card (a button on an ended card still on the Lock Screen): refuse only
      // an ask this phone already answered.
      guard let liveCard = live() else { return answered[askId] == nil ? nil : "reason=answered card=none" }
      let card = state(liveCard)
      guard card.askId == askId else { return "reason=card-moved card=\(card.askId)" }
      switch CardFreshness.check(card, known: known, answered: Set(answered.keys), sameDeployment: true) {
      case .fresh:
        // An ask that has left Waiting (dismissed, closed by its Mac, expired) is no longer the one to act on.
        return WaitingSet.isGone(askId: askId, deployment: card.deployment, sentAt: card.sentAt)
          ? "reason=not-waiting" : nil
      case .answered:
        if card.state != .answered {
          await set(
            liveCard,
            card.answered(
              answered[askId] ?? "answered", by: "button-stale", at: Date(),
              more: CardPlan.more(for: card, known: known)))
        }
        return "reason=answered"
      case .newer(let ask):
        var next = CardState.waiting(ask, by: "button-stale", at: Date())
        if let text = answered[ask.askId] {
          next = next.answered(
            text, by: "button-stale", at: Date(), more: CardPlan.more(for: next, known: known))
        }
        await set(liveCard, next)
        return "reason=newer newest=\(ask.askId)"
      }
    }
  }

  /// One path's update (nse, bg), as its `la-update` detail: the path's switch, the
  /// census, the result and how long it took. Every ActivityKit call (the census, the
  /// authorization, the update) is inside the `timeout`, so a hang cannot hold the
  /// NSE's alert; a crash, though, cannot be capped.
  static func pathUpdate(_ ask: Ask, path: String, timeout: Double) async -> String {
    guard path == "nse" ? CardSwitchStore.load().nse : CardSwitchStore.load().bg else {
      return "path=\(path) result=off askId=\(ask.askId)"
    }
    let started = Date()
    let detail: String? = await withTimeout(timeout) {
      let census = census()
      // Card mode: only the background path, in the app, can alert the card (inside `show`).
      let result = await show(ask, by: path, inApp: path != "nse")
      return "\(census) result=\(result) enabled=\(enabled)"
    }
    let ms = Int(Date().timeIntervalSince(started) * 1000)
    return "path=\(path) \(detail ?? "result=timeout") ms=\(ms) askId=\(ask.askId)"
  }
}
