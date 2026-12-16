// How a save of an outbox record to iCloud ends, what the phone says about a failed one, and the outbox's retry, as
// pure rules over an injected save, so `swift test` covers them (task:2026-12-15/x89grr). Before, a save had no
// timeout, so a stalled one left Send now hanging with nothing on screen, and the error of a failed one went only to
// Diagnostics' caption (task:2026-12-15/3y86zh).
import Foundation

/// Why a record did not reach iCloud. `code` is the CloudKit error's raw code (nil for a timeout); `detail` is the
/// error's own text, for the phone's log and the `upload-failed` Event, never shown on a screen.
struct SendFailure: Codable, Equatable, Sendable {
  enum Kind: String, Codable, Sendable {
    case timedOut, network, throttled, noAccount, quota, refused
  }

  var kind: Kind
  var code: Int?
  var detail: String

  /// The longest a save may take before it counts as failed: iCloud's stalls after an iOS update outlasted every
  /// tap of Send now.
  static let timeout: TimeInterval = 30

  static func timedOut(after seconds: TimeInterval = timeout) -> SendFailure {
    SendFailure(kind: .timedOut, code: nil, detail: "no answer from iCloud in \(Int(seconds)) s")
  }

  /// A CloudKit error by its code alone (`StoreError.from`, as the relay reads it), and the storage quota.
  static func from(code: Int, detail: String) -> SendFailure {
    if code == CloudErrorCode.quotaExceeded { return SendFailure(kind: .quota, code: code, detail: detail) }
    let kind: Kind =
      switch StoreError.from(code: code, retryAfter: nil) {
      case .throttled: .throttled
      case .network: .network
      case .noAccount: .noAccount
      default: .refused
      }
    return SendFailure(kind: kind, code: code, detail: detail)
  }

  /// One sentence for the person: what stopped the answer, never a record's contents.
  var reason: String {
    switch kind {
    case .timedOut: "iCloud didn't answer within \(Int(Self.timeout)) seconds."
    case .network: "The phone couldn't reach iCloud."
    case .throttled: "iCloud asked the phone to wait a little."
    case .noAccount: "iCloud wants you to sign in again: Settings, then your name."
    case .quota: "Your iCloud storage is full."
    case .refused: "iCloud refused it (CloudKit error \(code.map(String.init) ?? "?"))."
    }
  }

  /// A short word for the Mac's Event and the log: `timeout`, `network`, ..., `ck-12`.
  var tag: String {
    switch kind {
    case .timedOut: "timeout"
    case .network: "network"
    case .throttled: "throttled"
    case .noAccount: "no-account"
    case .quota: "quota"
    case .refused: "ck-\(code.map(String.init) ?? "unknown")"
    }
  }

  /// A failure that would stop the next record too (iCloud or the network, not this record): a retry ends there
  /// rather than wait the timeout again for each record.
  var stopsRetry: Bool { kind != .refused }
}

/// How one save ended.
enum SendOutcome: Equatable, Sendable {
  case sent
  case failed(SendFailure)

  var failure: SendFailure? {
    if case .failed(let failure) = self { return failure }
    return nil
  }
}

/// The last failed save the phone remembers, with when; the request's page, the Waiting row and Diagnostics say it.
struct LastSendFailure: Codable, Equatable, Sendable {
  var failure: SendFailure
  var at: Date
}

/// What a Waiting row and a request's page say beside "Not sent yet": a Send now under way, or why the last try
/// failed. Set by the app; never stored or sent.
enum UnsentTry: Equatable, Sendable {
  case sending
  case failed(SendFailure)
}

/// What a retry of the outbox did: how many records went and failed, the last failure, and whether it stopped early.
struct FlushResult: Equatable, Sendable {
  var sent = 0
  var failed = 0
  var lastFailure: SendFailure?
  var stopped = false
}

enum OutboxSend {
  /// `save`'s outcome, or `.failed(.timedOut)` once `seconds` pass first (`withTimeout`: it returns at the deadline
  /// even if the save ignores cancellation, and the save is left to finish; a save that lands after a retry sent the
  /// record again counts as sent there, `serverRecordChanged`).
  static func timed(
    _ seconds: TimeInterval = SendFailure.timeout, _ save: @escaping @Sendable () async -> SendOutcome
  ) async -> SendOutcome {
    let outcome: SendOutcome? = await withTimeout(seconds) { await save() }
    return outcome ?? .failed(.timedOut(after: seconds))
  }

  /// Sends `records` in order, one at a time, and stops at the first failure that would stop the rest too
  /// (`stopsRetry`): a Send now ends within one timeout, not one per record.
  static func flush(
    _ records: [Outgoing], send: (Outgoing) async -> SendOutcome
  ) async -> FlushResult {
    var result = FlushResult()
    for outgoing in records {
      switch await send(outgoing) {
      case .sent:
        result.sent += 1
      case .failed(let failure):
        result.failed += 1
        result.lastFailure = failure
        if failure.stopsRetry {
          result.stopped = true
          return result
        }
      }
    }
    return result
  }

  /// The records that count as being sent now: those whose save started less than a timeout (and a little) ago. An
  /// older entry is a save the process lost track of, which no longer keeps its answer from a retry.
  static let inFlightLimit = SendFailure.timeout + 5

  static func busy(_ inFlight: [String: Date], now: Date) -> Set<String> {
    Set(inFlight.filter { now.timeIntervalSince($0.value) < inFlightLimit }.keys)
  }

  /// Whether a retry that failed with `tag` leaves an `outbox-flush` Event for the Mac: once per tag an hour, so a
  /// phone offline for a day does not fill the outbox with notes about the outbox. `last`: when each tag was noted.
  static func notesFailure(tag: String, now: Date, last: [String: Date], every: TimeInterval = 3600) -> Bool {
    guard let previous = last[tag] else { return true }
    return now.timeIntervalSince(previous) >= every
  }
}
