// The Live Activity card (build 9): its attributes, and starting, updating and ending it
// through ActivityKit. Compiled into the app, the NSE and the widget extension. No APNs
// push key: the card changes only from on-device code, woken by CloudKit's pushes.
//
// Build 11: every change runs one at a time (`CardGate`), reads the card's state as the
// later of what the system reports and what this phone last set (`CardMemory`), and
// decides what to show with the pure `CardPlan`, which consults this phone's answers.
import ActivityKit
import CloudKit
import Foundation
import os

struct BosunCardAttributes: ActivityAttributes {
    typealias ContentState = CardState
    /// The deployment the card was started for (the ask's own is in the content state).
    var deployment: String
}

/// Card changes run one at a time per process, in order (an actor alone is re-entrant at
/// every await: a refresh fetching CloudKit would let another change interleave).
actor CardGate {
    static let shared = CardGate()
    private var busy = false
    private var waiters: [CheckedContinuation<Void, Never>] = []

    func run<T: Sendable>(_ op: @Sendable () async -> T) async -> T {
        if busy {
            await withCheckedContinuation { waiters.append($0) }
        } else {
            busy = true
        }
        let value = await op()
        if waiters.isEmpty { busy = false } else { waiters.removeFirst().resume() }
        return value
    }
}

/// The state this phone last set on a card (App Group), in case `Activity.content` reports
/// an update late (a guess, not established: the logs carry both states to tell).
enum CardMemory {
    private struct Saved: Codable {
        var activityId: String
        var state: CardState
    }

    private static var file: URL { GroupFiles.root.appendingPathComponent("card-last.json") }

    static func load(activityId: String) -> CardState? {
        guard let data = try? Data(contentsOf: file), let saved = try? JSONDecoder().decode(Saved.self, from: data),
              saved.activityId == activityId else { return nil }
        return saved.state
    }

    static func save(activityId: String, _ state: CardState) {
        if let data = try? JSONEncoder().encode(Saved(activityId: activityId, state: state)) {
            try? data.write(to: file, options: [.atomic])
        }
    }
}

enum CardControl {
    typealias Card = Activity<BosunCardAttributes>

    static var enabled: Bool { ActivityAuthorizationInfo().areActivitiesEnabled }

    /// `activities` also lists ended cards (still on the Lock Screen): the live one is the
    /// first active or stale one.
    static func live() -> Card? {
        Card.activities.first { isLive($0.activityState) }
    }

    static func isLive(_ s: ActivityState) -> Bool {
        switch s {
        case .active, .stale: return true
        default: return false
        }
    }

    static func describe(_ s: ActivityState) -> String {
        switch s {
        case .active: return "active"
        case .ended: return "ended"
        case .dismissed: return "dismissed"
        case .stale: return "stale"
        default: return "other"
        }
    }

    /// The card's state: the later of what the system reports and what this phone set.
    static func state(_ c: Card) -> CardState {
        CardPlan.current(reported: c.content.state, remembered: CardMemory.load(activityId: c.id))
    }

    /// The live card's state, if there is a live card.
    static func liveState() -> CardState? { live().map(state) }

    /// Remembers, then shows, a new state. `alert`: an alerting update (sound, the card expands),
    /// titled with the sender's name and the ask's title; card mode's, on the background path only.
    static func set(_ c: Card, _ s: CardState, alert: Bool = false) async {
        CardMemory.save(activityId: c.id, s)
        let content = ActivityContent(state: s, staleDate: nil)
        if alert {
            // Dynamic text through an interpolation, never as a localization key.
            let sender = SpokenName.sender(window: s.window, deployment: s.deployment)
            let a = AlertConfiguration(title: LocalizedStringResource("\(sender)"),
                                       body: LocalizedStringResource("\(s.title)"), sound: .default)
            await c.update(content, alertConfiguration: a)
        } else {
            await c.update(content)
        }
    }

    // MARK: Sighting (card mode): what the app last saw of the card, for the NSE

    private static let watched = OSAllocatedUnfairLock(initialState: Set<String>())

    /// The live card, recorded as seen; none recorded as no card (a stale sighting would
    /// quieten notifications for up to an hour with no card on screen). Only for the app's
    /// own process: the NSE cannot see the card, and finding none there says nothing.
    static func observeLive() -> Card? {
        guard let c = live() else {
            CardSightingStore.clear()
            return nil
        }
        CardSightingStore.saw(activityId: c.id, now: Date())
        watchEnd(c)
        return c
    }

