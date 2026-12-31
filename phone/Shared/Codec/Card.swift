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
  /// The agent's own dialog (`ASK_AT_MAC`): the card says it needs the Mac and offers no answer.
  var atMac: Bool = false
  /// A long command (`CommandAsk`): still `atMac` (the card answers nothing), but tapping it opens its page.
  var review: Bool = false
  /// Answered on this phone, the answer not sent yet (`Ask.unsent`): the card says "Not sent yet", not "Answered"
  /// (task:2026-12-12/mnqp5c). Meaningful on the answered phase only.
  var unsent: Bool = false
  /// Handled somewhere else (`CardHandled`): `answer` holds where, and the card says it instead of "Answered".
  /// Meaningful on the answered phase only.
  var elsewhere: Bool = false

  var isChoice: Bool { !options.isEmpty }
  var recommendedLabel: String? { Choice.label(recommended, options: options) }

  static func truncate(_ text: String, _ limit: Int) -> String {
    let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
    return trimmed.count <= limit ? trimmed : String(trimmed.prefix(limit - 1)) + "…"
  }

  static func waiting(_ ask: Ask, by: String, at: Date) -> CardState {
    CardState(
      askId: ask.askId, window: ask.window, deployment: ask.deployment,
      title: truncate(ask.title.isEmpty ? "bosun" : ask.title, titleLimit),
      body: truncate(ask.body, bodyLimit), sentAt: ask.sentAt, state: .waiting, answer: "",
      updatedBy: by, updatedAt: at, options: Choice.options(ask.options),
      recommended: Choice.recommended(ask.recommended, options: Choice.options(ask.options)),
      atMac: ask.needsMac, review: ask.isCommand)
  }

  static func idle(by: String, at: Date, deployment: String = Deployment.fallback) -> CardState {
    CardState(
      askId: "", window: "", deployment: deployment, title: "bosun", body: "Nothing waiting.",
      sentAt: at, state: .idle, answer: "", updatedBy: by, updatedAt: at)
  }

  /// `more`: the other requests still waiting (`CardPlan.more`), for the card's Next. `unsent`: the answer is not
  /// sent yet (`Ask.unsent`).
  func answered(_ text: String, by: String, at: Date, more: Int = 0, unsent: Bool = false) -> CardState {
    var updated = self
    updated.state = .answered
    updated.answer = Self.truncate(text, Self.answerLimit)
    updated.updatedBy = by
    updated.updatedAt = at
    updated.more = more
    updated.unsent = unsent
    updated.elsewhere = false
    return updated
  }

  /// The same content with a new stamp: an alerting update for the request the card already shows sends
  /// this, never the unchanged state (whether iOS alerts for an update that changes nothing is not known).
  func restamped(by: String, at: Date) -> CardState {
    var updated = self
    updated.updatedBy = by
    updated.updatedAt = at
    return updated
  }

  enum ShowDecision: String, Sendable {
    case show
    /// The card already shows this ask (the other path delivered the same push).
    case same
    /// A different ask, older than the one shown.
    case older
    /// A notice, while a request the phone can answer waits: the card stays with that one.
    case notice
  }

  /// Whether an Ask should replace what the card shows: a different ask that is not
  /// older than the one shown (two paths may deliver the same push, in either order).
  /// A notice does so only when no request the phone can answer waits, on the card or in `known` (needed for a
  /// notice only), and gives way to one that comes later (`NewestRequest`). `ownWaits`: false when the card's own
  /// request has left Waiting and the card doesn't say so yet.
  func decide(_ ask: Ask, known: [Ask] = [], ownWaits: Bool = true) -> ShowDecision {
    if state != .idle, ask.askId == askId { return .same }
    let others = known + (ownWaits ? own : [])
    if ask.isNotice, NewestRequest.pick(others + [ask])?.askId != ask.askId { return .notice }
    if state == .idle || (state == .waiting && Notice.isNotice(askId) && ask.takesAnswer) { return .show }
    return ask.sentAt >= sentAt ? .show : .older
  }

  /// The card's own request while it waits, for the pick among it and the others: `known` may lack it.
  var own: [Ask] { state == .waiting ? [ask].compactMap { $0 } : [] }

  /// The Ask the card stands for, for the app's answer screen.
  var ask: Ask? {
    guard state != .idle, !askId.isEmpty else { return nil }
    return Ask(
      askId: askId, title: title, body: body, variant: .active, window: window,
      category: atMac
        ? AskCategory.atMac
        : Choice.category(options: options, recommended: recommended) ?? AskCategory.decide,
      sentAt: sentAt, deployment: deployment, options: options, recommended: recommended)
  }
}

/// The card's words that are worked out, not fixed.
enum CardText {
  /// "1 more waiting", "3 more waiting": the answered card's row beside Next; nil for none.
  static func more(_ count: Int) -> String? {
    guard count > 0 else { return nil }
    return "\(count) more waiting"
  }
}

