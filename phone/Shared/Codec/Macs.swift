// What a Mac reports about bosun: one `Mac` record per Mac name, in the default zone of
// the private database. The status is a JSON string the phone reads leniently, field by field
// and element by element, so a newer or older Mac, or one bad value, never blanks the rest.
import Foundation

/// The schedule's four values. An empty string, or nil, is a value the Mac did not report (or reported
/// in a form this build cannot read): shown as "—", its control disabled.
struct Schedule: Codable, Equatable, Sendable {
  var days: String
  var start: String
  var awakeUntil: String
  var startAtLogin: Bool?

  private enum CodingKeys: String, CodingKey { case days, start, awakeUntil, startAtLogin }

  init(days: String, start: String, awakeUntil: String, startAtLogin: Bool?) {
    self.days = days
    self.start = start
    self.awakeUntil = awakeUntil
    self.startAtLogin = startAtLogin
  }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    days = container.lenient(String.self, .days) ?? ""
    start = container.lenient(String.self, .start) ?? ""
    awakeUntil = container.lenient(String.self, .awakeUntil) ?? ""
    startAtLogin = container.lenient(Bool.self, .startAtLogin)
  }
}

struct AgentStatus: Codable, Equatable, Sendable {
  var agent: String
  var version: String
  var windows: Int
  var outdated: Int

  private enum CodingKeys: String, CodingKey { case agent, version, windows, outdated }

  init(agent: String, version: String, windows: Int, outdated: Int) {
    self.agent = agent
    self.version = version
    self.windows = windows
    self.outdated = outdated
  }

  /// Without a readable name the entry is dropped (the list keeps the others); any other bad field
  /// reads as unreported: an empty version, no windows.
  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    agent = try container.decode(String.self, forKey: .agent)
    version = container.lenient(String.self, .version) ?? ""
    windows = container.lenient(Int.self, .windows) ?? 0
    outdated = container.lenient(Int.self, .outdated) ?? 0
  }
}

struct WindowActivity: Codable, Equatable, Sendable {
  /// bosun's `phone_report.DOING_MAX`: the Working row clamps it to two lines; this only bounds it.
  static let maxDoingLength = 120

  /// What a window is doing. An unknown string reads `.idle`.
  enum State: String, Codable, Sendable {
    case working, waiting, idle
    /// Its agent ended and left the window a shell; `doing` says when and how.
    case exited

    init(from decoder: Decoder) throws {
      let raw = try decoder.singleValueContainer().decode(String.self)
      self = State(rawValue: raw) ?? .idle
    }
  }

  var window: String
  var state: State
  var doing: String?
  var since: Date

  private enum CodingKeys: String, CodingKey { case window, state, doing, since }

  init(window: String, state: State, doing: String?, since: Date) {
    self.window = window
    self.state = state
    self.doing = doing
    self.since = since
  }

  /// Without a readable `window` or `since` the entry is dropped (the list keeps the others).
  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    window = WindowName.clean(try container.decode(String.self, forKey: .window))
    since = try container.decode(Date.self, forKey: .since)
    state = container.lenient(State.self, .state) ?? .idle
    doing = WindowActivity.cleanDoing(container.lenient(String.self, .doing))
  }

  /// Trimmed; blank is nil; over `maxDoingLength`, bosun's own cut (`phone_report.doing_line`): at the last word
  /// boundary that leaves room for "…", trailing punctuation dropped, then "…"; inside a word only when one word
  /// is longer than that.
  static func cleanDoing(_ raw: String?) -> String? {
    let text = (raw ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    guard !text.isEmpty else { return nil }
    guard text.count > maxDoingLength else { return text }
    let head = text.prefix(maxDoingLength)
    let words = head.lastIndex(of: " ").map { head[..<$0] } ?? head.dropLast()
    let punctuation: Set<Character> = [" ", ",", ";", ":", ".", "-", "\u{2013}", "\u{2014}"]
    var kept = Substring(words)
    while let last = kept.last, punctuation.contains(last) { kept = kept.dropLast() }
    return kept + "…"
  }
}

struct MacStatus: Codable, Equatable, Sendable {
  static let currentVersion = 1

  var version: Int = MacStatus.currentVersion
  var bosunVersion: String?
  /// The name the owner gave this Mac (bosun's display name); nil when it has none. Blank counts as none.
  var name: String?
  var updateAvailable: String?
  var running: Bool?
  var since: Date?
  var schedule: Schedule?
  var wakeNeedsPassword: Bool?
  var windows: [String] = []
  var agents: [AgentStatus] = []
  /// Request ids this Mac closed in the last 24 hours.
  var closed: [String] = []
  /// What each window is doing, as the Mac last saw it.
  var activity: [WindowActivity] = []
  /// Phone answers the relay ran that typed nothing, or may not have, by request id: gone, refused, nothingTyped
  /// or unknown; or late, one that came after the Mac had closed its request and was never run
  /// (`RelayAsks.missed`). Written by the relay, never by bosun.
  var missed: [String: String] = [:]
  /// 1 when this bosun takes `compose` (docs/design/phone-relay.md, "Compose on the phone"), 2 with photos
  /// (docs/design/phone-composer.md, "Photos"); nil from an older one.
  var compose: Int?
  /// The project names a compose may hint at, sorted.
  var projects: [String] = []
  /// The items composed on the phone, open or closed in the last 24 hours, newest first.
  var items: [ComposedItem] = []
  /// The command actions this Mac's relay knows (written by the relay, never by bosun); empty from an older relay.
  var actions: [String] = []
  /// 1 when this Mac's relay fetches a compose's photos (written by the relay, never by bosun); nil from an older one.
  var composePhotos: Int?
  /// What settled each proposal or decision that left the report in the last day (`SettledAsk`); empty from an
  /// older bosun.
  var settled: [SettledAsk] = []

