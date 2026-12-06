import Foundation

// The JSON contract with bosun's CLI (docs/design/menu-bar.md): every object the app reads, as the
// commands of part 1 print it. The app understands `"contract": 1`; a field is only ever added, so a
// field this file does not name is ignored, and a number it does not know is refused before anything else
// is read. tools/contract_samples.py writes the test fixtures from bosun's own code, so a change there
// fails a Python test until the fixtures (and, if needed, this file) follow.

public enum Contract {
  /// The one contract number this app reads.
  public static let supported = 1
}

public enum ContractError: Error, Equatable, Sendable, CustomStringConvertible {
  case unsupported(Int)
  case unreadable(String)

  var isUnsupported: Bool {
    if case .unsupported = self { return true }
    return false
  }

  public var description: String {
    switch self {
    case .unsupported(let number):
      return "bosun.app needs an update: bosun speaks version \(number) of its contract, "
        + "this app reads version \(Contract.supported)"
    case .unreadable(let why):
      return "bosun's reply could not be read: \(why)"
    }
  }
}

private struct ContractHeader: Decodable {
  let contract: Int?
}

/// Decodes bosun's JSON object of type `T`, after checking its contract number: every object bosun prints
/// carries one, and one that is missing or not ours is refused.
public func decodeContract<T: Decodable>(
  _ type: T.Type, from text: String
) throws(ContractError) -> T {
  let decoder = JSONDecoder()
  decoder.keyDecodingStrategy = .convertFromSnakeCase
  let data = Data(text.utf8)
  do {
    let header = try decoder.decode(ContractHeader.self, from: data)
    guard let number = header.contract else {
      throw ContractError.unreadable("it has no contract number")
    }
    if number != Contract.supported { throw ContractError.unsupported(number) }
    return try decoder.decode(type, from: data)
  } catch let error as ContractError {
    throw error
  } catch {
    throw ContractError.unreadable(plainReason(error))
  }
}

/// Why a reply could not be read, in a plain line: never a dump of the decoder's own error.
private func plainReason(_ error: any Error) -> String {
  guard let failure = error as? DecodingError else { return "it is not what bosun prints" }
  switch failure {
  case .keyNotFound(let key, _):
    return "it has no \"\(key.stringValue)\""
  case .typeMismatch(_, let context), .valueNotFound(_, let context), .dataCorrupted(let context):
    let path = context.codingPath.map(\.stringValue).filter { Int($0) == nil }.joined(separator: ".")
    return path.isEmpty ? "it is not the JSON bosun prints" : "\"\(path)\" is not what was expected"
  @unknown default:
    return "it is not what bosun prints"
  }
}

// MARK: bosun status --json

/// The status's level. A word this app does not know (a CLI that added a level) is `unknown`, and shows as a
/// warning: never all well, never a Start, and the problems one click away.
public enum Level: Equatable, Sendable {
  case ok, warning, error, stopped
  case unknown(String)

  private static let known: [String: Level] = [
    "ok": .ok, "warning": .warning, "error": .error, "stopped": .stopped,
  ]

  public init(name: String) {
    self = Self.known[name] ?? .unknown(name)
  }

  /// The word bosun used.
  public var name: String {
    switch self {
    case .ok: return "ok"
    case .warning: return "warning"
    case .error: return "error"
    case .stopped: return "stopped"
    case .unknown(let word): return word
    }
  }
}

extension Level: Decodable {
  public init(from decoder: any Decoder) throws {
    self.init(name: try decoder.singleValueContainer().decode(String.self))
  }
}

public struct Stopped: Decodable, Equatable, Sendable {
  public let since: String
  public let morningPaused: Bool
}

/// The update's state in `status`. A word this app does not know is `unknown`, and shows as no update.
public enum UpdateRun: Equatable, Sendable {
  case none, running
  case unknown(String)
}

extension UpdateRun: Decodable {
  public init(from decoder: any Decoder) throws {
    let word = try decoder.singleValueContainer().decode(String.self)
    switch word {
    case "none": self = .none
    case "running": self = .running
    default: self = .unknown(word)
    }
  }
}

public struct UpdateProgress: Decodable, Equatable, Sendable {
  public let state: UpdateRun
  public let waitingFor: [String]
  /// The record the last update left, which stays after it ended; nil when there is none (or a bosun that
  /// does not say).
  public let last: LastUpdate?
}

