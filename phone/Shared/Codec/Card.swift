// The Live Activity card's content (build 9): pure, so `swift test` covers it. The
// ActivityKit side (attributes, start, update, end) is Shared/Activity, iOS only.
import Foundation

/// What the card shows. Every path that changes it stamps `updatedBy` and `updatedAt`, and
/// the card shows them: `Activity.update` reports no failure, and the NSE and the
/// background path race, so the card itself is the witness of which one landed.
struct CardState: Codable, Hashable, Sendable {
    enum Phase: String, Codable, Hashable, Sendable {
        case waiting
        case answered
        case idle
    }

    static let titleLimit = 60
    static let bodyLimit = 140
    static let answerLimit = 60

    var askId: String
    var window: String
    /// The ask's deployment (the attributes' static deployment is the one the card started
    /// for); the card's Approve and Deny file their Answer against this one.
    var deployment: String
    var title: String
    var body: String
    var sentAt: Date
    var state: Phase
    var answer: String
    /// Who changed it last: app, siri, nse, bg, button (or button@<process> when a
    /// button's intent ran outside the app).
    var updatedBy: String
    var updatedAt: Date
    /// A choice ask's options and the recommended one (1-based), for "Use recommended" and
    /// the app's option list (build 10). Empty for an approval.
    var options: [String] = []
    var recommended: Int?
    /// How many other requests are still waiting, for the answered card's "3 more waiting" and its Next
    /// button (build 48). Meaningful on the answered phase only: 0 elsewhere.
    var more: Int = 0

    var isChoice: Bool { !options.isEmpty }
    var recommendedLabel: String? { Choice.label(recommended, options: options) }

    static func truncate(_ s: String, _ limit: Int) -> String {
        let t = s.trimmingCharacters(in: .whitespacesAndNewlines)
        return t.count <= limit ? t : String(t.prefix(limit - 1)) + "…"
    }

    static func waiting(_ ask: Ask, by: String, at: Date) -> CardState {
        CardState(askId: ask.askId, window: ask.window, deployment: ask.deployment,
                  title: truncate(ask.title.isEmpty ? "bosun" : ask.title, titleLimit),
                  body: truncate(ask.body, bodyLimit), sentAt: ask.sentAt, state: .waiting, answer: "",
                  updatedBy: by, updatedAt: at, options: Choice.options(ask.options),
                  recommended: Choice.recommended(ask.recommended, options: Choice.options(ask.options)))
    }

    static func idle(by: String, at: Date, deployment: String = Deployment.fallback) -> CardState {
        CardState(askId: "", window: "", deployment: deployment, title: "bosun", body: "Nothing waiting.",
                  sentAt: at, state: .idle, answer: "", updatedBy: by, updatedAt: at)
    }

    /// `more`: the other requests still waiting (`CardPlan.more`), for the card's Next.
    func answered(_ text: String, by: String, at: Date, more: Int = 0) -> CardState {
        var s = self
        s.state = .answered
        s.answer = Self.truncate(text, Self.answerLimit)
        s.updatedBy = by
        s.updatedAt = at
        s.more = more
        return s
    }

    /// The same content with a new stamp: an alerting update for the request the card already shows sends
    /// this, never the unchanged state (whether iOS alerts for an update that changes nothing is not known).
    func restamped(by: String, at: Date) -> CardState {
        var s = self
        s.updatedBy = by
        s.updatedAt = at
        return s
    }

    enum ShowDecision: String, Sendable {
        case show
        /// The card already shows this ask (the other path delivered the same push).
        case same
        /// A different ask, older than the one shown.
        case older
    }

    /// Whether an Ask should replace what the card shows: a different ask that is not
    /// older than the one shown (two paths may deliver the same push, in either order).
    func decide(_ ask: Ask) -> ShowDecision {
        if state == .idle { return .show }
        if ask.askId == askId { return .same }
        return ask.sentAt >= sentAt ? .show : .older
    }

