// What the phone may ask a Mac to do: a closed table of actions, each exactly one command
// line, and the rules the Mac applies before it runs one (once, never late, nothing else).
import Foundation

enum CommandAction: String, Codable, CaseIterable, Sendable {
  case schedule, refresh, update, start, stop, message, compose, diagnostics
}

/// `cancelled`: the phone took back a command the Mac had not claimed (a conditional save that loses to the claim);
/// the relay passes it over as it does a finished one.
enum CommandState: String, Codable, Sendable {
  case requested, running, done, failed, expired, cancelled
}

/// Codable for the relay's state file, which keeps a claimed command until its finish lands.
struct Command: Codable, Equatable, Sendable {
  var commandId: String
  var deployment: String
  var action: CommandAction
  var args: [String: String]
  var requestedAt: Date
  var state: CommandState = .requested
  var result: String = ""
  var finishedAt: Date?

  /// Epoch seconds and six random hex characters, unique enough for one owner.
  static func newId(now: Date) -> String {
    "\(Int(now.timeIntervalSince1970))-\(UUID().uuidString.prefix(6).lowercased())"
  }

  static func recordName(_ commandId: String) -> String { "cmd-\(commandId)" }

  /// The one place the phone builds a command: the Mac's name cleaned as the Mac cleans `--deployment`, a
  /// fresh id, `requestedAt` now, state requested. Check it with `CommandTable.argv` before sending.
  static func draft(
    deployment: String, action: CommandAction, args: [String: String] = [:], now: Date = Date()
  ) -> Command {
    Command(
      commandId: newId(now: now), deployment: Deployment.clean(deployment), action: action, args: args,
      requestedAt: now)
  }

  /// `args` as the record carries it: JSON with sorted keys.
  var argsJSON: String {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
    return (try? encoder.encode(args)).flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
  }

  static func decodeArgs(_ json: String) -> [String: String]? {
    try? JSONDecoder().decode([String: String].self, from: Data(json.utf8))
  }
}

struct CommandRefusal: Error, Equatable, Sendable {
  var reason: String
}

enum CommandTable {
  static let scheduleKeys = ["BOSUN_DAYS", "BOSUN_START_TIME", "BOSUN_AWAKE_UNTIL", "BOSUN_START_AT_LOGIN"]
  private static let weekdays = Set("MTWRFSU")

  /// `late`: a compose the relay claimed more than an hour after its record was made (`CommandRules`), run with
  /// `--late`; every other action ignores it.
  static func argv(_ command: Command, late: Bool = false) -> Result<[String], CommandRefusal> {
    switch command.action {
    case .schedule: return schedule(command.args)
    case .refresh: return fixed(command, ["bosun", "refresh"])
    case .update: return fixed(command, ["bosun", "update", "--yes"])
    case .start: return fixed(command, ["bosun", "morning", "--now", "--background"])
    case .stop: return stop(command.args)
    case .message: return message(command.args)
    case .compose: return compose(command, late: late)
    case .diagnostics: return diagnostics(command)
    }
  }

  static let messageLimit = 2000

  /// Started detached, in its own session, and never waited for: a command whose bosun run can outlast the relay's
  /// budget for one. `update` reloads the relay's own job, and a stop that lets windows finish (`bosun quit
  /// --let-finish`) waits up to 10 minutes. The phone follows each through the Mac record.
  static func detached(_ command: Command) -> Bool {
    switch command.action {
    case .update: true
    case .stop: command.args["letFinish"] == "true"
    case .schedule, .refresh, .start, .message, .compose, .diagnostics: false
    }
  }

  /// What goes to the command's standard input: a message's text exactly as given, a compose's args as the record
  /// carries them (JSON, sorted keys), nil for every other action.
  static func input(_ command: Command) -> String? {
    switch command.action {
    case .message: command.args["text"]
    case .compose, .diagnostics: command.argsJSON
    case .schedule, .refresh, .update, .start, .stop: nil
    }
  }

  private static func message(_ args: [String: String]) -> Result<[String], CommandRefusal> {
    if let extra = args.keys.sorted().first(where: { $0 != "window" && $0 != "text" }) {
      return refuse("message takes only window and text, not \(extra)")
    }
    guard let window = args["window"], let text = args["text"],
      !window.isEmpty, WindowName.clean(window) == window, !text.isEmpty
    else { return refuse("message needs window and text") }
    if window.hasPrefix("-") { return refuse("a window name can't start with -") }
    if text.count > messageLimit { return refuse("the message is over \(messageLimit) characters") }
    if text.drop(while: { $0.isWhitespace }).first == "/" {
      return refuse("a message can't start with /")
    }
    return .success(["bosun", "send", "--no-item", window, "-"])
  }

