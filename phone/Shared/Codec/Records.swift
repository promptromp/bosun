// The records the Mac and the phone exchange through the private CloudKit database,
// and how they are written to and read from CKRecord, a push payload's fields and the
// App Group's JSON-lines log. Compiled into every target and into `swift test`.
import CloudKit
import Foundation

enum RecordType {
  static let ask = "Ask"
  static let answer = "Answer"
  static let event = "Event"
  static let mac = "Mac"
  static let command = "Command"
}

/// How the phone should present an Ask. A string this build does not know, or none, reads as `.unknown`.
enum Variant: String, CaseIterable, Codable, Sendable {
  case active
  case timeSensitive
  case communication
  case passive
  /// Missing, or a variant this build does not know (a newer Mac's): presented as `.active`, but card mode
  /// never quietens it, since it may be urgent (only a request read explicitly as `active` is quietened).
  case unknown

  init(lenient raw: String?) {
    self = raw.flatMap { Variant(rawValue: $0) } ?? .unknown
  }
}

enum AskCategory {
  static let decide = "ASK_DECIDE"
  static let decideAuth = "ASK_DECIDE_AUTH"
  /// A choice ask with a recommended option: Use recommended, Choose…, Answer by voice.
  static let choice = "ASK_CHOICE"
  /// A choice ask without one: Choose…, Answer by voice.
  static let choiceNoRecommendation = "ASK_CHOICE_NOREC"
  static let all = [decide, decideAuth, choice, choiceNoRecommendation]

  static func lenient(_ raw: String?) -> String {
    guard let raw, all.contains(raw) else { return decide }
    return raw
  }
}

/// Which bosun (a Mac, an account) an Ask came from and its Answers go back to. Several
/// can share one iCloud account: a work laptop and a personal Mac.
enum Deployment {
  static let fallback = "default"

  /// Keeps it short and free of the separators the packed formats use.
  static func clean(_ value: String?) -> String {
    let cleaned = (value ?? "").replacingOccurrences(of: "|", with: "/").trimmingCharacters(
      in: .whitespacesAndNewlines)
    return cleaned.isEmpty ? fallback : String(cleaned.prefix(40))
  }
}

/// A window's name as the packed formats carry it: no separator, at most 40 characters.
enum WindowName {
  static let maxLength = 40

  static func clean(_ name: String) -> String {
    String(name.replacingOccurrences(of: "|", with: "/").prefix(maxLength))
  }
}

/// Build 9's Siri Reply experiment: how a communication notification's incoming message
/// is donated. Each differs from `v1` (build 8's) by exactly one change; the conversation
/// id and the sender's customIdentifier are the same in all four.
enum DonationVariant: String, CaseIterable, Codable, Sendable {
  /// Build 8's: a sender, no recipients, no group name.
  case v1
  /// Recipients hold an INPerson with isMe = true.
  case me
  /// speakableGroupName "bosun".
  case group
  /// The sender's handle is an email address, `<window>@bosun.invalid`.
  case email

  init(lenient raw: String?) {
    self = raw.flatMap { DonationVariant(rawValue: $0) } ?? .v1
  }

  /// `<window>@bosun.invalid`, the window lowercased with anything but letters, digits,
  /// dots and dashes turned into dashes (`.invalid` never resolves: RFC 2606).
  static func emailHandle(window: String) -> String {
    let allowed = Set("abcdefghijklmnopqrstuvwxyz0123456789.-")
    var local = String(window.lowercased().map { allowed.contains($0) ? $0 : "-" })
    local = local.trimmingCharacters(in: CharacterSet(charactersIn: ".-"))
    return "\(local.isEmpty ? "bosun" : String(local.prefix(WindowName.maxLength)))@bosun.invalid"
  }

  /// Siri's contact vocabulary for the experiment: "bosun", "orchestrator" and the
  /// windows, de-duplicated ignoring case, in that order.
  static func vocabulary(windows: [String]) -> [String] {
    var seen = Set<String>()
    return (["bosun", "orchestrator"] + windows).filter {
      !$0.isEmpty && seen.insert($0.lowercased()).inserted
    }
  }
}