/// The deep links the card opens: "Answer by voice" (the answer screen, listening) and,
/// for a choice ask, "Choose…" (the ask's option list).
enum CardLink {
  static let scheme = "bosunpoc"

  enum Target: String, Sendable {
    case voice
    case choose
    /// A long command's page (`CommandAsk`), where it is read whole and answered.
    case review
    /// A proposal's page with the Other… box open (`CardActions.otherLabel`).
    case other
  }

  static func url(_ target: Target, askId: String) -> URL? {
    var components = URLComponents()
    components.scheme = scheme
    components.host = target.rawValue
    components.queryItems = [URLQueryItem(name: "askId", value: askId)]
    return components.url
  }

  static func voice(askId: String) -> URL? { url(.voice, askId: askId) }
  static func choose(askId: String) -> URL? { url(.choose, askId: askId) }
  static func review(askId: String) -> URL? { url(.review, askId: askId) }
  static func other(askId: String) -> URL? { url(.other, askId: askId) }

  /// Where a card link goes and for which ask, or nil for any other URL.
  static func parse(_ url: URL) -> (target: Target, askId: String)? {
    guard url.scheme == scheme, let target = url.host.flatMap(Target.init(rawValue:)) else { return nil }
    let askId =
      URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?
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
  /// Settings' "Show the card": off, no card starts, on its own or from Siri (`CardResume`).
  var card = true

  init(nse: Bool = true, bg: Bool = true, quietWhileCard: Bool = false, card: Bool = true) {
    self.nse = nse
    self.bg = bg
    self.quietWhileCard = quietWhileCard
    self.card = card
  }

  private enum CodingKeys: String, CodingKey { case nse, bg, quietWhileCard, card }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    nse = try container.decodeIfPresent(Bool.self, forKey: .nse) ?? true
    bg = try container.decodeIfPresent(Bool.self, forKey: .bg) ?? true
    quietWhileCard = try container.decodeIfPresent(Bool.self, forKey: .quietWhileCard) ?? false
    card = try container.decodeIfPresent(Bool.self, forKey: .card) ?? true
  }
}

// MARK: - A build 9 card's state (no options) and a build 47 one (no `more`) still decode

