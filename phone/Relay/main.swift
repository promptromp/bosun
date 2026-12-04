// BosunRelay: the Mac side of bosun's iPhone app. A command line inside an app bundle (CloudKit
// needs the bundle's entitlements and provisioning profile).
//
//   BosunRelay.app/Contents/MacOS/BosunRelay run --bosun <path> [--state <dir>] [--deployment <name>]
//       [--label <job label>]
//   ... status --json [--state <dir>]
//
// run and status --json are the relay itself (Relay/RelayMain.swift). The rest are test commands, the
// stand-in's, and print JSON lines:
//
//   ... status
//   ... send --variant communication --title T --body B [--window W] [--category ASK_DECIDE_AUTH] [--zone asks]
//   ... watch [--since <ISO8601>] [--interval 5] [--timeout <sec>] [--all]
//   ... asks [--limit N]
//   ... subscribe --kind query|database|zone|silent
//   ... send ... --variant communication --donation v1|me|group|email   (Siri Reply variants)
//   ... send ... --option "Retry in the client" --option "Retry in the queue" --option "Wait" [--recommend 2]
//   ... send ... --effect "Pushes 3 commits. Nothing is merged."   (what answering sets off, at most 300 characters)
//
// mac-report, command and serve-commands: the stand-in Mac (Relay/MacStandIn.swift).
//
// Every test command takes --deployment <name>: which bosun this Mac is (a work laptop, a
// personal Mac; several can share one iCloud account). Default: $BOSUN_DEPLOYMENT, else
// "default" (opt-in, so the working path's notifications stay as they were).
import CloudKit
import Foundation

setvbuf(stdout, nil, _IOLBF, 0)  // line-buffered: `watch` is read through pipes

let usage = """
  usage: BosunRelay <command> [options]
    run --bosun PATH [--state DIR] [--deployment NAME] [--label JOB_LABEL]
         (the relay's loop, which launchd keeps running; DIR: ~/Library/Application Support/BosunRelay)
    status --json [--state DIR]          (what the running relay last wrote, and whether it runs)

  Test commands (the stand-in), each with [--deployment NAME]:
    status                               (the container, environment and iCloud account)
    send --variant <active|timeSensitive|communication|passive|unknown> --title T --body B [--window W]
         [--category ASK_DECIDE|ASK_DECIDE_AUTH] [--zone asks|default] [--default-zone]
         [--donation v1|me|group|email] [--option LABEL ... (2-6, repeatable) [--recommend N]]
         [--effect TEXT]
         (--effect: what answering sets off, at most 300 characters (a new field: deploy the schema first,
          docs/design/phone-waiting.md))
         (--zone asks, the default since build 11: the database/zone subscription's plain-alert path;
          --zone default: the retired query subscription's, whose localization-key alert iOS shows raw;
          --variant unknown: as a newer Mac's variant reads, shown as active but never quietened by card mode;
          --donation: how a communication notification donates it, carried in meta, default v1;
          --option: a choice ask, labels of at most 40 characters; --recommend: the recommended one, 1-based;
          the category follows: ASK_CHOICE with a recommendation, ASK_CHOICE_NOREC without)
    watch [--since <ISO8601>] [--interval 5] [--timeout <sec>] [--all]
         (Answers for this deployment, or with none recorded; --all: every deployment's)
    asks [--limit N]                     (both zones, newest first)
    subscribe --kind database|zone|silent|silentAsks|query (creates that subscription in this build's environment;
         silentAsks: the silent one scoped to the Asks zone;
         query: retired, iOS ignores the NSE's changes to its localization-key alert;
         silent: a content-available push on Ask creation, for the Live Activity card)
    unsubscribe --kind query|database|zone|silent|silentAsks   (deletes it; a missing one counts as deleted)
    mac-report [--scenario current|outdated|update|stopped|password|working] [--close <askId>,<askId>]
         (a stand-in Mac: saves this deployment's Mac record, overwriting it)
    command --action schedule|refresh|update|start|stop [--arg K=V ...]
         (saves a requested Command, to test without the phone)
    serve-commands --dry-run [--interval 5] [--timeout 600]
         (answers this deployment's requested commands with "would run: ..."; starts nothing)
  --deployment NAME   which bosun this is (default: $BOSUN_DEPLOYMENT, else "default"; for run, "default"
                      until bosun's report names the Mac)
  """

