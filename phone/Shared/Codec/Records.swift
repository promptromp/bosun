// The records the Mac and the phone exchange through the private CloudKit database. How they
// are written to and read from CKRecord, a push payload's fields and the App Group's JSON-lines
// log is in RecordCodec.swift, PushCodec.swift and JSONLines.swift. Compiled into every target
// and into `swift test`.
import Foundation

enum RecordType {
  static let ask = "Ask"
  static let answer = "Answer"
  static let event = "Event"
  static let mac = "Mac"
  static let command = "Command"
  /// One per Mac (`closes-<id>`), in the default zone: what it closed (Closes.swift).
  static let closes = "Closes"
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

  /// How a request of `category` is presented: a communication notification offers Siri's Reply, which an
  /// at-the-Mac request must never get, so it is an ordinary one.
  func presented(category: String) -> Variant {
    self == .communication && category == AskCategory.atMac ? .active : self
  }
}

enum AskCategory {
  static let decide = "ASK_DECIDE"
  static let decideAuth = "ASK_DECIDE_AUTH"
  /// A choice ask with a recommended option: Use recommended, Choose…, Answer by voice.
  static let choice = "ASK_CHOICE"
  /// A choice ask without one: Choose…, Answer by voice.
  static let choiceNoRecommendation = "ASK_CHOICE_NOREC"
  /// A prompt only the Mac can answer (a bosun `dialog`): no actions, the phone only says to go there.
  static let atMac = "ASK_AT_MAC"
  static let all = [decide, decideAuth, choice, choiceNoRecommendation, atMac]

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
  /// What answering sets off, one or two sentences the Mac wrote (a field of its own, never in `meta`); "" if none.
  var effect: String = ""
  /// A proposal's line under the title, what it is about (`Subtitle`); "" for every other request.
  var subtitle: String = ""
  /// A long Bash command bosun sent whole (`CommandAsk`), up to 10,000 characters; "" for every other request.
  var command: String = ""
  /// Set only by `WaitingRule` on a request back in Waiting because a phone answer to it never reached its window:
  /// the relay's word for why (`AnswerMiss`). Never stored or sent: it is worked out again from the Macs' reports.
  var missed: String?
  /// Set only by `WaitingRule` on a request this phone answered while the answer is still in the outbox, not yet saved
  /// to iCloud, so its Mac has not had it: the answer's words (`AnswerUnsent`). Never stored or sent: it is worked out
  /// again from the outbox.
  var unsent: String?
  /// Set with `unsent`: a Send now under way, or why the last save failed (`UnsentTry`). Never stored or sent.
  var unsentTry: UnsentTry?

  var meta: AskMeta {
    AskMeta(
      variant: variant, window: window, category: category, deployment: deployment, donation: donation,
      options: options, recommended: recommended)
  }

  var isChoice: Bool { !options.isEmpty }
  /// An orchestrator proposal, known by its id (`Proposal`).
  var isProposal: Bool { Proposal.isProposal(askId) }
  /// bosun only tells me something, known by its id (`Notice`). It `needsMac` too, by its category, so nothing answers
  /// it; the screens and Siri ask this first, for their words.
  var isNotice: Bool { Notice.isNotice(askId) }
  var recommendedLabel: String? { Choice.label(recommended, options: options) }
  /// The agent's own dialog, or a request whose phone answer missed (the relay types no other answer to it): only
  /// the Mac can answer it, so no screen, intent or notification offers an answer.
  var needsMac: Bool { category == AskCategory.atMac || missed != nil }
  /// A long command the request's own view shows whole and answers behind Face ID (`CommandAsk`); everywhere else
  /// it needs the Mac, like any request at the Mac.
  var isCommand: Bool { category == AskCategory.atMac && missed == nil && !command.isEmpty }
  /// Whether anything here may answer it: not a request only the Mac answers, and not one this phone answered whose
  /// answer waits to be sent (a second answer would race the first).
  var takesAnswer: Bool { !needsMac && unsent == nil }

  static func newId(now: Date = Date()) -> String {
    let stamp = Int(now.timeIntervalSince1970)
    let tail = UUID().uuidString.prefix(6).lowercased()
    return "ask-\(stamp)-\(tail)"
  }
}

/// The `effect` of a request: what answering it sets off.
enum Effect {
  static let maxLength = 300

  /// Trimmed; nil or blank reads as ""; over `maxLength` characters, the first 299 and "…".
  static func clean(_ raw: String?) -> String {
    let text = (raw ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    guard text.count > maxLength else { return text }
    return String(text.prefix(maxLength - 1)) + "…"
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

// MARK: - Decoding records written before build 5 (no deployment)

extension Ask {
  private enum CodingKeys: String, CodingKey {
    case askId, title, body, variant, window, category, sentAt, deployment, donation, options, recommended
    case effect, command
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
    effect = Effect.clean(try container.decodeIfPresent(String.self, forKey: .effect))
    command = try container.decodeIfPresent(String.self, forKey: .command) ?? ""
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