/// How a window is named on screen and aloud: "<Deployment> <window>", e.g. "Home
/// orchestrator" or "Work api server". No "bosun" (the app's name and icon say that) and
/// no "·" (Siri read "bosun · bosun" as "bosun dot bosun"). The unset deployment
/// (`default`) names the window alone. Conversation ids are unchanged.
enum SpokenName {
  /// A window or deployment id as words: dashes and underscores become spaces.
  static func words(_ id: String) -> String {
    id.replacingOccurrences(of: "-", with: " ").replacingOccurrences(of: "_", with: " ")
      .split(whereSeparator: \.isWhitespace).joined(separator: " ")
  }

  /// The deployment as words, the first letter capitalised: "home" -> "Home".
  static func deployment(_ deploymentName: String) -> String {
    let readable = words(deploymentName)
    return readable.prefix(1).uppercased() + readable.dropFirst()
  }

  static func sender(window: String, deployment deploymentName: String) -> String {
    let windowWords = words(window).isEmpty ? "bosun" : words(window)
    return deploymentName == Deployment.fallback
      ? windowWords : "\(deployment(deploymentName)) \(windowWords)"
  }
}

/// Which ask a Siri message is for, when Siri names a recipient it made from speech
/// ("Send a message using bosun saying option two": recipients=["bosun"], no
/// customIdentifier, no conversation). Build 8 then filed the answer as `conv:none`.
enum RecipientMatch {
  /// Lowercase letters and digits only.
  static func normalize(_ text: String) -> String {
    String(
      text.lowercased().unicodeScalars.filter { CharacterSet.alphanumerics.contains($0) }.map(Character.init))
  }

  /// A spoken name against a window's name, loosely: equal, one a prefix of the other
  /// (Siri heard "Orchestra" for "orchestrator"), or at most two edits apart, for names
  /// of four characters or more.
  static func matches(_ spoken: String, window: String) -> Bool {
    let normalizedSpoken = normalize(spoken)
    let normalizedWindow = normalize(window)
    guard !normalizedSpoken.isEmpty, !normalizedWindow.isEmpty else { return false }
    if normalizedSpoken == normalizedWindow { return true }
    guard min(normalizedSpoken.count, normalizedWindow.count) >= 4 else { return false }
    return normalizedWindow.hasPrefix(normalizedSpoken) || normalizedSpoken.hasPrefix(normalizedWindow)
      || editDistance(normalizedSpoken, normalizedWindow) <= 2
  }

  /// The ask for `names` among `asks`: a window named (the whole name or one of its
  /// words) gives that window's latest ask; "bosun", or nothing that matches, the latest
  /// ask of any window. `how` says which: window:<name>, bosun, latest or none.
  static func pick(names: [String], asks: [Ask]) -> (ask: Ask?, how: String) {
    let latest = asks.max { $0.sentAt < $1.sentAt }
    var saidBosun = false
    for name in names {
      let words = name.split { !$0.isLetter && !$0.isNumber }.map(String.init)
      for candidate in [name] + words where normalize(candidate) != "bosun" {
        let hits = asks.filter { matches(candidate, window: $0.window) }
        if let best = hits.max(by: { $0.sentAt < $1.sentAt }) { return (best, "window:\(best.window)") }
      }
      if normalize(name) == "bosun" || words.contains(where: { normalize($0) == "bosun" }) {
        saidBosun = true
      }
    }
    guard let latest else { return (nil, "none") }
    return (latest, saidBosun ? "bosun" : "latest")
  }

  static func editDistance(_ first: String, _ second: String) -> Int {
    let left = Array(first)
    let right = Array(second)
    var row = Array(0...right.count)
    for leftIndex in 1...max(left.count, 1) where !left.isEmpty {
      var previous = row[0]
      row[0] = leftIndex
      for rightIndex in stride(from: 1, through: right.count, by: 1) {
        let current = row[rightIndex]
        row[rightIndex] = min(
          row[rightIndex] + 1, row[rightIndex - 1] + 1,
          previous + (left[leftIndex - 1] == right[rightIndex - 1] ? 0 : 1))
        previous = current
      }
    }
    return left.isEmpty ? right.count : row[right.count]
  }
}