    /// The Ask the card stands for, for the app's answer screen.
    var ask: Ask? {
        guard state != .idle, !askId.isEmpty else { return nil }
        return Ask(askId: askId, title: title, body: body, variant: .active, window: window,
                   category: Choice.category(options: options, recommended: recommended) ?? AskCategory.decide,
                   sentAt: sentAt, deployment: deployment, options: options, recommended: recommended)
    }
}

/// The card's words that are worked out, not fixed.
enum CardText {
    /// "1 more waiting", "3 more waiting": the answered card's row beside Next; nil for none.
    static func more(_ n: Int) -> String? {
        guard n > 0 else { return nil }
        return "\(n) more waiting"
    }
}

/// The deep links the card opens: "Answer by voice" (the answer screen, listening) and,
/// for a choice ask, "Choose…" (the ask's option list).
enum CardLink {
    static let scheme = "bosunpoc"

    enum Target: String, Sendable {
        case voice
        case choose
    }

    static func url(_ target: Target, askId: String) -> URL? {
        var c = URLComponents()
        c.scheme = scheme
        c.host = target.rawValue
        c.queryItems = [URLQueryItem(name: "askId", value: askId)]
        return c.url
    }

    static func voice(askId: String) -> URL? { url(.voice, askId: askId) }
    static func choose(askId: String) -> URL? { url(.choose, askId: askId) }

    /// Where a card link goes and for which ask, or nil for any other URL.
    static func parse(_ url: URL) -> (target: Target, askId: String)? {
        guard url.scheme == scheme, let target = url.host.flatMap(Target.init(rawValue:)) else { return nil }
        let askId = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?
            .first { $0.name == "askId" }?.value ?? ""
        return (target, askId)
    }

    /// The askId of a voice link, or nil for any other URL.
    static func voiceAskId(_ url: URL) -> String? {
        parse(url).flatMap { $0.target == .voice ? $0.askId : nil }
    }
}

/// Runtime switches for the card's update paths, so one build can tell which path moved
/// the card: either can be turned off from the Status tab. Kept in the App Group.
struct CardSwitches: Codable, Equatable, Sendable {
    var nse = true
    var bg = true
    /// Card mode: an ordinary ask is presented quietly while the Live Activity card shows.
    var quietWhileCard = false

    init(nse: Bool = true, bg: Bool = true, quietWhileCard: Bool = false) {
        self.nse = nse
        self.bg = bg
        self.quietWhileCard = quietWhileCard
    }

    private enum CodingKeys: String, CodingKey { case nse, bg, quietWhileCard }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        nse = try c.decodeIfPresent(Bool.self, forKey: .nse) ?? true
        bg = try c.decodeIfPresent(Bool.self, forKey: .bg) ?? true
        quietWhileCard = try c.decodeIfPresent(Bool.self, forKey: .quietWhileCard) ?? false
    }
}

// MARK: - A build 9 card's state (no options) and a build 47 one (no `more`) still decode

extension CardState {
    private enum CodingKeys: String, CodingKey {
        case askId, window, deployment, title, body, sentAt, state, answer, updatedBy, updatedAt, options, recommended,
             more
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        askId = try c.decode(String.self, forKey: .askId)
        window = try c.decode(String.self, forKey: .window)
        deployment = try c.decode(String.self, forKey: .deployment)
        title = try c.decode(String.self, forKey: .title)
        body = try c.decode(String.self, forKey: .body)
        sentAt = try c.decode(Date.self, forKey: .sentAt)
        state = try c.decode(Phase.self, forKey: .state)
        answer = try c.decode(String.self, forKey: .answer)
        updatedBy = try c.decode(String.self, forKey: .updatedBy)
        updatedAt = try c.decode(Date.self, forKey: .updatedAt)
        options = try c.decodeIfPresent([String].self, forKey: .options) ?? []
        recommended = try c.decodeIfPresent(Int.self, forKey: .recommended)
        more = try c.decodeIfPresent(Int.self, forKey: .more) ?? 0
    }
}

/// Whether the card's ask is still the one to act on (build 10, after build 11 on device:
/// the card stayed on an old local ask and its Approve answered that one).
enum CardFreshness {
    enum Verdict: Equatable {
        /// Act on the card's ask.
        case fresh
        /// This phone already answered the card's ask.
        case answered
        /// A newer ask is known: show it instead.
        case newer(Ask)
    }

