// The relay's one-copy rule, over its lock file (`relay.lock` in its state folder). Pure: the relay reads the
// file, asks the kernel whether the pid is alive and when the Mac booted, and acts on the decision.
import Foundation

/// What the lock file holds: who took it, when, and which build.
struct LockInfo: Codable, Equatable, Sendable {
  var pid: Int32
  var startedAt: Date
  var build: String
}

enum LockDecision: Equatable, Sendable {
  /// No copy holds it: write ours and run.
  case take
  /// Another copy runs, and launchd started this one: look again later, so launchd sees no exit to restart.
  case wait
  /// Another copy runs, and this one was started by hand: say so and exit.
  case exit
}

enum RelayLock {
  /// How often launchd's waiting copy looks at the lock again.
  static let recheck: TimeInterval = 10

  static func decide(
    existing: LockInfo?, pidAlive: Bool, bootTime: Date, launchedByLaunchd: Bool
  ) -> LockDecision {
    guard held(existing, pidAlive: pidAlive, bootTime: bootTime) else { return .take }
    return launchedByLaunchd ? .wait : .exit
  }

  /// Whether a running copy holds the lock: one taken since the Mac booted (an older pid may be another
  /// program's now) whose process is alive.
  static func held(_ existing: LockInfo?, pidAlive: Bool, bootTime: Date) -> Bool {
    guard let existing else { return false }
    return pidAlive && existing.startedAt >= bootTime
  }

  /// launchd sets `XPC_SERVICE_NAME` to the job's label, which bosun passes as `--label`; a shell started from
  /// Terminal has "0" there, and a copy without `--label` counts as started by hand.
  static func launchedByLaunchd(environment: [String: String], label: String?) -> Bool {
    guard let label, !label.isEmpty else { return false }
    return environment["XPC_SERVICE_NAME"] == label
  }

  static func encode(_ info: LockInfo) throws -> Data {
    try JSONLines.encoder().encode(info)
  }

  /// The lock in a lock file, or nil when there is none worth honouring (torn, or not a lock).
  static func decode(_ data: Data) -> LockInfo? {
    try? JSONLines.decoder().decode(LockInfo.self, from: data)
  }
}