/// `update.last`: which update, when it started (UTC, ISO 8601 to the second), and the step it is at or
/// ended at (one of bosun's `update_state.STEPS`, or a newer bosun's).
public struct LastUpdate: Decodable, Equatable, Sendable {
  public let id: String
  public let startedAt: String
  public let step: String

  public init(id: String, startedAt: String, step: String) {
    self.id = id
    self.startedAt = startedAt
    self.step = step
  }
}

public struct ConsoleStatus: Decodable, Equatable, Sendable {
  public let running: Bool
  public let url: String?
}

/// A window that needs you (`attention`): its name in bosun's tmux session, and the problem it has (a watchdog
/// finding about it, or that it waits at a prompt). `bosun attach <window>` opens it.
public struct WindowAttention: Decodable, Equatable, Sendable {
  public let window: String
  public let problem: String

  public init(window: String, problem: String) {
    self.window = window
    self.problem = problem
  }
}

/// `schedule`: whether now is within your hours (`BOSUN_DAYS`, from `BOSUN_START_TIME` to `BOSUN_AWAKE_UNTIL`),
/// and the next automatic start (the morning job's next run, ISO 8601), each null when bosun cannot say. The next
/// start is the next one even within the hours (tomorrow's then): it is no "resumes at" while `inHours` is true.
public struct Schedule: Decodable, Equatable, Sendable {
  public let inHours: Bool?
  public let nextStart: String?

  public init(inHours: Bool?, nextStart: String?) {
    self.inHours = inHours
    self.nextStart = nextStart
  }
}

public struct StatusSnapshot: Decodable, Equatable, Sendable {
  public let contract: Int
  public let level: Level
  public let sentence: String
  public let detail: [String]
  public let windows: Int
  /// Whether bosun's windows are open: false when none is, nil when they could not be read (or a bosun that
  /// does not say).
  public let running: Bool?
  /// The orchestrator's window name while that window is open (Open Orchestrator attaches to it); nil when it is
  /// not open, when the windows could not be read, or from a bosun before it.
  public let orchestrator: String?
  /// Whether the morning run is setting bosun up (its sentence says "bosun is starting"): no window is open yet,
  /// and none of its problems is an error; nil from a bosun before it, which counts as false.
  public let starting: Bool?
  public let waiting: [String]
  public let keepAwakeUntil: String?
  /// The keep-awake's end as a full time; nil from a bosun before `bosun awake`, which offers no keep-awake items.
  public let keepAwake: KeepAwake?
  public let stopped: Stopped?
  public let update: UpdateProgress
  public let console: ConsoleStatus
  public let problems: [String]
  /// The windows that need you, one entry per problem (a window may be named more than once); nil from a bosun
  /// that does not say.
  public let attention: [WindowAttention]?
  /// How many of the problems `bosun status --clear` would hide now; nil from a bosun before it, which offers no
  /// Clear (an older bosun has no `--clear`).
  public let clearable: Int?
  public let logs: String
  /// The schedule's state; nil from a bosun before it.
  public let schedule: Schedule?

  /// Whether now is outside your hours, as bosun says it (false when it does not say).
  public var outsideHours: Bool { schedule?.inHours == false }

  /// Whether the morning run is setting bosun up, as bosun says it (false when it does not say).
  public var isStarting: Bool { starting == true }

  /// Resting: all well, outside your hours, no window open, and no morning run setting bosun up (Start bosun now
  /// was pressed: that run is starting, as inside the hours). Grey, as stopped is, with "Start bosun now".
  public var isResting: Bool { level == .ok && restsOutsideHours }

  /// No window open outside your hours with nothing starting: what a bosun all well or with a warning is until
  /// its next start, when Start (now) is offered.
  private var restsOutsideHours: Bool { running == false && outsideHours && !isStarting }

  /// The windows that need you, in bosun's order (empty from a bosun that does not say).
  public var needsYou: [WindowAttention] { attention ?? [] }

  /// How many warnings a Clear would hide (0 from a bosun that does not say: no Clear).
  public var clearableCount: Int { clearable ?? 0 }

  /// What the update flow is told of the status: whether an update runs, and what it waits for.
  public var updateEvent: UpdateEvent {
    .statusShows(running: update.state == .running, waitingFor: update.waitingFor)
  }

