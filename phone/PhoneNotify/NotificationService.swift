// Restyles each CloudKit push by the Ask's variant before iOS shows it (and before
// Siri decides whether to announce it). Swift 5 mode, see project.yml.
//
// Three paths, by the kind of push:
//   query  CKQueryNotification: the alert already holds the Ask's title and body, and
//          `meta`/`sentAt` ride along (desiredKeys).
//   db     CKDatabaseNotification, and
//   zone   CKRecordZoneNotification: a static "bosun needs you"; the extension fetches
//          the Asks zone's changes (fetch-changes, not CKQuery, which lags on Production)
//          and rewrites the alert from the newest unshown Ask.
// A request that came late (`Lateness`) and a push with nothing new behind it arrive quietly
// (`Delivery`); only a fetch that failed keeps the loud generic alert.
import CloudKit
import UserNotifications

final class NotificationService: UNNotificationServiceExtension {
  private var contentHandler: ((UNNotificationContent) -> Void)?
  private var fallback: UNNotificationContent?
  private var delivered = false
  private let lock = NSLock()

  /// Well inside the extension's ~30 s budget.
  private static let fetchTimeout: Double = 8
  /// How long the card's update may hold the alert.
  private static let cardTimeout: Double = 1.5
  /// How long the read of the Macs' closes may take (beside the alert's work; the alert never waits for it).
  private static let closesTimeout: Double = 4

  override func didReceive(
    _ request: UNNotificationRequest,
    withContentHandler contentHandler: @escaping (UNNotificationContent) -> Void
  ) {
    self.contentHandler = contentHandler
    self.fallback = request.content
    let received = Date()
    Task { await self.process(request, received: received) }
  }

  override func serviceExtensionTimeWillExpire() {
    Recorder.note("nse-expired", "delivered the unstyled content", source: Source.notify)
    if let fallback { deliver(fallback) }
  }

  private func deliver(_ content: UNNotificationContent) {
    lock.lock()
    let handler = delivered ? nil : contentHandler
    delivered = true
    lock.unlock()
    handler?(content)
  }

  /// What a path found out about the Ask behind the push.
  private struct Resolved {
    var path: String
    var askId: String
    var meta: AskMeta?
    var sentAt: Date?
    var title: String?
    var body: String?
    var note: String = ""
    /// What the db and zone paths' fetch found (the query path's push carries its request).
    var fetch: PushFetch = .found
  }

  private func process(_ request: UNNotificationRequest, received: Date) async {
    guard let content = request.content.mutableCopy() as? UNMutableNotificationContent else {
      if let fallback { deliver(fallback) }
      return
    }
    // Snoozes that ended, or whose request has left Waiting, are dropped on every push.
    _ = Snoozes.current()
    // What the Macs closed since (the closed map, their notifications), read beside the alert's work and awaited only
    // after the alert is out: best effort, since iOS may end the extension once it is delivered.
    async let closes = ClosesCatchUp.run(timeout: Self.closesTimeout)
    var items: [Outgoing] = []
    // The real push's size (its userInfo as JSON), to check PushBudget's estimate.
    let pushBytes = Self.bytes(request.content.userInfo)
    let resolved = await resolve(content, items: &items)
    let delivery = Delivery.of(fetch: resolved.fetch, sentAt: resolved.sentAt, now: received)
    Self.applyText(resolved, delivery: delivery, to: content, items: &items)
    let meta = Self.tag(content, resolved: resolved)
    items.append(
      Self.receivedEvent(resolved, meta: meta, content: content, pushBytes: pushBytes, received: received))
    if resolved.askId != "unknown" {
      items.append(await Self.cacheAndShowOnCard(resolved, meta: meta, content: content, received: received))
    }

    // A choice ask's body says which option is recommended (after the Ask is cached
    // with its own body).
    content.body = Choice.body(content.body, options: meta.options, recommended: meta.recommended)
    var styled = await Self.present(
      content, resolved: resolved, meta: meta, late: delivery == .late, items: &items)
    // Late, or nothing new behind the push: in Notification Center (and Waiting), quietly, never a burst.
    if delivery.quiet {
      styled = Self.quietly(styled)
      items.append(
        Recorder.event(
          delivery == .late ? "nse-late" : "nse-quiet",
          "path=\(resolved.path) askId=\(resolved.askId) delivered=passive", source: Source.notify))
    }
    // A push delivered again for a request that is snoozed stays in Notification Center, quietly.
    if resolved.askId != "unknown", Snoozes.holds(askId: resolved.askId, deployment: meta.deployment) {
      styled = Self.quietly(styled)
      items.append(
        Recorder.event("nse-snoozed", "askId=\(resolved.askId) delivered=passive", source: Source.notify))
    }
    // Show it first; the upload is best effort and the app retries the outbox.
    deliver(styled)
    items.append(Recorder.event("nse-closes", await closes.detail, source: Source.notify))
    await Recorder.upload(items, source: Source.notify)
  }