    /// `known`: the asks this phone knows (cache and CloudKit). `sameDeployment`: only a
    /// newer ask from the card's own deployment counts (a button press); otherwise any
    /// deployment's (a refresh). An idle card takes the newest known ask.
    static func check(_ card: CardState, known: [Ask], answered: Set<String>, sameDeployment: Bool) -> Verdict {
        let newer = known.filter { a in
            a.askId != card.askId && (!sameDeployment || a.deployment == card.deployment)
                && (card.state == .idle || a.sentAt > card.sentAt)
        }
        if let newest = newer.max(by: { $0.sentAt < $1.sentAt }) { return .newer(newest) }
        if card.state != .idle, answered.contains(card.askId) { return .answered }
        return .fresh
    }
}

/// What the card should show next (build 11). Build 14 on device: an ask answered from its
/// notification stayed "waiting" on the card, also after a restart from Status. Build 10's
/// start built a new card from the cached ask without consulting the answers, which alone
/// explains the restart; why the response refresh logged `fresh` is not established (a
/// lagging `Activity.content` is one guess). Every change now goes through `next`, which
/// consults this phone's answers each time, over the later of the reported state and the
/// one this process last set (`current`).
enum CardPlan {
    /// nil: leave the card as it is. `card` nil: a new card (start), showing the newest
    /// known ask, answered if this phone answered it, or idle.
    ///
    /// `known` is the waiting set (`WaitingSet.of`): an answered card's `more` is counted from it, and an answered
    /// card whose count no longer matches (a request dismissed, closed by its Mac, expired, or an older one
    /// fetched) comes back with the count corrected; a newer request still replaces the card.
    static func next(_ card: CardState?, known: [Ask], answered: [String: String], by: String, at: Date) -> CardState? {
        func show(_ ask: Ask) -> CardState {
            let waiting = CardState.waiting(ask, by: by, at: at)
            return answered[ask.askId].map { waiting.answered($0, by: by, at: at, more: more(for: waiting, known: known)) }
                ?? waiting
        }
        guard let card else {
            return known.max { $0.sentAt < $1.sentAt }.map(show) ?? .idle(by: by, at: at)
        }
        switch CardFreshness.check(card, known: known, answered: Set(answered.keys), sameDeployment: false) {
        case .newer(let ask):
            return show(ask)
        case .answered where card.state != .answered:
            guard let text = answered[card.askId] else { return nil }
            return card.answered(text, by: by, at: at, more: more(for: card, known: known))
        case .answered, .fresh:
            return recounted(card, known: known, by: by, at: at)
        }
    }

    /// The waiting requests other than the card's own: the answered card's "N more waiting".
    static func more(for card: CardState, known: [Ask]) -> Int {
        Set(known.map(\.askId)).subtracting([card.askId]).count
    }

    /// The card's Next: the newest waiting request other than the card's, as waiting, or idle when none is left.
    static func nextWaiting(_ card: CardState, known: [Ask], by: String, at: Date) -> CardState {
        guard let ask = known.filter({ $0.askId != card.askId }).max(by: { $0.sentAt < $1.sentAt }) else {
            return .idle(by: by, at: at, deployment: card.deployment)
        }
        return .waiting(ask, by: by, at: at)
    }

    /// An answered card whose `more` no longer matches `known`, with the count corrected (and a new stamp, so
    /// `current` takes it as the later state); nil for any other card, or when the count still matches.
    private static func recounted(_ card: CardState, known: [Ask], by: String, at: Date) -> CardState? {
        guard card.state == .answered else { return nil }
        let count = more(for: card, known: known)
        guard count != card.more else { return nil }
        var s = card.restamped(by: by, at: at)
        s.more = count
        return s
    }

    /// The card's state to judge: the later of what the system reports and what this phone
    /// last set (in case the system reports an update late; not established). The logs
    /// carry both, and a refresh re-applies the remembered one while they differ.
    static func current(reported: CardState, remembered: CardState?) -> CardState {
        guard let remembered, remembered.updatedAt >= reported.updatedAt else { return reported }
        return remembered
    }
}