extension CardState {
  private enum CodingKeys: String, CodingKey {
    case askId, window, deployment, title, body, sentAt, state, answer, updatedBy, updatedAt, options,
      recommended,
      more, atMac, review, unsent, elsewhere
  }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    askId = try container.decode(String.self, forKey: .askId)
    window = try container.decode(String.self, forKey: .window)
    deployment = try container.decode(String.self, forKey: .deployment)
    title = try container.decode(String.self, forKey: .title)
    body = try container.decode(String.self, forKey: .body)
    sentAt = try container.decode(Date.self, forKey: .sentAt)
    state = try container.decode(Phase.self, forKey: .state)
    answer = try container.decode(String.self, forKey: .answer)
    updatedBy = try container.decode(String.self, forKey: .updatedBy)
    updatedAt = try container.decode(Date.self, forKey: .updatedAt)
    options = try container.decodeIfPresent([String].self, forKey: .options) ?? []
    recommended = try container.decodeIfPresent(Int.self, forKey: .recommended)
    more = try container.decodeIfPresent(Int.self, forKey: .more) ?? 0
    atMac = try container.decodeIfPresent(Bool.self, forKey: .atMac) ?? false
    review = try container.decodeIfPresent(Bool.self, forKey: .review) ?? false
    unsent = try container.decodeIfPresent(Bool.self, forKey: .unsent) ?? false
    elsewhere = try container.decodeIfPresent(Bool.self, forKey: .elsewhere) ?? false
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
  /// deployment's (a refresh). An idle card takes the newest known ask. Newest is `NewestRequest`'s: a notice never
  /// overtakes a request the phone can answer, the card's own included, and a card at the Mac (a notice's too) gives
  /// way to an older one that takes an answer when a notice is the newest.
  static func check(_ card: CardState, known: [Ask], answered: Set<String>, sameDeployment: Bool) -> Verdict {
    let others = known.filter { !sameDeployment || $0.deployment == card.deployment }
    let own = others.contains { $0.askId == card.askId } ? [] : card.own
    if let newest = NewestRequest.pick(others + own), newest.askId != card.askId {
      let atMac = card.state == .waiting && card.atMac
      if card.state == .idle || newest.sentAt > card.sentAt || (atMac && newest.takesAnswer) {
        return .newer(newest)
      }
    }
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
  ///
  /// A request whose answer missed (`Ask.missed`) is back at the Mac: this phone's answer no longer counts for it, and
  /// a card that said it was answered shows it waiting there.
  ///
  /// A request whose answer is not sent yet (`Ask.unsent`) is in `known` but waits on no one: the card shows it only
  /// as its own answered request, saying "Not sent yet" until the answer is sent, and never moves to it, starts with
  /// it or counts it in `more`.
  static func next(
    _ card: CardState?, known: [Ask], answered allAnswered: [String: String], by: String, at: Date
  ) -> CardState? {
    let missed = Set(known.filter { $0.missed != nil }.map(\.askId))
    let unsent = Set(known.filter { $0.unsent != nil }.map(\.askId))
    let answered = allAnswered.filter { !missed.contains($0.key) }
    let waitingOnYou = known.filter { $0.unsent == nil }
    func show(_ ask: Ask) -> CardState {
      let waiting = CardState.waiting(ask, by: by, at: at)
      return answered[ask.askId].map {
        waiting.answered($0, by: by, at: at, more: more(for: waiting, known: known))
      }
        ?? waiting
    }
    guard let card else {
      return NewestRequest.pick(waitingOnYou).map(show) ?? .idle(by: by, at: at)
    }
    let freshness = CardFreshness.check(
      card, known: waitingOnYou, answered: Set(answered.keys), sameDeployment: false)
    switch freshness {
    case .newer(let ask):
      return show(ask)
    case .answered where card.state != .answered:
      guard let text = answered[card.askId] else { return nil }
      return card.answered(
        text, by: by, at: at, more: more(for: card, known: known), unsent: unsent.contains(card.askId))
    case .answered, .fresh:
      if let back = backAtMac(card, known: known, missed: missed) { return show(back) }
      if let left = leftWaiting(card, known: known, by: by, at: at) { return left }
      return recounted(card, known: known, unsent: unsent, by: by, at: at)
    }
  }

  /// How long an answered card (or one handled at the Mac) keeps saying so after its last change, before it follows
  /// Waiting: long enough to read what was answered, then the card shows what the app shows (task:2026-12-16/tk4npc).
  static let answeredKept: TimeInterval = 60

  /// An answered card whose request has left Waiting (not in `known`, which keeps a request whose answer missed or is
  /// not sent yet), `answeredKept` after its last change: the newest request still waiting, or idle ("Nothing needs
  /// you") when none is. Else nil. The card stays live when nothing waits, so that a new request can still reach it
  /// while the app is closed.
  private static func leftWaiting(_ card: CardState, known: [Ask], by: String, at: Date) -> CardState? {
    guard card.state == .answered, at.timeIntervalSince(card.updatedAt) >= answeredKept,
      !known.contains(where: { $0.askId == card.askId })
    else { return nil }
    return nextWaiting(card, known: known, by: by, at: at)
  }

  /// The card's own request when its answer missed and the card doesn't yet show it waiting at the Mac; else nil.
  private static func backAtMac(_ card: CardState, known: [Ask], missed: Set<String>) -> Ask? {
    guard missed.contains(card.askId), card.state != .waiting || !card.atMac else { return nil }
    return known.first { $0.askId == card.askId }
  }

  /// The waiting requests other than the card's own: the answered card's "N more waiting". One whose answer is not
  /// sent yet (`Ask.unsent`) waits on no one, and is not counted.
  static func more(for card: CardState, known: [Ask]) -> Int {
    Set(known.filter { $0.unsent == nil }.map(\.askId)).subtracting([card.askId]).count
  }

  /// The card's Next: the newest waiting request (`NewestRequest`) other than the card's, as waiting, or idle when
  /// none is left. Never one whose answer is not sent yet: shown as waiting, it would offer a second answer.
  static func nextWaiting(_ card: CardState, known: [Ask], by: String, at: Date) -> CardState {
    let candidates = known.filter { $0.askId != card.askId && $0.unsent == nil }
    guard let ask = NewestRequest.pick(candidates) else {
      return .idle(by: by, at: at, deployment: card.deployment)
    }
    return .waiting(ask, by: by, at: at)
  }

  /// An answered card whose `more` no longer matches `known`, or whose "Not sent yet" no longer matches the outbox
  /// (`unsent`: the ask ids whose answer is not sent yet), corrected (and with a new stamp, so `current` takes it as
  /// the later state); nil for any other card, or when both still match.
  private static func recounted(
    _ card: CardState, known: [Ask], unsent: Set<String>, by: String, at: Date
  ) -> CardState? {
    guard card.state == .answered else { return nil }
    let count = more(for: card, known: known)
    let isUnsent = unsent.contains(card.askId)
    guard count != card.more || isUnsent != card.unsent else { return nil }
    var updated = card.restamped(by: by, at: at)
    updated.more = count
    updated.unsent = isUnsent
    return updated
  }

  /// The card's state to judge: the later of what the system reports and what this phone
  /// last set (in case the system reports an update late; not established). The logs
  /// carry both, and a refresh re-applies the remembered one while they differ.
  static func current(reported: CardState, remembered: CardState?) -> CardState {
    guard let remembered, remembered.updatedAt >= reported.updatedAt else { return reported }
    return remembered
  }
}
