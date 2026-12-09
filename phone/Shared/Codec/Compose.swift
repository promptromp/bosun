// Compose on the phone (docs/design/phone-relay.md, "Compose on the phone"): new work for bosun, or a reply on an item
// the phone composed, as a `compose` command. Its args' rules (the phone's and bosun's), its command line, and what
// the relay makes of bosun's answer.
import Foundation

/// What the phone says the words are; bosun decides in the end. No hint: bosun decides.
enum ComposeHint: String, CaseIterable, Sendable {
  case task, question
  case reachOut = "reach-out"
  case note

  /// The chip's words.
  var label: String {
    switch self {
    case .task: "Task"
    case .question: "Question"
    case .reachOut: "Reach out"
    case .note: "Note"
    }
  }

  /// The words a From you row uses: "task", "reach out".
  var word: String { label.lowercased() }
}

enum ComposeRules {
  static let textLimit = 2000
  static let projectLimit = 100
  static let keys: Set<String> = ["text", "hint", "project", "window", "item", "photos"]

  /// `task:<YYYY-MM-DD>/<id>`, the id a number without a leading zero or six of bosun's id letters (ledger's
  /// `TASK_ID`).
  static func isTaskId(_ text: String) -> Bool {
    guard text.hasPrefix("task:") else { return false }
    let rest = Array(text.dropFirst(5).utf8)
    guard rest.count > 11, rest[10] == UInt8(ascii: "/") else { return false }
    let digit = { (byte: UInt8) in (UInt8(ascii: "0")...UInt8(ascii: "9")).contains(byte) }
    let day = rest[0..<10]
    let dayOK = day.enumerated().allSatisfy { index, byte in
      [4, 7].contains(index) ? byte == UInt8(ascii: "-") : digit(byte)
    }
    return dayOK && isIdSuffix(Array(rest[11...]))
  }

  private static let idLetters = Set("0123456789abcdefghjkmnpqrstvwxyz".utf8)

  private static func isIdSuffix(_ bytes: [UInt8]) -> Bool {
    let digit = { (byte: UInt8) in (UInt8(ascii: "0")...UInt8(ascii: "9")).contains(byte) }
    if let first = bytes.first, first != UInt8(ascii: "0"), bytes.allSatisfy(digit) { return true }
    return bytes.count == 6 && bytes.allSatisfy(idLetters.contains)
  }

  /// The text's length as bosun counts it (Python's `len`: code points, so an emoji with a skin tone counts 2).
  static func length(_ text: String) -> Int { text.unicodeScalars.count }

  /// Why `text` can't be sent, nil when it can: empty, over 2,000 characters, or starting (after blanks) with `/`,
  /// `!` or `#`, which an agent would take as one of its own commands.
  static func textProblem(_ text: String) -> String? {
    if text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return "write what bosun should do" }
    if length(text) > textLimit { return "it is over \(textLimit.formatted()) characters" }
    if let first = text.drop(while: { $0.isWhitespace }).first, "/!#".contains(first) {
      return "it can't start with \(first)"
    }
    return nil
  }

  /// Why the args can't be sent, nil when they can (the table in the contract).
  static func problem(_ args: [String: String]) -> String? {
    if let extra = args.keys.sorted().first(where: { !keys.contains($0) }) {
      return "compose takes text, hint, project, window, item and photos, not \(extra)"
    }
    guard let text = args["text"] else { return "compose needs text" }
    if let problem = textProblem(text) { return problem }
    if let photos = args["photos"], let problem = PhotoRules.countProblem(photos) { return problem }
    if let item = args["item"] {
      if !Set(args.keys).isSubset(of: ["item", "text", "photos"]) {
        return "a reply takes only item, text and photos"
      }
      return isTaskId(item) ? nil : "a reply needs an item like task:<day>/<id>"
    }
    if let hint = args["hint"], ComposeHint(rawValue: hint) == nil {
      return "the hint must be task, question, reach-out or note"
    }
    if let project = args["project"], let problem = projectProblem(project) { return problem }
    if let window = args["window"], let problem = windowProblem(window) { return problem }
    return nil
  }

  private static func projectProblem(_ project: String) -> String? {
    if project.isEmpty || length(project) > projectLimit {
      return "a project is a name of 1 to \(projectLimit) characters"
    }
    return project.hasPrefix("-") ? "a project can't start with -" : nil
  }

  private static func windowProblem(_ window: String) -> String? {
    if window.isEmpty || WindowName.clean(window) != window { return "that is not a window's name" }
    return window.hasPrefix("-") ? "a window name can't start with -" : nil
  }
}

extension CommandTable {
  /// `bosun phone compose --command cmd-<id> --json [--late]`; the args go to its standard input (`input`). The relay
  /// adds `--photos <folder>` once it has fetched a compose's photos (`RelayEngine`).
  static func compose(_ command: Command, late: Bool) -> Result<[String], CommandRefusal> {
    if let problem = ComposeRules.problem(command.args) { return refuse(problem) }
    let argv = ["bosun", "phone", "compose", "--command", Command.recordName(command.commandId), "--json"]
    return .success(late ? argv + ["--late"] : argv)
  }
}

/// What `bosun phone compose --json` printed, read strictly: one object with `exit` 0, an `item` that is a task id and
/// a `state` of accepted, proposed or noted. Anything else reads as nil.
struct ComposeAnswer: Equatable, Sendable {
  enum State: String, Sendable { case accepted, proposed, noted }

  var item: String
  var state: State

  static func parse(_ stdout: Data) -> ComposeAnswer? {
    guard let object = try? JSONSerialization.jsonObject(with: stdout) as? [String: Any],
      let exit = object["exit"] as? NSNumber, CFGetTypeID(exit) != CFBooleanGetTypeID(),
      exit.doubleValue == 0,
      let item = object["item"] as? String, ComposeRules.isTaskId(item),
      let state = (object["state"] as? String).flatMap(State.init(rawValue:))
    else { return nil }
    return ComposeAnswer(item: item, state: state)
  }

  /// The relay's result for the phone: `filed <item> accepted`, `filed <item> proposed` or `noted <item>`.
  var result: String {
    state == .noted ? "noted \(item)" : "filed \(item) \(state.rawValue)"
  }

  /// The result read back on the phone; nil for any other result (an older relay's "ok", a failure's words).
  init?(result: String) {
    let words = result.split(separator: " ").map(String.init)
    switch (words.first, words.count) {
    case ("noted", 2): self.init(item: words[1], state: .noted)
    case ("filed", 3):
      guard let state = State(rawValue: words[2]), state != .noted else { return nil }
      self.init(item: words[1], state: state)
    default: return nil
    }
    guard ComposeRules.isTaskId(item) else { return nil }
  }

  init(item: String, state: State) {
    self.item = item
    self.state = state
  }
}