/// A choice ask's options (build 10): 2-6 short labels, and optionally the one bosun's
/// agent recommends (1-based, as people count them: "option 2").
enum Choice {
  static let minOptions = 2
  static let maxOptions = 6
  static let labelLimit = 40

  /// A label as `meta` carries it: no separator, trimmed, at most 40 characters.
  static func clean(_ label: String) -> String {
    String(
      label.replacingOccurrences(of: "|", with: "/").trimmingCharacters(in: .whitespacesAndNewlines)
        .prefix(labelLimit))
  }

  /// The options kept: cleaned, empty ones dropped, at most six; fewer than two is no
  /// choice at all (an approval).
  static func options(_ raw: [String]) -> [String] {
    let kept = Array(raw.map(clean).filter { !$0.isEmpty }.prefix(maxOptions))
    return kept.count >= minOptions ? kept : []
  }

  /// The recommendation, if it names one of `options`.
  static func recommended(_ index: Int?, options: [String]) -> Int? {
    guard let index, options.indices.contains(index - 1) else { return nil }
    return index
  }

  static func label(_ index: Int?, options: [String]) -> String? {
    recommended(index, options: options).map { options[$0 - 1] }
  }

  /// The notification category for a choice ask (nil: not a choice).
  static func category(options: [String], recommended: Int?) -> String? {
    guard !options.isEmpty else { return nil }
    return label(recommended, options: options) == nil
      ? AskCategory.choiceNoRecommendation : AskCategory.choice
  }

  /// The notification's body: the ask's, then "Recommended: <label>" when there is one.
  static func body(_ body: String, options: [String], recommended: Int?) -> String {
    guard let label = label(recommended, options: options) else { return body }
    let line = "Recommended: \(label)"
    return body.isEmpty ? line : "\(body)\n\(line)"
  }
}

/// What a push can carry: CloudKit includes at most three `desiredKeys`, so variant,
/// window, category, deployment, the donation variant and a choice's options travel packed
/// in one string field, `meta`. Versions, each still parsed:
///   v1  variant|window|category                      (build 4)
///   v2  ...|deployment                               (build 5)
///   v3  ...|deployment|donation                      (build 9, only when the donation is not v1)
///   v4  ...|deployment|donation|recommended|option…  (build 10, only for a choice ask: 2-6 options;
///                                                     recommended is a 1-based index or empty)
/// The oldest version that can say it is written, so older builds keep reading every ask
/// that uses nothing newer.
struct AskMeta: Equatable, Sendable {
  var variant: Variant
  var window: String
  var category: String
  var deployment: String
  var donation: DonationVariant
  var options: [String]
  var recommended: Int?

  var packed: String {
    let opts = Choice.options(options)
    var parts = [
      opts.isEmpty ? (donation == .v1 ? "v2" : "v3") : "v4", variant.rawValue, WindowName.clean(window),
      category, Deployment.clean(deployment),
    ]
    if !opts.isEmpty {
      parts.append(donation.rawValue)
      parts.append(Choice.recommended(recommended, options: opts).map(String.init) ?? "")
      parts += opts
    } else if donation != .v1 {
      parts.append(donation.rawValue)
    }
    return parts.joined(separator: "|")
  }

  init(
    variant: Variant, window: String, category: String, deployment: String = Deployment.fallback,
    donation: DonationVariant = .v1, options: [String] = [], recommended: Int? = nil
  ) {
    self.variant = variant
    self.window = window
    self.category = category
    self.deployment = deployment
    self.donation = donation
    self.options = Choice.options(options)
    self.recommended = Choice.recommended(recommended, options: self.options)
  }