    /// Clears the sighting when this card ends or is dismissed (while the process runs).
    private static func watchEnd(_ c: Card) {
        let id = c.id
        guard watched.withLock({ $0.insert(id).inserted }) else { return }
        Task {
            // Looked up by id: the activity itself is not Sendable.
            guard let card = Card.activities.first(where: { $0.id == id }) else {
                CardSightingStore.clear(activityId: id)
                watched.withLock { _ = $0.remove(id) }
                return
            }
            for await s in card.activityStateUpdates where !isLive(s) {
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
    static func reported(_ c: Card) -> String {
        let r = c.content.state
        return "reported=\(r.askId):\(r.state.rawValue)"
    }

    /// What the live card shows, for the log (the Mac reads it through `watch`).
    static func seen() -> String {
        guard let c = live() else { return "\(census()) live=none" }
        let s = state(c)
        return "\(census()) state=\(s.state.rawValue) askId=\(s.askId) updatedBy=\(s.updatedBy) "
            + "updatedAt=\(ISO.format(s.updatedAt)) deployment=\(s.deployment) \(reported(c))"
    }

    static func answeredMap() -> [String: String] {
        var map: [String: String] = [:]
        for e in AnsweredAsks.load() { map[e.askId] = e.text }
        return map
    }

    /// Starts a card showing the newest known ask (answered, if this phone answered it), or
    /// brings the live one up to date. Returns started, reused, disabled or the error.
    static func start(by: String, fetch: Double = 2) async -> String {
        let known = await knownAsks(fetch: fetch)
        return await CardGate.shared.run {
            if let c = observeLive() {
                if let next = CardPlan.next(state(c), known: known, answered: answeredMap(), by: by, at: Date()) {
                    await set(c, next)
                    return "reused id=\(c.id.prefix(8)) updated=\(next.askId):\(next.state.rawValue)"
                }
                return "reused id=\(c.id.prefix(8))"
            }
            guard enabled else { return "disabled" }
            let first = CardPlan.next(nil, known: known, answered: answeredMap(), by: by, at: Date())
                ?? .idle(by: by, at: Date())
            do {
                let c = try Card.request(attributes: BosunCardAttributes(deployment: first.deployment),
                                         content: ActivityContent(state: first, staleDate: nil), pushType: nil)
                CardMemory.save(activityId: c.id, first)
                CardSightingStore.saw(activityId: c.id, now: Date())
                watchEnd(c)
                return "started id=\(c.id.prefix(8)) askId=\(first.askId) state=\(first.state.rawValue)"
            } catch {
                return "error: \(error)"
            }
        }
    }

    /// Shows `ask` on the live card: ok, same (it already shows this ask), older (it shows a
    /// newer one) or none. Answered, if this phone answered it.
    /// `inApp`: the app's own process, which records what it sees of the card (the NSE cannot see it) and,
    /// in card mode, claims the request's one alert (`CardClaims`): the card alerts only if it wins the
    /// claim, and never for a request that has left Waiting (which is not shown either).
    static func show(_ ask: Ask, by: String, inApp: Bool = false) async -> String {
        await CardGate.shared.run {
            guard let c = inApp ? observeLive() : live() else { return "none" }
            let current = state(c)
            let decision = current.decide(ask)
            let waiting = !WaitingSet.isGone(askId: ask.askId, deployment: ask.deployment, sentAt: ask.sentAt)
            guard waiting else { return "gone" }
            let claims = inApp && CardMode.cardShouldClaim(
                variant: ask.variant, switches: CardSwitchStore.load(), cardLive: true,
                willShow: decision != .older, stillWaiting: waiting,
                askAnswered: answeredMap()[ask.askId] != nil,
                sameAsAnsweredCard: decision == .same && current.state == .answered)
            // Two steps: `cardPending` before the update, `cardAlerted` once it is known to have alerted (the NSE
            // stays quiet only for the second). Won, or a claim that could not be judged: alert (when in doubt).
            let claim = claims ? CardClaims.claim(askId: ask.askId, by: .cardPending) : nil
            let alert = claim.map { $0 != .lost } ?? false
            let claimed = claim.map { "claim=\($0) claimAgeMs=\(ageMs(ask))" } ?? "claim=none"
            if decision == .same {
                guard alert else { return "\(decision.rawValue) \(claimed)" }
                // A fresh stamp, so the alerting update never carries the very state the card already has.
                await set(c, current.restamped(by: by, at: Date()), alert: true)
                let marked = markAlerted(ask, claim: claim, card: c.id)
                return "same+alert \(claimed) \(marked) alertedAgeMs=\(ageMs(ask))"
            }
            guard decision == .show else { return "\(decision.rawValue) \(claimed)" }
            var next = CardState.waiting(ask, by: by, at: Date())
            if let text = answeredMap()[ask.askId] { next = next.answered(text, by: by, at: Date()) }
            await set(c, next, alert: alert)
            guard alert else { return "ok \(claimed)" }
            let marked = markAlerted(ask, claim: claim, card: c.id)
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
    static func markAnswered(askId: String, text: String, by: String) async -> String {
        let known = await knownAsks(fetch: 0)
        return await CardGate.shared.run {
            guard let c = live() else { return "none" }
            let current = state(c)
            guard current.askId == askId else {
                if let next = CardPlan.next(current, known: known, answered: answeredMap(), by: by, at: Date()) {
                    await set(c, next)
                }
                return "other-ask"
            }
            await set(c, current.answered(text, by: by, at: Date(), more: CardPlan.more(for: current, known: known)))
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
            guard let c = live() else { return "none" }
            let current = state(c)
            guard current.state == .answered, current.askId == askId else { return "moved" }
            let next = CardPlan.nextWaiting(current, known: known, by: by, at: Date())
            await set(c, next)
            guard next.state != .idle else { return "idle" }
            return "ok askId=\(next.askId) more=\(CardPlan.more(for: next, known: known))"
        }
    }

    /// Ends every card that is not ended yet, removed from the Lock Screen at once.
    static func endAll(by: String) async -> Int {
        await CardGate.shared.run {
            var n = 0
            CardSightingStore.clear()
            for c in Card.activities where isLive(c.activityState) {
                let final = CardState.idle(by: by, at: Date(), deployment: c.attributes.deployment)
                await c.end(ActivityContent(state: final, staleDate: nil), dismissalPolicy: .immediate)
                n += 1
            }
            return n
        }
    }

    /// The asks this phone knows: the last fetch's (`RecentAsksCache`), every conversation's latest, the cached
    /// latest, and CloudKit's recent ones (`RecentAsks`, the fetch Waiting and Siri use too) if they come within
    /// `fetch` seconds (only where there is a container: not in the widget). Later sources win the de-dup.
    static func knownAsks(fetch: Double) async -> [Ask] {
        var asks = RecentAsksCache.load() + Conversations.all() + [LatestAsk.load()].compactMap { $0 }
        let container = BosunConfig.containerID
        if fetch > 0, !container.isEmpty {
            let fetched: [Ask]? = await withTimeout(fetch) {
                try? await RecentAsks.fetch(CKContainer(identifier: container).privateCloudDatabase, source: Source.app,
                                            answersGrace: 0.3)
            }
            asks += fetched ?? []
        }
        var byId: [String: Ask] = [:]
        for a in asks { byId[a.askId] = a }
        // Only what is still Waiting: never a dismissed, closed, answered or expired request.
        return WaitingSet.of(Array(byId.values))
    }

    /// Brings the live card up to date whenever the app gets time (launch, a notification
    /// response, foreground). The CloudKit fetch happens before the gate, so it does not
    /// hold other changes. Returns the `la-update` detail.
    static func refresh(path: String, fetch: Double) async -> String {
        let census = census()
        let started = Date()
        let known = await knownAsks(fetch: fetch)
        let result: String = await CardGate.shared.run {
            guard let c = observeLive() else { return "none" }
            let current = state(c)
            let reported = reported(c)
            guard let next = CardPlan.next(current, known: known, answered: answeredMap(), by: path, at: Date()) else {
                // The card shows a request that has left Waiting: it goes idle.
                if current.state == .waiting, WaitingSet.isGone(askId: current.askId, deployment: current.deployment, sentAt: current.sentAt) {
                    await set(c, .idle(by: path, at: Date(), deployment: current.deployment))
                    return "idled askId=\(current.askId) reason=not-waiting"
                }
                // iOS still reports something other than what this phone set: set it again.
                if c.content.state != current {
                    await set(c, current)
                    return "reapplied askId=\(current.askId) state=\(current.state.rawValue) \(reported)"
                }
                return "fresh askId=\(current.askId) state=\(current.state.rawValue) \(reported)"
            }
            await set(c, next)
            return "ok askId=\(next.askId) state=\(next.state.rawValue) was=\(current.askId):\(current.state.rawValue) "
                + reported
        }
        let ms = Int(Date().timeIntervalSince(started) * 1000)
        return "path=\(path) \(census) result=\(result) known=\(known.count) ms=\(ms)"
    }

    /// For a card button: nil to act on the press, else why not (and the card is moved to
    /// what is current). A newer ask from the card's deployment, or an answered ask, or a
    /// card that has moved on since it was drawn, makes the press stale.
    static func staleness(askId: String, known: [Ask]) async -> String? {
        await CardGate.shared.run {
            let answered = answeredMap()
            // No live card (a button on an ended card still on the Lock Screen): refuse only
            // an ask this phone already answered.
            guard let c = live() else { return answered[askId] == nil ? nil : "reason=answered card=none" }
            let card = state(c)
            guard card.askId == askId else { return "reason=card-moved card=\(card.askId)" }
            switch CardFreshness.check(card, known: known, answered: Set(answered.keys), sameDeployment: true) {
            case .fresh:
                // An ask that has left Waiting (dismissed, closed by its Mac, expired) is no longer the one to act on.
                return WaitingSet.isGone(askId: askId, deployment: card.deployment, sentAt: card.sentAt) ? "reason=not-waiting" : nil
            case .answered:
                if card.state != .answered {
                    await set(c, card.answered(answered[askId] ?? "answered", by: "button-stale", at: Date(),
                                               more: CardPlan.more(for: card, known: known)))
                }
                return "reason=answered"
            case .newer(let ask):
                var next = CardState.waiting(ask, by: "button-stale", at: Date())
                if let text = answered[ask.askId] {
                    next = next.answered(text, by: "button-stale", at: Date(), more: CardPlan.more(for: next, known: known))
                }
                await set(c, next)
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