  /// The Ask behind the push, by the kind of push.
  private func resolve(_ content: UNMutableNotificationContent, items: inout [Outgoing]) async -> Resolved {
    let note = CKNotification(fromRemoteNotificationDictionary: content.userInfo)
    switch note {
    case let queryNotification as CKQueryNotification:
      return await queryPath(queryNotification, content: content, items: &items)
    case let zoneNotification as CKRecordZoneNotification:
      return await changesPath("zone", subscriptionID: zoneNotification.subscriptionID, items: &items)
    case let databaseNotification as CKDatabaseNotification:
      return await changesPath("db", subscriptionID: databaseNotification.subscriptionID, items: &items)
    default:
      items.append(
        Recorder.event(
          "nse-not-cloudkit", "keys=\(content.userInfo.keys.map { "\($0)" }.sorted())",
          source: Source.notify))
      return Resolved(path: "none", askId: "unknown")
    }
  }

  /// The title and body the path found, or the plain generic text when a fetch found nothing (quiet) or failed.
  private static func applyText(
    _ resolved: Resolved, delivery: Delivery, to content: UNMutableNotificationContent,
    items: inout [Outgoing]
  ) {
    if let title = resolved.title, !title.isEmpty { content.title = title }
    if let body = resolved.body, !body.isEmpty { content.body = body }
    if delivery.generic {
      // The fetch failed or found nothing new: the plain generic text, Approve/Deny's
      // category (whose answers file as unknown), never a half-styled one.
      content.title = "bosun"
      content.body = "bosun needs you"
      content.categoryIdentifier = AskCategory.decide
      items.append(
        Recorder.event("nse-generic", "path=\(resolved.path) \(resolved.note)", source: Source.notify))
    }
  }

  /// The category, thread and userInfo by the Ask's meta; returns the meta.
  private static func tag(_ content: UNMutableNotificationContent, resolved: Resolved) -> AskMeta {
    // No meta: the variant is unknown (presented as an ordinary request, never quietened by card mode).
    let meta =
      resolved.meta
      ?? AskMeta(
        variant: .unknown, window: "bosun",
        category: AskCategory.lenient(content.categoryIdentifier))
    // A choice ask's category follows its options (whatever the subscription said); a proposal's approval has its
    // own, with Reject and no Reply.
    content.categoryIdentifier = NotificationCategory.of(
      askId: resolved.askId,
      category: Choice.category(options: meta.options, recommended: meta.recommended) ?? meta.category)
    content.threadIdentifier = Styler.conversationID(window: meta.window, deployment: meta.deployment)
    var info = content.userInfo
    info["askId"] = resolved.askId
    info["window"] = meta.window
    info["variant"] = meta.variant.rawValue
    info["deployment"] = meta.deployment
    if !meta.options.isEmpty {
      info["options"] = meta.options
      info["recommended"] = meta.recommended ?? 0
    }
    content.userInfo = info
    return meta
  }

  private static func receivedEvent(
    _ resolved: Resolved, meta: AskMeta, content: UNMutableNotificationContent, pushBytes: Int, received: Date
  ) -> Outgoing {
    let latency = resolved.sentAt.map { "\(PushCodec.latencyMs(sentAt: $0, now: received))" } ?? "unknown"
    return Recorder.event(
      "nse-received",
      "path=\(resolved.path) askId=\(resolved.askId) deployment=\(meta.deployment) "
        + "variant=\(meta.variant.rawValue) window=\(meta.window) "
        + "category=\(content.categoryIdentifier) donation=\(meta.donation.rawValue) "
        + "options=\(meta.options.count) recommended=\(meta.recommended ?? 0) pushBytes=\(pushBytes) "
        + "latencyMs=\(latency)"
        + (resolved.note.isEmpty ? "" : " \(resolved.note)"),
      source: Source.notify)
  }