  init?(packed: String?) {
    guard let packed else { return nil }
    let parts = packed.split(separator: "|", omittingEmptySubsequences: false).map(String.init)
    donation = .v1
    options = []
    recommended = nil
    switch (parts.first, parts.count) {
    case ("v1", 4): deployment = Deployment.fallback
    case ("v2", 5): deployment = Deployment.clean(parts[4])
    case ("v3", 6):
      deployment = Deployment.clean(parts[4])
      donation = DonationVariant(lenient: parts[5])
    case ("v4", 7 + Choice.minOptions...7 + Choice.maxOptions):
      deployment = Deployment.clean(parts[4])
      donation = DonationVariant(lenient: parts[5])
      options = Choice.options(Array(parts[7...]))
      recommended = Choice.recommended(Int(parts[6]), options: options)
    default: return nil
    }
    variant = Variant(lenient: parts[1])
    window = parts[2].isEmpty ? "bosun" : WindowName.clean(parts[2])
    category = AskCategory.lenient(parts[3])
  }
}

struct Ask: Codable, Equatable, Sendable {
  var askId: String
  var title: String
  var body: String
  var variant: Variant
  var window: String
  var category: String
  var sentAt: Date
  var deployment: String = Deployment.fallback
  /// How a communication notification donates it (build 9's Siri Reply experiment).
  var donation: DonationVariant = .v1
  /// A choice ask's options (build 10); empty for an approval.
  var options: [String] = []
  /// The recommended option, 1-based, if bosun's agent picked one.
  var recommended: Int?

  var meta: AskMeta {
    AskMeta(
      variant: variant, window: window, category: category, deployment: deployment, donation: donation,
      options: options, recommended: recommended)
  }

  var isChoice: Bool { !options.isEmpty }
  var recommendedLabel: String? { Choice.label(recommended, options: options) }

  static func newId(now: Date = Date()) -> String {
    let stamp = Int(now.timeIntervalSince1970)
    let tail = UUID().uuidString.prefix(6).lowercased()
    return "ask-\(stamp)-\(tail)"
  }
}

struct Answer: Codable, Equatable, Sendable {
  var id: String
  var askId: String
  var text: String
  var via: String
  var at: Date
  var locked: Bool
  var source: String
  /// The deployment the answered Ask came from: the Mac that should act on it.
  var deployment: String = Deployment.fallback
}

struct Event: Codable, Equatable, Sendable {
  var id: String
  var name: String
  var detail: String
  var at: Date
  var source: String
  var locked: Bool
}

/// A record the phone owes CloudKit: what the outbox keeps on disk until a save lands.
enum Outgoing: Codable, Equatable, Sendable {
  case answer(Answer)
  case event(Event)

  var recordName: String {
    switch self {
    case .answer(let answer): return answer.id
    case .event(let event): return event.id
    }
  }
}

// MARK: - CKRecord

enum RecordCodec {
  /// `zone` nil: the default zone (the query subscription's); else e.g. `AsksZone.id`.
  static func record(_ ask: Ask, zone: CKRecordZone.ID? = nil) -> CKRecord {
    let id = zone.map { CKRecord.ID(recordName: ask.askId, zoneID: $0) } ?? CKRecord.ID(recordName: ask.askId)
    let ckRecord = CKRecord(recordType: RecordType.ask, recordID: id)
    ckRecord["askId"] = ask.askId
    ckRecord["title"] = ask.title
    ckRecord["body"] = ask.body
    ckRecord["variant"] = ask.variant.rawValue
    ckRecord["window"] = ask.window
    ckRecord["category"] = ask.category
    ckRecord["meta"] = ask.meta.packed
    ckRecord["sentAt"] = ask.sentAt
    return ckRecord
  }

  static func record(_ answer: Answer) -> CKRecord {
    let ckRecord = CKRecord(recordType: RecordType.answer, recordID: CKRecord.ID(recordName: answer.id))
    ckRecord["askId"] = answer.askId
    ckRecord["text"] = answer.text
    ckRecord["via"] = answer.via
    ckRecord["at"] = answer.at
    ckRecord["locked"] = Int64(answer.locked ? 1 : 0)
    ckRecord["source"] = answer.source
    ckRecord["deployment"] = answer.deployment
    return ckRecord
  }