/// Options that take no value.
let flags: Set<String> = ["default-zone", "all", "dry-run", "json"]

func emit(_ object: [String: Any]) {
  guard
    let data = try? JSONSerialization.data(
      withJSONObject: object, options: [.sortedKeys, .withoutEscapingSlashes]),
    let text = String(data: data, encoding: .utf8)
  else { return }
  print(text)
}

func fail(_ message: String, code: Int32 = 1) -> Never {
  emit(["error": message])
  exit(code)
}

func usageError(_ message: String) -> Never {
  FileHandle.standardError.write(Data((message + "\n" + usage + "\n").utf8))
  exit(2)
}

/// Joins the values of the one repeatable option, `--option`, in its dictionary entry.
let repeatSeparator = "\u{1F}"

/// `--key value` pairs (and `--flag`s) after the command. LaunchServices' own arguments
/// (-psn_, -NS...) are dropped. `--option` may repeat: its values are joined by
/// `repeatSeparator`.
func parse(_ argv: [String]) -> (String, [String: String])? {
  let args = argv.filter { !$0.hasPrefix("-psn_") }
  var cleaned: [String] = []
  var index = 0
  while index < args.count {
    if args[index].hasPrefix("-NS") {
      index += 2
      continue
    }
    cleaned.append(args[index])
    index += 1
  }
  guard let cmd = cleaned.first else { return nil }
  var opts: [String: String] = [:]
  var rest = Array(cleaned.dropFirst())
  while !rest.isEmpty {
    let key = rest.removeFirst()
    guard key.hasPrefix("--") else { usageError("bad option: \(key)") }
    let name = String(key.dropFirst(2))
    if flags.contains(name) {
      opts[name] = "1"
      continue
    }
    guard !rest.isEmpty else { usageError("\(key) needs a value") }
    let value = rest.removeFirst()
    if name == "option" || name == "arg", let earlier = opts[name] {
      opts[name] = earlier + repeatSeparator + value
      continue
    }
    opts[name] = value
  }
  return (cmd, opts)
}

/// Opt-in: without --deployment or $BOSUN_DEPLOYMENT it is `default`, which adds nothing
/// to the notification (no subtitle, build 4's sender name).
func deployment(_ optionValues: [String: String]) -> String {
  if let explicit = optionValues["deployment"] { return Deployment.clean(explicit) }
  if let fromEnvironment = ProcessInfo.processInfo.environment["BOSUN_DEPLOYMENT"], !fromEnvironment.isEmpty {
    return Deployment.clean(fromEnvironment)
  }
  return Deployment.fallback
}

func database() -> CKDatabase {
  let id = BosunConfig.containerID
  guard !id.isEmpty else { fail("no BosunContainerID in Info.plist") }
  return CKContainer(identifier: id).privateCloudDatabase
}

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

guard let (command, options) = parse(Array(CommandLine.arguments.dropFirst())) else {
  // No arguments (double-clicked, or run from Xcode): there is no window in this spike.
  print(usage)
  exit(0)
}

switch command {
case "run": await RelayMain.run(options)
case "status" where options["json"] != nil: RelayMain.status(options)
case "status": await status(options)
case "send": await send(options)
case "watch": await watch(options)
case "asks": await asks(options)
case "subscribe": await subscribe(options)
case "unsubscribe": await unsubscribe(options)
case "mac-report": await macReport(options)
case "command": await requestCommand(options)
case "serve-commands": await serveCommands(options)
case "help", "--help", "-h": print(usage)
default: usageError("unknown command: \(command)")
}
exit(0)
