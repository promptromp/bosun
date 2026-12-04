// The stand-in's test commands (status, send, watch, asks, subscribe, unsubscribe), which print JSON lines.
// main.swift dispatches them and holds what they share (emit, fail, usageError, database, deployment); the
// stand-in Mac's own commands are in MacStandIn.swift.
import CloudKit
import Foundation

func describe(_ status: CKAccountStatus) -> String {
  switch status {
  case .available: return "available"
  case .noAccount: return "noAccount"
  case .restricted: return "restricted"
  case .couldNotDetermine: return "couldNotDetermine"
  case .temporarilyUnavailable: return "temporarilyUnavailable"
  @unknown default: return "unknown"
  }
}

func status(_ optionValues: [String: String]) async {
  let id = BosunConfig.containerID
  guard !id.isEmpty else { fail("no BosunContainerID in Info.plist") }
  let env = (Bundle.main.object(forInfoDictionaryKey: "BosunCloudKitEnv") as? String) ?? ""
  do {
    let accountStatus = try await CKContainer(identifier: id).accountStatus()
    emit([
      "command": "status", "accountStatus": describe(accountStatus), "container": id, "environment": env,
      "deployment": deployment(optionValues),
    ])
  } catch {
    fail("accountStatus: \(error)")
  }
}

/// `--option` and `--recommend`: a choice's labels and its recommendation, or a usage error.
func choiceOptions(_ optionValues: [String: String]) -> (options: [String], recommended: Int?) {
  let optionLabels = optionValues["option"].map { $0.components(separatedBy: repeatSeparator) } ?? []
  let options = Choice.options(optionLabels)
  guard
    optionLabels.isEmpty || (optionLabels.count <= Choice.maxOptions && options.count == optionLabels.count)
  else {
    usageError("--option takes 2-6 non-empty labels")
  }
  var recommended: Int?
  if let raw = optionValues["recommend"] {
    guard let number = Int(raw), Choice.recommended(number, options: options) != nil else {
      usageError("--recommend must be 1...\(options.count), with --option")
    }
    recommended = number
  }
  return (options, recommended)
}

func send(_ optionValues: [String: String]) async {
  guard let rawVariant = optionValues["variant"], let variant = Variant(rawValue: rawVariant) else {
    usageError("--variant must be one of \(Variant.allCases.map(\.rawValue))")
  }
  guard let title = optionValues["title"], let body = optionValues["body"] else {
    usageError("--title and --body are required")
  }
  let (options, recommended) = choiceOptions(optionValues)
  let category =
    Choice.category(options: options, recommended: recommended) ?? optionValues["category"]
    ?? AskCategory.decide
  guard AskCategory.all.contains(category) else { usageError("--category must be one of \(AskCategory.all)") }
  let donation: DonationVariant
  if let raw = optionValues["donation"] {
    guard let parsed = DonationVariant(rawValue: raw) else {
      usageError("--donation must be one of \(DonationVariant.allCases.map(\.rawValue))")
    }
    donation = parsed
  } else {
    donation = .v1
  }
  // The Asks zone unless asked otherwise (build 11): only the database/zone subscription's
  // plain alert lets the NSE restyle the notification.
  let zoneName = optionValues["default-zone"] != nil ? "default" : (optionValues["zone"] ?? "asks")
  guard zoneName == "default" || zoneName == "asks" else { usageError("--zone must be default or asks") }
  let db = database()
  let zone: CKRecordZone.ID? = zoneName == "asks" ? AsksZone.id : nil
  let who = deployment(optionValues)
  do {
    if zone != nil { try await AsksZone.ensure(db) }
    // sentAt is stamped last, just before the save, so latencyMs measures the push only.
    let now = Date()
    let full = Ask(
      askId: Ask.newId(now: now), title: title, body: body, variant: variant,
      window: optionValues["window"] ?? "orchestrator", category: category, sentAt: now, deployment: who,
      donation: donation, options: options, recommended: recommended,
      effect: Effect.clean(optionValues["effect"]))
    // The retired default-zone path's push carries the title and body: keep it under
    // APNs' 4096 bytes by cutting a long body (options never are). The Asks zone's push
    // carries no record fields (the NSE fetches the record), so nothing is cut there.
    let ask = zone == nil ? PushBudget.fit(full) : full
    _ = try await db.save(RecordCodec.record(ask, zone: zone))
    emit([
      "command": "send", "askId": ask.askId, "sentAt": ISO.format(ask.sentAt), "variant": variant.rawValue,
      "window": ask.window, "category": category, "zone": zoneName, "deployment": ask.deployment,
      "donation": donation.rawValue,
      "meta": ask.meta.packed, "options": ask.options, "recommended": ask.recommended ?? 0,
      "pushBytes": PushBudget.estimate(ask), "bodyTrimmed": ask.body != full.body,
    ])
  } catch {
    fail("save Ask: \(error)")
  }
}