  /// The same Answer without the field build 5 added, for a Production schema that does
  /// not have it yet (CloudKit refuses a record with an unknown field there).
  static func legacyRecord(_ answer: Answer) -> CKRecord {
    let ckRecord = record(answer)
    ckRecord["deployment"] = nil
    return ckRecord
  }

  static func record(_ event: Event) -> CKRecord {
    let ckRecord = CKRecord(recordType: RecordType.event, recordID: CKRecord.ID(recordName: event.id))
    ckRecord["name"] = event.name
    ckRecord["detail"] = event.detail
    ckRecord["at"] = event.at
    ckRecord["source"] = event.source
    ckRecord["locked"] = Int64(event.locked ? 1 : 0)
    return ckRecord
  }

  static func record(_ outgoing: Outgoing) -> CKRecord {
    switch outgoing {
    case .answer(let answer): return record(answer)
    case .event(let event): return record(event)
    }
  }

  static func ask(_ record: CKRecord) -> Ask? {
    guard record.recordType == RecordType.ask else { return nil }
    let meta = AskMeta(packed: record["meta"] as? String)
    return Ask(
      askId: (record["askId"] as? String) ?? record.recordID.recordName,
      title: (record["title"] as? String) ?? "",
      body: (record["body"] as? String) ?? "",
      variant: Variant(lenient: (record["variant"] as? String) ?? meta?.variant.rawValue),
      window: (record["window"] as? String) ?? meta?.window ?? "bosun",
      category: AskCategory.lenient((record["category"] as? String) ?? meta?.category),
      sentAt: (record["sentAt"] as? Date) ?? record.creationDate ?? Date(timeIntervalSince1970: 0),
      deployment: meta?.deployment ?? Deployment.fallback,
      donation: meta?.donation ?? .v1,
      options: meta?.options ?? [],
      recommended: meta?.recommended
    )
  }

  static func answer(_ record: CKRecord) -> Answer? {
    guard record.recordType == RecordType.answer else { return nil }
    return Answer(
      id: record.recordID.recordName,
      askId: (record["askId"] as? String) ?? "",
      text: (record["text"] as? String) ?? "",
      via: (record["via"] as? String) ?? "",
      at: (record["at"] as? Date) ?? record.creationDate ?? Date(timeIntervalSince1970: 0),
      locked: lockedFlag(record["locked"]),
      source: (record["source"] as? String) ?? "",
      deployment: Deployment.clean(record["deployment"] as? String)
    )
  }

  static func event(_ record: CKRecord) -> Event? {
    guard record.recordType == RecordType.event else { return nil }
    return Event(
      id: record.recordID.recordName,
      name: (record["name"] as? String) ?? "",
      detail: (record["detail"] as? String) ?? "",
      at: (record["at"] as? Date) ?? record.creationDate ?? Date(timeIntervalSince1970: 0),
      source: (record["source"] as? String) ?? "",
      locked: lockedFlag(record["locked"])
    )
  }

  // The Mac and Command records live in the default zone: they cause no push.

  static func record(_ mac: MacRecord) -> CKRecord {
    let ckRecord = CKRecord(
      recordType: RecordType.mac, recordID: CKRecord.ID(recordName: MacRecord.recordName(mac.deployment)))
    ckRecord["deployment"] = mac.deployment
    ckRecord["reportedAt"] = mac.reportedAt
    ckRecord["status"] = mac.status.json
    return ckRecord
  }

  static func macRecord(_ record: CKRecord) -> MacRecord? {
    guard record.recordType == RecordType.mac, let deployment = record["deployment"] as? String,
      let reportedAt = record["reportedAt"] as? Date
    else { return nil }
    return MacRecord(
      deployment: deployment, reportedAt: reportedAt,
      status: MacStatus.decode((record["status"] as? String) ?? ""))
  }

  static func record(_ command: Command) -> CKRecord {
    let ckRecord = CKRecord(
      recordType: RecordType.command, recordID: CKRecord.ID(recordName: Command.recordName(command.commandId))
    )
    ckRecord["commandId"] = command.commandId
    ckRecord["deployment"] = command.deployment
    ckRecord["action"] = command.action.rawValue
    ckRecord["args"] = command.argsJSON
    ckRecord["requestedAt"] = command.requestedAt
    ckRecord["state"] = command.state.rawValue
    ckRecord["result"] = command.result
    ckRecord["finishedAt"] = command.finishedAt
    return ckRecord
  }