  /// Whether the phone may offer compose to this Mac: its bosun takes it and its relay knows the action.
  var takesCompose: Bool { (compose ?? 0) >= 1 && actions.contains(CommandAction.compose.rawValue) }

  /// Whether the phone may send photos with a compose to this Mac: its bosun keeps them (compose 2) and its relay
  /// fetches them. An older one would refuse the command (its `photos` marker), never file it without them.
  var takesPhotos: Bool { takesCompose && (compose ?? 0) >= 2 && (composePhotos ?? 0) >= 1 }

  /// Never throws: unknown keys are ignored, and a missing or malformed field (at any depth) reads as
  /// unreported while the rest is kept; only JSON that is not an object gives an empty status. Dates are
  /// ISO 8601 with an offset, with or without fractional seconds (Python's `isoformat()` writes six digits).
  static func decode(_ json: String) -> MacStatus {
    let jsonDecoder = JSONDecoder()
    jsonDecoder.dateDecodingStrategy = .custom { dec in
      let container = try dec.singleValueContainer()
      let text = try container.decode(String.self)
      guard let date = ISO.parse(text) else {
        throw DecodingError.dataCorruptedError(
          in: container, debugDescription: "not ISO 8601 with an offset: \(text)")
      }
      return date
    }
    return (try? jsonDecoder.decode(MacStatus.self, from: Data(json.utf8))) ?? MacStatus()
  }

  /// The JSON the record carries: ISO 8601 dates, sorted keys.
  var json: String {
    let jsonEncoder = JSONEncoder()
    jsonEncoder.dateEncodingStrategy = .iso8601
    jsonEncoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
    return (try? jsonEncoder.encode(self)).flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
  }

  private enum CodingKeys: String, CodingKey {
    case version, bosunVersion, name, updateAvailable, running, since, schedule, wakeNeedsPassword, windows,
      agents,
      closed, activity, missed, compose, projects, items, actions, composePhotos, settled
  }

  init() {}

  init(
    version: Int = MacStatus.currentVersion, bosunVersion: String? = nil, name: String? = nil,
    updateAvailable: String? = nil,
    running: Bool? = nil, since: Date? = nil, schedule: Schedule? = nil, wakeNeedsPassword: Bool? = nil,
    windows: [String] = [], agents: [AgentStatus] = [], closed: [String] = [],
    activity: [WindowActivity] = [], missed: [String: String] = [:], settled: [SettledAsk] = []
  ) {
    self.version = version
    self.bosunVersion = bosunVersion
    self.name = name
    self.updateAvailable = updateAvailable
    self.running = running
    self.since = since
    self.schedule = schedule
    self.wakeNeedsPassword = wakeNeedsPassword
    self.windows = windows
    self.agents = agents
    self.closed = closed
    self.activity = activity
    self.missed = missed
    self.settled = settled
  }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    version = container.lenient(Int.self, .version) ?? MacStatus.currentVersion
    bosunVersion = container.lenient(String.self, .bosunVersion)
    name = MacTitle.named(container.lenient(String.self, .name))
    updateAvailable = container.lenient(String.self, .updateAvailable)
    running = container.lenient(Bool.self, .running)
    since = container.lenient(Date.self, .since)
    schedule = container.lenient(Schedule.self, .schedule)
    wakeNeedsPassword = container.lenient(Bool.self, .wakeNeedsPassword)
    windows = container.lenientArray(String.self, .windows)
    agents = container.lenientArray(AgentStatus.self, .agents)
    closed = container.lenientArray(String.self, .closed)
    activity = container.lenientArray(WindowActivity.self, .activity)
    missed = container.lenient([String: String].self, .missed) ?? [:]
    compose = container.lenient(Int.self, .compose)
    projects = container.lenientArray(String.self, .projects)
    items = container.lenientArray(ComposedItem.self, .items)
    actions = container.lenientArray(String.self, .actions)
    composePhotos = container.lenient(Int.self, .composePhotos)
    settled = container.lenientArray(SettledAsk.self, .settled)
  }
}

extension KeyedDecodingContainer {
  /// The field, or nil when it is missing or does not decode as `T`.
  func lenient<T: Decodable>(_ type: T.Type, _ key: Key) -> T? {
    (try? decodeIfPresent(T.self, forKey: key)) ?? nil
  }

  /// The array's elements that decode as `T`, in order; a malformed element is skipped, and a field that
  /// is missing or not an array reads as empty.
  func lenientArray<T: Decodable>(_ type: T.Type, _ key: Key) -> [T] {
    guard var container = try? nestedUnkeyedContainer(forKey: key) else { return [] }
    var out: [T] = []
    while !container.isAtEnd {
      let before = container.currentIndex
      if let value = try? container.decode(T.self) {
        out.append(value)
      } else if (try? container.decodeNil()) != true {
        _ = try? container.decode(SkippedElement.self)
      }
      // Never loop on an element that cannot be passed over.
      if container.currentIndex == before { break }
    }
    return out
  }
}

/// Decodes from anything, to step over an element that did not decode.
private struct SkippedElement: Decodable {
  init(from decoder: Decoder) throws {}
}

struct MacRecord: Equatable, Sendable {
  var deployment: String
  var reportedAt: Date
  var status: MacStatus

  static func recordName(_ deployment: String) -> String { "mac-\(deployment)" }
}