  /// Caches the Ask as shown, then puts it on the card; returns the card's `la-update` event.
  private static func cacheAndShowOnCard(
    _ resolved: Resolved, meta: AskMeta, content: UNMutableNotificationContent, received: Date
  ) async -> Outgoing {
    let ask = Ask(
      askId: resolved.askId, title: content.title, body: content.body, variant: meta.variant,
      window: meta.window, category: meta.category, sentAt: resolved.sentAt ?? received,
      deployment: meta.deployment, donation: meta.donation, options: meta.options,
      recommended: meta.recommended)
    LatestAsk.save(ask)
    Conversations.remember(ask)
    ShownAsks.add(ask.askId)
    // The card first, before deliver: once the content handler runs, the extension
    // may be killed. Capped, so a stuck ActivityKit call cannot hold the alert.
    let card = await CardControl.pathUpdate(ask, path: "nse", timeout: Self.cardTimeout)
    return Recorder.event("la-update", card, source: Source.notify)
  }

  /// The same content, passive and without sound (whatever the variant says), so it does not alert.
  private static func quietly(_ content: UNNotificationContent) -> UNNotificationContent {
    guard let quiet = content.mutableCopy() as? UNMutableNotificationContent else { return content }
    quiet.sound = nil
    quiet.interruptionLevel = .passive
    return quiet
  }

  /// The content styled as card mode says to present it.
  /// `late`: card mode is skipped (no claim, no wait for the card), since it is delivered quietly anyway.
  private static func present(
    _ content: UNMutableNotificationContent, resolved: Resolved, meta: AskMeta, late: Bool,
    items: inout [Outgoing]
  ) async -> UNNotificationContent {
    let variant = meta.variant.presented(category: meta.category)
    let (presented, why) =
      late
      ? (variant, "off")
      : await Self.cardModeVariant(askId: resolved.askId, variant: variant, sentAt: resolved.sentAt)
    if why != "off" {
      items.append(
        Recorder.event(
          "card-mode",
          "askId=\(resolved.askId) variant=\(meta.variant.rawValue) "
            + "presented=\(presented.rawValue) \(why)",
          source: Source.notify))
    }
    let (styled, failure) = await Styler.apply(
      presented, window: meta.window, deployment: meta.deployment,
      donation: meta.donation, to: content)
    if let failure {
      items.append(Recorder.event("style-failed", "\(resolved.askId): \(failure)", source: Source.notify))
    }
    return styled
  }

  /// Card mode: the variant to present, by the pure `CardMode.nseDecision` and `nseAfterClaim`; this does the
  /// I/O and the polling (at most `CardMode.claimWait`). The second element is for the event log, with the
  /// time since the request was sent at the decision and how long this waited, so a device run shows
  /// whether the app's background path usually gets there first.
  private static func cardModeVariant(askId: String, variant: Variant, sentAt: Date?) async -> (
    Variant, String
  ) {
    let switches = CardSwitchStore.load()
    let sighting = CardSightingStore.load()
    guard askId != "unknown" else { return (variant, "off") }
    func decide() -> NSEDecision {
      CardMode.nseDecision(
        variant: variant, switches: switches, sighting: sighting, now: Date(),
        claimant: CardClaims.claimant(askId: askId))
    }
    let started = Date()
    func note(_ what: String) -> String {
      let age = sentAt.map { "\(Int(Date().timeIntervalSince($0) * 1000))" } ?? "unknown"
      return "\(what) waitedMs=\(Int(Date().timeIntervalSince(started) * 1000)) ageMs=\(age)"
    }
    var decision = decide()
    while decision == .awaitCard, Date().timeIntervalSince(started) < CardMode.claimWait {
      try? await Task.sleep(nanoseconds: UInt64(CardMode.claimPoll * 1_000_000_000))
      decision = decide()
    }
    switch decision {
    case .alert:
      return (variant, switches.quietWhileCard ? note("alert") : "off")
    case .alertAndClaim:
      let claimResult = CardClaims.claim(askId: askId, by: .notification)
      return (variant, note("alert claim=\(claimResult)"))
    case .passive:
      return (.passive, note("passive card-alerted"))
    case .awaitCard:
      let claimResult = CardClaims.claim(askId: askId, by: .notification)
      let claimant = CardClaims.claimant(askId: askId)
      let outcome = CardMode.nseAfterClaim(result: claimResult, claimant: claimant)
      let detail = note(
        "\(outcome == .passive ? "passive" : "alert") claim=\(claimResult) claimant=\(claimant?.rawValue ?? "none")"
      )
      return (outcome == .passive ? .passive : variant, detail)
    }
  }