  /// nil when the action or state is not a known value or a required field is missing.
  static func command(_ record: CKRecord) -> Command? {
    guard record.recordType == RecordType.command,
      let commandId = record["commandId"] as? String, let deployment = record["deployment"] as? String,
      let action = (record["action"] as? String).flatMap(CommandAction.init(rawValue:)),
      let args = (record["args"] as? String).flatMap(Command.decodeArgs),
      let requestedAt = record["requestedAt"] as? Date,
      let state = (record["state"] as? String).flatMap(CommandState.init(rawValue:))
    else { return nil }
    return Command(
      commandId: commandId, deployment: deployment, action: action, args: args,
      requestedAt: requestedAt, state: state, result: (record["result"] as? String) ?? "",
      finishedAt: record["finishedAt"] as? Date)
  }

  private static func lockedFlag(_ value: Any?) -> Bool {
    if let number = value as? NSNumber { return number.int64Value != 0 }
    if let integer = value as? Int64 { return integer != 0 }
    return false
  }
}

// MARK: - Push payload fields

/// What the Notification Service Extension can recover from a CloudKit push.
struct PushedAsk: Equatable, Sendable {
  var askId: String?
  var meta: AskMeta?
  var sentAt: Date?
  /// Field names the extension expected and did not find.
  var missing: [String]
}

enum PushCodec {
  /// `fields` is `CKQueryNotification.recordFields`; `recordName` its `recordID`.
  static func parse(fields: [String: Any]?, recordName: String?) -> PushedAsk {
    let fields = fields ?? [:]
    let meta = AskMeta(packed: fields["meta"] as? String)
    let sentAt = lenientDate(fields["sentAt"])
    var missing: [String] = []
    if recordName == nil { missing.append("recordID") }
    if meta == nil { missing.append("meta") }
    if sentAt == nil { missing.append("sentAt") }
    return PushedAsk(askId: recordName, meta: meta, sentAt: sentAt, missing: missing)
  }

  /// A date as a push payload may carry it: NSDate, a bare number, or an ISO 8601 string.
  /// A number is seconds since the Apple reference date (2001-01-01), as
  /// CKQueryNotification.recordFields delivers a Date field: read as Unix seconds, the
  /// device reported latencyMs=978307201299 for a 1.3 s push.
  static func lenientDate(_ value: Any?) -> Date? {
    switch value {
    case let date as Date:
      return date
    case let number as NSNumber:
      return Date(timeIntervalSinceReferenceDate: number.doubleValue)
    case let string as String:
      return ISO.parse(string)
    default:
      return nil
    }
  }

  static func latencyMs(sentAt: Date, now: Date) -> Int {
    Int((now.timeIntervalSince(sentAt) * 1000).rounded())
  }
}

// MARK: - ISO 8601 and the JSON-lines log

enum ISO {
  static func format(_ date: Date) -> String {
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    return formatter.string(from: date)
  }

  static func parse(_ text: String) -> Date? {
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    if let date = formatter.date(from: text) { return date }
    formatter.formatOptions = [.withInternetDateTime]
    return formatter.date(from: text)
  }
}

/// One line of the App Group log: an Event or an Answer, as the process wrote it.
struct LogLine: Codable, Equatable, Sendable {
  var kind: String  // "event" or "answer"
  var at: Date
  var source: String
  var locked: Bool
  var name: String  // the event's name, or "answer"
  var detail: String
  var askId: String?
  var text: String?
  var via: String?
  var deployment: String?

  init(event: Event) {
    kind = "event"
    at = event.at
    source = event.source
    locked = event.locked
    name = event.name
    detail = event.detail
  }

  init(answer: Answer) {
    kind = "answer"
    at = answer.at
    source = answer.source
    locked = answer.locked
    name = "answer"
    detail = "via=\(answer.via)"
    askId = answer.askId
    text = answer.text
    via = answer.via
    deployment = answer.deployment
  }
}