func row(_ record: CKRecord) -> [String: Any] {
  if let answer = RecordCodec.answer(record) {
    var row: [String: Any] = [
      "type": "Answer", "id": answer.id, "askId": answer.askId, "text": answer.text, "via": answer.via,
      "at": ISO.format(answer.at), "locked": answer.locked, "source": answer.source,
      "deployment": record["deployment"] == nil ? "" : answer.deployment,
    ]
    // A choice: the label is the text; the via names how it was picked.
    if let option = ChoiceVia.option(answer.via) {
      row["choice"] = answer.text
      row["option"] = option
    }
    if answer.via.hasSuffix("-recommended") {
      row["choice"] = answer.text
      row["option"] = "recommended"
    }
    return row
  }
  if let event = RecordCodec.event(record) {
    return [
      "type": "Event", "id": event.id, "name": event.name, "detail": event.detail, "at": ISO.format(event.at),
      "locked": event.locked, "source": event.source,
    ]
  }
  return ["type": record.recordType, "id": record.recordID.recordName]
}

func askRow(_ ask: Ask) -> [String: Any] {
  [
    "type": "Ask", "askId": ask.askId, "title": ask.title, "body": ask.body, "variant": ask.variant.rawValue,
    "window": ask.window, "category": ask.category, "sentAt": ISO.format(ask.sentAt),
    "deployment": ask.deployment,
    "donation": ask.donation.rawValue, "options": ask.options, "recommended": ask.recommended ?? 0,
  ]
}

/// Whether this Mac should act on the Answer: its deployment's, or an unrouted one (none
/// recorded, or `default`: build 4, local tests, generic alerts, shortcuts with no ask).
func isMine(_ record: CKRecord, deployment: String) -> Bool {
  guard record.recordType == RecordType.answer, let recordDeployment = record["deployment"] as? String else {
    return true
  }
  let clean = Deployment.clean(recordDeployment)
  return clean == Deployment.fallback || clean == deployment
}

func watch(_ optionValues: [String: String]) async {
  var since = Date()
  if let sinceText = optionValues["since"] {
    guard let date = ISO.parse(sinceText) else {
      usageError("--since must be ISO 8601, e.g. 2026-12-02T10:00:00Z")
    }
    since = date
  }
  let interval = Double(optionValues["interval"] ?? "5") ?? 5
  let timeout = optionValues["timeout"].flatMap(Double.init)
  let all = optionValues["all"] != nil
  let mine = deployment(optionValues)
  let started = Date()
  // The bound stays at --since: `at` is the phone's clock at creation, and a record can
  // be saved long after it was made (the outbox retries, an extension uploading after
  // delivery). Moving the bound forward would lose those; the seen set de-duplicates.
  var seen = Set<String>()
  emit([
    "command": "watch", "since": ISO.format(since), "interval": interval,
    "deployment": all ? "all" : mine,
  ])
  while true {
    for type in [RecordType.answer, RecordType.event] {
      do {
        let records = try await CloudOps.records(
          database(), type, NSPredicate(format: "at > %@", since as NSDate),
          sortKey: "at", ascending: true)
        for record in records where !seen.contains(record.recordID.recordName) {
          seen.insert(record.recordID.recordName)
          if all || isMine(record, deployment: mine) { emit(row(record)) }
        }
      } catch {
        emit(["warning": "query \(type): \(error)"])
      }
    }
    if let timeout, Date().timeIntervalSince(started) >= timeout {
      emit(["command": "watch", "done": "timeout"])
      return
    }
    try? await Task.sleep(for: .seconds(interval))
  }
}

func asks(_ optionValues: [String: String]) async {
  let limit = Int(optionValues["limit"] ?? "10") ?? 10
  do {
    for ask in try await CloudAsks.fetch(database(), limit: limit) { emit(askRow(ask)) }
  } catch {
    fail("query Ask: \(error)")
  }
}

/// Creates one kind of the phone's subscriptions in whatever environment this build talks
/// to. CloudKit refuses a new kind of subscription in Production ("attempting to create a
/// subscription in a production container") until it exists in Development and the schema
/// is deployed, so a Development build runs this once per kind. Subscriptions.make is the
/// same code the phone registers with.
func subscribe(_ optionValues: [String: String]) async {
  guard let kind = SubscriptionKind(rawValue: optionValues["kind"] ?? "database") else {
    usageError("--kind must be one of \(SubscriptionKind.allCases.map(\.rawValue))")
  }
  let db = database()
  do {
    if kind.needsAsksZone { try await AsksZone.ensure(db) }
    _ = try await db.save(Subscriptions.make(kind))
    emit(["command": "subscribe", "kind": kind.rawValue, "subscriptionID": kind.id, "result": "saved"])
  } catch {
    fail("subscribe \(kind.rawValue): \(error)")
  }
}

func unsubscribe(_ optionValues: [String: String]) async {
  guard let raw = optionValues["kind"], let kind = SubscriptionKind(rawValue: raw) else {
    usageError("--kind must be one of \(SubscriptionKind.allCases.map(\.rawValue))")
  }
  do {
    _ = try await database().deleteSubscription(withID: kind.id)
    emit(["command": "unsubscribe", "kind": kind.rawValue, "subscriptionID": kind.id, "result": "deleted"])
  } catch let ckError as CKError where ckError.code == .unknownItem {
    emit(["command": "unsubscribe", "kind": kind.rawValue, "subscriptionID": kind.id, "result": "absent"])
  } catch {
    fail("unsubscribe \(kind.rawValue): \(error)")
  }
}
