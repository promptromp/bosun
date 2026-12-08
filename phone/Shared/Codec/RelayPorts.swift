// What the relay's engine works through: its record store (iCloud), bosun, the clock and its state file.
// Protocols only, so the engine is tested with fakes; the real CloudKit store, process runner and file come
// with the relay's main loop.
import Foundation

/// How a store call failed. `throttled`, `network` and `noAccount` end the engine's pass; the rest are
/// about one record.
enum StoreError: Error, Equatable, Sendable {
  case throttled(retryAfter: TimeInterval)
  case network, noAccount, exists, changed
  case other(String)
}

protocol RecordStore: Sendable {
  /// Create-only: `.exists` when a record with the ask's id is already there.
  func saveNewAsk(_ ask: Ask) async throws(StoreError)
  func saveMac(deployment: String, status: Data, at: Date) async throws(StoreError)
  /// Saves the Mac's Closes record whole, over the one there.
  func saveCloses(_ closes: MacCloses) async throws(StoreError)
  /// The Answers whose `askId` is one of `askIds`.
  func answers(askIds: [String]) async throws(StoreError) -> [SeenAnswer]
  /// The deployment's `requested` commands, each with iCloud's creation date of its record.
  func requestedCommands(deployment: String) async throws(StoreError) -> [(Command, createdAt: Date)]
  /// Sets `running` with a save that fails if the record changed; false when another poller took it.
  func claim(_ command: Command) async throws(StoreError) -> Bool
  /// Saves the command's state, result and finishedAt; for a command with photos, also takes them out of iCloud
  /// (the owner's choice, decision:task:2026-12-08/1amcsr/69hs22: they leave once bosun has them).
  func finish(_ command: Command) async throws(StoreError)
  /// Downloads a claimed command's photos into `folder` as 1.jpg, 2.jpg, ..., each checked (`PhotoRules`); how many.
  func fetchPhotos(_ command: Command, into folder: URL) async throws(StoreError) -> Int
  func saveEvent(_ event: Event) async throws(StoreError)
  /// Deletes at most `limit` Answers, Events and finished Commands older than the cutoff; never an Ask.
  func sweep(olderThan: Date, limit: Int) async throws(StoreError) -> Int
}

/// How a bosun command ended. `exit` nil: it timed out, died of a signal or never started, and `lastErrorLine` is
/// the runner's own line saying which ("timed out after 60 s", "killed by signal 9", "couldn't start: <reason>").
struct RunResult: Equatable, Sendable {
  var exit: Int32?
  var stdout: Data
  var lastErrorLine: String
  /// False when bosun never started, so it did nothing.
  var started = true
}

protocol BosunRunner: Sendable {
  /// Runs `bosun <args>` (args without "bosun"), with `input` on its standard input.
  func run(_ args: [String], input: String?, timeout: TimeInterval) async -> RunResult
  /// Starts `bosun <args>` detached, in its own session; false when it didn't start.
  func startDetached(_ args: [String]) -> Bool
}

protocol RelayClock: Sendable {
  func now() -> Date
}

protocol StateStore: Sendable {
  func load() -> RelayState
  func save(_ state: RelayState) throws
}

enum RelayHealth: String, Codable, Sendable {
  case ok, noAccount, offline, throttled, bosunTooOld, reportFailed
  /// iCloud refused a write (or a read) that reached it: a quota, a zone gone, a bad container. `lastError` says
  /// which call; it stays until that work's calls succeed again.
  case storeFailed
  /// The relay can't start its loop (no container id in its bundle); it says why in `lastError` and retries.
  case misconfigured
}

/// What `status --json` prints, beside "running".
struct RelayStatus: Codable, Equatable, Sendable {
  var health: RelayHealth
  var lastGoodPoll: Date?
  var lastError: String?
  var pausedUntil: Date?
  var openAsks: Int
  var build: String
  /// The launchd job's label the relay was run with (`run --label`), so that `status --json` can read the job's
  /// Login Items switch also while the relay is stopped; nil when it was run without one.
  var label: String?
}