enum JSONLines {
  static func encoder() -> JSONEncoder {
    let jsonEncoder = JSONEncoder()
    jsonEncoder.dateEncodingStrategy = .custom { date, enc in
      var container = enc.singleValueContainer()
      try container.encode(ISO.format(date))
    }
    jsonEncoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
    return jsonEncoder
  }

  static func decoder() -> JSONDecoder {
    let jsonDecoder = JSONDecoder()
    jsonDecoder.dateDecodingStrategy = .custom { dec in
      let container = try dec.singleValueContainer()
      let text = try container.decode(String.self)
      guard let date = ISO.parse(text) else {
        throw DecodingError.dataCorruptedError(in: container, debugDescription: "not ISO 8601: \(text)")
      }
      return date
    }
    return jsonDecoder
  }

  static func line<T: Encodable>(_ value: T) throws -> String {
    let data = try encoder().encode(value)
    guard let text = String(data: data, encoding: .utf8) else {
      throw EncodingError.invalidValue(
        value, EncodingError.Context(codingPath: [], debugDescription: "not UTF-8"))
    }
    return text
  }

  /// Decodes every line that parses; a torn or foreign line is skipped, not fatal.
  static func decodeAll<T: Decodable>(_ type: T.Type, from text: String) -> [T] {
    let jsonDecoder = decoder()
    return text.split(whereSeparator: \.isNewline).compactMap { line in
      try? jsonDecoder.decode(T.self, from: Data(line.utf8))
    }
  }
}

// MARK: - Config

/// Identifiers from the bundle's Info.plist, which reads them from Config/Base.xcconfig.
enum BosunConfig {
  /// True only in a DEBUG build launched with `-bosunDemo` (see `AppMode`): no container, so no CloudKit call.
  static let demo: Bool = {
    #if DEBUG
      return ProcessInfo.processInfo.arguments.contains("-bosunDemo")
    #else
      return false
    #endif
  }()

  static var containerID: String {
    if demo { return "" }
    return (Bundle.main.object(forInfoDictionaryKey: "BosunContainerID") as? String) ?? ""
  }

  static var appGroup: String {
    (Bundle.main.object(forInfoDictionaryKey: "BosunAppGroup") as? String) ?? ""
  }

  static let subscriptionID = SubscriptionIDs.query
}

// MARK: - Decoding records written before build 5 (no deployment)

extension Ask {
  private enum CodingKeys: String, CodingKey {
    case askId, title, body, variant, window, category, sentAt, deployment, donation, options, recommended
  }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    askId = try container.decode(String.self, forKey: .askId)
    title = try container.decode(String.self, forKey: .title)
    body = try container.decode(String.self, forKey: .body)
    variant = try container.decode(Variant.self, forKey: .variant)
    window = try container.decode(String.self, forKey: .window)
    category = try container.decode(String.self, forKey: .category)
    sentAt = try container.decode(Date.self, forKey: .sentAt)
    deployment = try container.decodeIfPresent(String.self, forKey: .deployment) ?? Deployment.fallback
    donation = DonationVariant(lenient: try container.decodeIfPresent(String.self, forKey: .donation))
    options = try container.decodeIfPresent([String].self, forKey: .options) ?? []
    recommended = try container.decodeIfPresent(Int.self, forKey: .recommended)
  }
}

extension Answer {
  private enum CodingKeys: String, CodingKey {
    case id, askId, text, via, at, locked, source, deployment
  }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    id = try container.decode(String.self, forKey: .id)
    askId = try container.decode(String.self, forKey: .askId)
    text = try container.decode(String.self, forKey: .text)
    via = try container.decode(String.self, forKey: .via)
    at = try container.decode(Date.self, forKey: .at)
    locked = try container.decode(Bool.self, forKey: .locked)
    source = try container.decode(String.self, forKey: .source)
    deployment = try container.decodeIfPresent(String.self, forKey: .deployment) ?? Deployment.fallback
  }
}
