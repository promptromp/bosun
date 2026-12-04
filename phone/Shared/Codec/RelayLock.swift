// The relay's one-copy rule. One copy is the kernel's: an exclusive `flock` on `relay.flock` in the state folder,
// held for the process's life and freed when it dies. Pure: the relay tries the flock and acts on the decision.
// `relay.lock` beside it says who holds it, for `status` and people only.
import Foundation

/// What `relay.lock` holds: who took the flock, when, and which build.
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
  /// How often launchd's waiting copy tries the lock again.
  static let recheck: TimeInterval = 10

  static func decide(heldByAnother: Bool, launchedByLaunchd: Bool) -> LockDecision {
    guard heldByAnother else { return .take }
    return launchedByLaunchd ? .wait : .exit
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

  /// What a `relay.lock` file says, or nil when it is torn or not a lock.
  static func decode(_ data: Data) -> LockInfo? {
    try? JSONLines.decoder().decode(LockInfo.self, from: data)
  }
}
