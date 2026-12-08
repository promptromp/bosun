// The items composed on the phone, as a Mac's status lists them (`items`, docs/design/phone-relay.md, "Compose on the
// phone"): open, or closed in the last 24 hours, each with what it started and its short thread. Read leniently like
// the rest of the status: an item without a readable id is dropped, any other bad field reads as unreported.
import Foundation

struct ComposedItem: Codable, Equatable, Sendable {
  static let textLimit = 600
  static let summaryLimit = 300

  var id: String
  /// The command record it came from (`cmd-<commandId>`), which the phone's pending row is matched by.
  var command: String = ""
  var title: String = ""
  var text: String = ""
  var state: String = ""
  var open: Bool = true
  var hint: String?
  var project: String?
  var window: String?
  var workingIn: String?
  var summary: String?
  var needsYou: Bool = false
  var since: Date?
  var updated: Date?
  var children: [ComposedChild] = []
  var thread: [ComposedEntry] = []

  private enum CodingKeys: String, CodingKey {
    case id, command, title, text, state, open, hint, project, window, workingIn, summary, needsYou, since,
      updated
    case children, thread
  }

  init(id: String) { self.id = id }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    id = try container.decode(String.self, forKey: .id)
    guard ComposeRules.isTaskId(id) else {
      throw DecodingError.dataCorruptedError(forKey: .id, in: container, debugDescription: "not a task id")
    }
    command = container.lenient(String.self, .command) ?? ""
    title = container.lenient(String.self, .title) ?? ""
    text = String((container.lenient(String.self, .text) ?? "").prefix(Self.textLimit))
    state = container.lenient(String.self, .state) ?? ""
    open = container.lenient(Bool.self, .open) ?? true
    hint = Self.blankless(container.lenient(String.self, .hint))
    project = Self.blankless(container.lenient(String.self, .project))
    window = Self.blankless(container.lenient(String.self, .window)).map(WindowName.clean)
    workingIn = Self.blankless(container.lenient(String.self, .workingIn)).map(WindowName.clean)
    summary = Self.blankless(container.lenient(String.self, .summary)).map {
      String($0.prefix(Self.summaryLimit))
    }
    needsYou = container.lenient(Bool.self, .needsYou) ?? false
    since = container.lenient(Date.self, .since)
    updated = container.lenient(Date.self, .updated)
    children = container.lenientArray(ComposedChild.self, .children)
    thread = container.lenientArray(ComposedEntry.self, .thread)
  }

  /// Whether this item came from the command with this id (bosun names the record, `cmd-<id>`; a bare id counts too).
  func came(fromCommand commandId: String) -> Bool {
    !commandId.isEmpty && (command == Command.recordName(commandId) || command == commandId)
  }

  /// The words' first line, for a row when bosun sent no title.
  var shownTitle: String {
    let given = title.trimmingCharacters(in: .whitespacesAndNewlines)
    if !given.isEmpty { return given }
    return text.split(whereSeparator: \.isNewline).first.map(String.init) ?? id
  }

  private static func blankless(_ text: String?) -> String? {
    let trimmed = (text ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    return trimmed.isEmpty ? nil : trimmed
  }

  /// An https link with a host; anything else is no link.
  static func link(_ text: String?) -> URL? {
    guard let text, let url = URL(string: text), url.scheme == "https", url.host?.isEmpty == false else {
      return nil
    }
    return url
  }
}

/// A ledger item the compose started (a PR, an outreach), as the item lists it.
struct ComposedChild: Codable, Equatable, Sendable {
  var id: String
  var kind: String
  var title: String
  var state: String
  var needsYou: Bool
  /// A link (a PR's), https only; nil without one.
  var url: URL?

  private enum CodingKeys: String, CodingKey { case id, kind, title, state, needsYou, url }

  init(
    id: String, kind: String = "", title: String = "", state: String = "", needsYou: Bool = false,
    url: URL? = nil
  ) {
    self.id = id
    self.kind = kind
    self.title = title
    self.state = state
    self.needsYou = needsYou
    self.url = url
  }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    id = try container.decode(String.self, forKey: .id)
    kind = container.lenient(String.self, .kind) ?? ""
    title = container.lenient(String.self, .title) ?? ""
    state = container.lenient(String.self, .state) ?? ""
    needsYou = container.lenient(Bool.self, .needsYou) ?? false
    url = ComposedItem.link(container.lenient(String.self, .url))
  }
}

/// One entry of an item's thread: `from` is `bosun` or `you`.
struct ComposedEntry: Codable, Equatable, Sendable {
  enum From: String, Codable, Sendable { case bosun, you }

  var at: Date
  var from: From
  var text: String

  private enum CodingKeys: String, CodingKey { case at, from, text }

  init(at: Date, from: From, text: String) {
    self.at = at
    self.from = from
    self.text = text
  }

  /// Words as the thread compares them: trimmed and cut as an entry is, so that a reply on its way and its line in
  /// the thread match.
  static func comparable(_ text: String) -> String {
    String(text.trimmingCharacters(in: .whitespacesAndNewlines).prefix(ComposedItem.textLimit))
  }

  /// Without a time, a known sender or any text the entry is dropped.
  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    at = try container.decode(Date.self, forKey: .at)
    from = try container.decode(From.self, forKey: .from)
    text = String(try container.decode(String.self, forKey: .text).prefix(ComposedItem.textLimit))
  }
}