  /// `bundle` only: the phone's diagnostics as a JSON object, at most `DiagnosticsBundle.byteLimit` bytes.
  private static func diagnostics(_ command: Command) -> Result<[String], CommandRefusal> {
    if let extra = command.args.keys.sorted().first(where: { $0 != "bundle" }) {
      return refuse("diagnostics takes only bundle, not \(extra)")
    }
    guard let bundle = command.args["bundle"], !bundle.isEmpty else {
      return refuse("diagnostics needs bundle")
    }
    if bundle.utf8.count > DiagnosticsBundle.byteLimit {
      return refuse("the diagnostics are over \(DiagnosticsBundle.byteLimit) bytes")
    }
    guard (try? JSONSerialization.jsonObject(with: Data(bundle.utf8))) is [String: Any] else {
      return refuse("the diagnostics are not a JSON object")
    }
    return .success([
      "bosun", "phone", "diagnostics", "--command", Command.recordName(command.commandId), "--json",
    ])
  }

  static func refuse(_ reason: String) -> Result<[String], CommandRefusal> {
    .failure(CommandRefusal(reason: reason))
  }

  private static func fixed(_ command: Command, _ argv: [String]) -> Result<[String], CommandRefusal> {
    command.args.isEmpty ? .success(argv) : refuse("\(command.action.rawValue) takes no arguments")
  }

  private static func stop(_ args: [String: String]) -> Result<[String], CommandRefusal> {
    if let extra = args.keys.sorted().first(where: { $0 != "letFinish" }) {
      return refuse("stop takes only letFinish, not \(extra)")
    }
    switch args["letFinish"] {
    case "true": return .success(["bosun", "quit", "--let-finish"])
    case "false": return .success(["bosun", "quit", "--stop-now"])
    default: return refuse("letFinish must be true or false")
    }
  }

  private static func schedule(_ args: [String: String]) -> Result<[String], CommandRefusal> {
    guard !args.isEmpty else {
      return refuse("schedule needs at least one of \(scheduleKeys.joined(separator: ", "))")
    }
    var pairs: [String] = []
    for key in args.keys.sorted() {
      guard scheduleKeys.contains(key) else { return refuse("\(key) is not a schedule setting") }
      let value = args[key] ?? ""
      if let problem = problem(key: key, value: value) { return refuse(problem) }
      pairs.append("\(key)=\(value)")
    }
    return .success(["bosun", "settings", "set"] + pairs + ["--json"])
  }

  /// Why a value is not acceptable for `key`, nil when it is.
  private static func problem(key: String, value: String) -> String? {
    switch key {
    case "BOSUN_DAYS":
      let letters = Array(value)
      let ok =
        !letters.isEmpty && letters.allSatisfy(weekdays.contains) && Set(letters).count == letters.count
      return ok ? nil : "BOSUN_DAYS must be letters from MTWRFSU, each at most once"
    case "BOSUN_START_AT_LOGIN":
      return value == "0" || value == "1" ? nil : "BOSUN_START_AT_LOGIN must be 0 or 1"
    default:
      return isClockTime(value) ? nil : "\(key) must be HH:MM, 24-hour"
    }
  }

  /// `^([01]\d|2[0-3]):[0-5]\d$`, ASCII digits only and no trailing newline. The one `HH:mm` check:
  /// `ClockTime.parse` goes through it.
  static func isClockTime(_ text: String) -> Bool {
    let bytes = Array(text.utf8)
    guard bytes.count == 5, bytes[2] == UInt8(ascii: ":") else { return false }
    func digit(_ index: Int, _ range: ClosedRange<UInt8>) -> Bool { range.contains(bytes[index]) }
    let zero = UInt8(ascii: "0")
    let nine = UInt8(ascii: "9")
    let hourOK =
      (digit(0, zero...UInt8(ascii: "1")) && digit(1, zero...nine))
      || (bytes[0] == UInt8(ascii: "2") && digit(1, zero...UInt8(ascii: "3")))
    return hourOK && digit(3, zero...UInt8(ascii: "5")) && digit(4, zero...nine)
  }
}

enum CommandRules {
  /// A command older than this when the Mac sees it is expired, never run (a compose: `composeMaxAge`).
  static let maxAge: TimeInterval = 3600
  /// A compose lands as sent within `maxAge`, late (proposed, `--late`) up to this, and expires after it.
  static let composeMaxAge: TimeInterval = 86_400

  enum Decision: Equatable, Sendable {
    case run([String])
    case expire
    case refuse(String)
    case ignore
  }

  /// How old a command of `action` may be when the Mac claims it.
  static func maxAge(_ action: CommandAction) -> TimeInterval {
    action == .compose ? composeMaxAge : maxAge
  }

  /// What the phone shows for a command that expired: "older than an hour", or a day for a compose.
  static func expiredResult(_ action: CommandAction) -> String {
    action == .compose ? "older than a day" : "older than an hour"
  }

  /// `createdAt` is when CloudKit created the record (not the phone's clock). Order: state, age, table. A compose
  /// between an hour and a day old runs late (`--late` in its argv); exactly an hour is still on time.
  static func decide(_ command: Command, createdAt: Date, now: Date) -> Decision {
    guard command.state == .requested else { return .ignore }
    let age = now.timeIntervalSince(createdAt)
    if age > maxAge(command.action) { return .expire }
    switch CommandTable.argv(command, late: age > maxAge) {
    case .success(let argv): return .run(argv)
    case .failure(let failure): return .refuse(failure.reason)
    }
  }
}