  private func queryPath(
    _ notification: CKQueryNotification, content: UNMutableNotificationContent,
    items: inout [Outgoing]
  ) async -> Resolved {
    var pushed = PushCodec.parse(
      fields: notification.recordFields, recordName: notification.recordID?.recordName)
    if !pushed.missing.isEmpty {
      items.append(
        Recorder.event(
          "nse-missing-fields", "missing=\(pushed.missing) isPruned=\(notification.isPruned)",
          source: Source.notify))
    }
    var resolved = Resolved(
      path: "query", askId: pushed.askId ?? "unknown", meta: pushed.meta, sentAt: pushed.sentAt)
    // The packed fields did not come: fetch the record itself, within a few seconds.
    if pushed.meta == nil, let id = notification.recordID, let ask = await Self.fetchAsk(id) {
      pushed.meta = ask.meta
      resolved.meta = ask.meta
      resolved.sentAt = resolved.sentAt ?? ask.sentAt
      if content.title.isEmpty { resolved.title = ask.title }
      if content.body.isEmpty { resolved.body = ask.body }
      items.append(Recorder.event("nse-fetched-record", id.recordName, source: Source.notify))
    }
    return resolved
  }

  /// The database and zone subscriptions: fetch the Asks zone's changes and show the
  /// newest unshown Ask; nothing new, the generic text quietly; on failure or timeout, the generic alert.
  private func changesPath(
    _ path: String, subscriptionID: String?, items: inout [Outgoing]
  ) async -> Resolved {
    let sub = subscriptionID ?? "nil"
    switch await AsksZoneChanges.shared.next(timeout: Self.fetchTimeout) {
    case .success((let ask?, let pending)):
      return Resolved(
        path: path, askId: ask.askId, meta: ask.meta, sentAt: ask.sentAt, title: ask.title,
        body: ask.body, note: "subscription=\(sub) pending=\(pending)")
    case .success((nil, _)):
      // Normal: a coalesced push, or one whose Ask an earlier push already showed.
      items.append(
        Recorder.event("nse-nothing-new", "path=\(path) subscription=\(sub)", source: Source.notify))
      return Resolved(path: path, askId: "unknown", note: "subscription=\(sub) generic", fetch: .nothingNew)
    case .failure(let error):
      items.append(
        Recorder.event(
          "nse-fetch-failed", "path=\(path) subscription=\(sub) error=\(error)",
          source: Source.notify))
      return Resolved(path: path, askId: "unknown", note: "subscription=\(sub) generic", fetch: .failed)
    }
  }

  /// The payload's size as JSON, or -1 if it does not serialize.
  private static func bytes(_ userInfo: [AnyHashable: Any]) -> Int {
    var dict: [String: Any] = [:]
    for (key, value) in userInfo { dict["\(key)"] = value }
    guard JSONSerialization.isValidJSONObject(dict),
      let data = try? JSONSerialization.data(withJSONObject: dict)
    else { return -1 }
    return data.count
  }

  private static func fetchAsk(_ id: CKRecord.ID) async -> Ask? {
    guard !BosunConfig.containerID.isEmpty else { return nil }
    let db = CKContainer(identifier: BosunConfig.containerID).privateCloudDatabase
    return await withTimeout(5) { (try? await db.record(for: id)).flatMap(RecordCodec.ask) }
  }
}