  /// Whether Start is what this state calls for: bosun is not running, and is to be. You stopped or quit it
  /// (stopped, or a quit that did not finish), or it is not running though it should be (never started today,
  /// the morning run failed: an error with no window open). A bosun that runs with an error, or whose windows
  /// could not be read, is not started again: its problems are shown instead, since Start runs the morning's
  /// setup and may restart the session. Outside your hours a bosun that is all well or has a warning, with no
  /// window open, is resting until its next start: Start (now) is offered too, but not while a morning run sets it
  /// up (`starting`): that run is the start, as inside your hours.
  public var offersStart: Bool {
    switch level {
    case .stopped: return true
    case .error: return stopped != nil || running == false
    case .ok, .warning: return restsOutsideHours
    case .unknown: return false
    }
  }
}

// MARK: bosun update --check --json

public struct InstalledVersion: Decodable, Equatable, Sendable {
  public let version: String?
  /// Null when bosun could not read its own commit (its check then says why in `error`).
  public let commit: String?
}

public struct LatestVersion: Decodable, Equatable, Sendable {
  public let version: String
  public let commit: String
  public let notes: String
}

public struct UpdateCheck: Decodable, Equatable, Sendable {
  public let contract: Int
  public let channel: String
  public let installed: InstalledVersion
  public let latest: LatestVersion?
  public let available: Bool
  public let skipped: Bool
  public let ahead: Bool
  public let error: String?
}

// MARK: bosun update --dry-run --json

/// How an update treats a window (lib/update_plan.py's `Treatment`); the text is bosun's own.
public enum Treatment: Hashable, Sendable {
  case leave, reread, restart, takeStock, waitUntilIdle, askFirst, relaunch, restartLoop
  case notStartedByBosun
  case unknown(String)

  private static let known: [String: Treatment] = [
    "leave": .leave, "re-read": .reread, "restart": .restart,
    "take stock, then restart": .takeStock, "wait until idle": .waitUntilIdle,
    "ask first": .askFirst, "relaunch": .relaunch, "restart the loop": .restartLoop,
    "not started by bosun: left as it is": .notStartedByBosun,
  ]

  public init(text: String) {
    self = Self.known[text] ?? .unknown(text)
  }

  /// The window is restarted (or started again, or waited for and then restarted) by the update.
  public var restarts: Bool {
    switch self {
    case .restart, .takeStock, .waitUntilIdle, .relaunch, .restartLoop: return true
    default: return false
    }
  }

  /// The update cannot decide for it: it asks first (or the app does not know what bosun means).
  public var needsYou: Bool {
    switch self {
    case .askFirst, .unknown: return true
    default: return false
    }
  }
}

public struct PlannedWindow: Equatable, Sendable {
  public let name: String
  public let treatment: Treatment
}

extension PlannedWindow: Decodable {
  public init(from decoder: any Decoder) throws {
    var pair = try decoder.unkeyedContainer()
    let name = try pair.decode(String.self)
    let how = try pair.decode(String.self)
    self.init(name: name, treatment: Treatment(text: how))
  }
}

public struct UpdatePlan: Equatable, Sendable {
  public let fromCommit: String
  public let toCommit: String
  public let commits: [String]
  public let windows: [PlannedWindow]
  public let handed: [String]
  public let userChanges: [String]
  public let blockers: [String]

  public var isBlocked: Bool { !blockers.isEmpty }
  public var restarting: [String] { windows.filter { $0.treatment.restarts }.map(\.name) }
  public var windowsNeedingYou: [String] { windows.filter { $0.treatment.needsYou }.map(\.name) }
}

extension UpdatePlan: Decodable {
  private enum Key: String, CodingKey {
    case fromCommit, toCommit, commits, windows, handed, userChanges, blockers
  }

  public init(from decoder: any Decoder) throws {
    let values = try decoder.container(keyedBy: Key.self)
    func strings(_ key: Key) throws -> [String] {
      try values.decodeIfPresent([String].self, forKey: key) ?? []
    }
    self.init(
      fromCommit: try values.decodeIfPresent(String.self, forKey: .fromCommit) ?? "",
      toCommit: try values.decodeIfPresent(String.self, forKey: .toCommit) ?? "",
      commits: try strings(.commits),
      windows: try values.decodeIfPresent([PlannedWindow].self, forKey: .windows) ?? [],
      handed: try strings(.handed),
      userChanges: try strings(.userChanges),
      blockers: try strings(.blockers))
  }
}

/// What `bosun update --dry-run --json` prints: the plan, null when none was made.
public struct UpdateDryRun: Decodable, Equatable, Sendable {
  public let plan: UpdatePlan?
}

// MARK: bosun app status --json

public struct AppStatus: Decodable, Equatable, Sendable {
  public let contract: Int
  public let installed: String?
  public let wanted: String
  public let path: String
  public let login: Bool
}
