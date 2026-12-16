// Send diagnostics (task:2026-12-16/jwtfnb, folded into task:2026-12-15/x89grr): the phone's state, bundled for the
// orchestrator on a Mac, so that it can tell what is happening without my copying anything. It goes as a
// `diagnostics` command (`bosun phone diagnostics` on the Mac, which keeps it in a file and tells the orchestrator);
// when it cannot go (the save fails, the Mac's relay does not know the action, no Mac takes it in time), the screen
// offers the same text to share or copy. What is pure here: the bundle and its cap, which Mac, the button's states.
import Foundation

/// What the phone sends: the Status rows (iCloud's account among them), the outbox and its in-flight records, the
/// Retry outbox caption, the last failed save, the Macs and their relays, the app's versions and the log's last
/// lines. An answer's own words never go: its log line keeps the ask id only.
struct DiagnosticsBundle: Codable, Equatable, Sendable {
  struct Versions: Codable, Equatable, Sendable {
    var app: String
    var build: String
    var system: String
  }

  struct Row: Codable, Equatable, Sendable {
    var name: String
    var value: String
  }

  struct Pending: Codable, Equatable, Sendable {
    var record: String
    var kind: String
    var askId: String?
    var name: String?
    var at: Date
    var inFlight: Bool
  }

  struct MacSeen: Codable, Equatable, Sendable {
    var deployment: String
    var reportedAt: Date
    var actions: [String]
  }

  struct Line: Codable, Equatable, Sendable {
    var at: Date
    var source: String
    var name: String
    var detail: String
    var askId: String?
  }

  var sentAt: Date
  var versions: Versions
  var status: [Row]
  var outbox: [Pending]
  var retryCaption: String
  var lastSendFailure: LastSendFailure?
  var macs: [MacSeen]
  var log: [Line]
  /// How many of the log's oldest lines were left out to fit `byteLimit`.
  var logLeftOut = 0

  /// The most the bundle takes as JSON, well inside a CloudKit record's 1 MB.
  static let byteLimit = 48_000
  /// The log's last lines it starts from, and how long one line's detail may be.
  static let logLines = 200
  static let detailLimit = 300

  static func pending(_ records: [Outgoing], busy: Set<String>) -> [Pending] {
    records.map { outgoing in
      switch outgoing {
      case .answer(let answer):
        return Pending(
          record: answer.id, kind: "answer", askId: answer.askId, name: nil, at: answer.at,
          inFlight: busy.contains(answer.id))
      case .event(let event):
        return Pending(
          record: event.id, kind: "event", askId: nil, name: event.name, at: event.at,
          inFlight: busy.contains(event.id))
      }
    }
  }

  /// The log's last `logLines` lines, each detail cut to `detailLimit`; an answer's words left out.
  static func lines(_ log: [LogLine]) -> [Line] {
    log.suffix(logLines).map { line in
      Line(
        at: line.at, source: line.source, name: line.name, detail: String(line.detail.prefix(detailLimit)),
        askId: line.askId)
    }
  }

  /// The bundle as JSON (sorted keys, ISO 8601 dates), its oldest log lines left out until it fits `byteLimit`.
  func capped() -> (bundle: DiagnosticsBundle, json: String) {
    var bundle = self
    while true {
      let json = bundle.encoded()
      if json.utf8.count <= Self.byteLimit || bundle.log.isEmpty { return (bundle, json) }
      let drop = max(1, bundle.log.count / 4)
      bundle.log.removeFirst(drop)
      bundle.logLeftOut += drop
    }
  }

  func encoded() -> String {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
    encoder.dateEncodingStrategy = .iso8601
    return (try? encoder.encode(self)).flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
  }

  /// One line for the orchestrator's event and the Mac's log: iCloud's account, the outbox, the last failed save.
  var headline: String {
    let account = status.first { $0.name == "cloudKitAccount" }?.value ?? "unknown"
    let flying = outbox.filter(\.inFlight).count
    var parts = ["iCloud \(account)", "outbox \(outbox.count) pending, \(flying) in flight"]
    if let last = lastSendFailure { parts.append("last save failed: \(last.failure.tag)") }
    parts.append("app \(versions.app) (\(versions.build)), iOS \(versions.system)")
    return parts.joined(separator: "; ")
  }
}

/// Where the diagnostics go, and what the button says on the way.
enum DiagnosticsSend {
  static let action = "diagnostics"
  static let title = "Send diagnostics"
  static let subtext =
    "Sends the app's state to your bosun orchestrator so it can tell what is happening."
  static let shareTitle = "Share diagnostics…"
  static let copyTitle = "Copy diagnostics"
  /// How long the button waits for a Mac to take the command before it offers to share or copy instead.
  static let claimWait: TimeInterval = 120
  /// How long a claimed command may run before the phone gives up on it: the relay's own limit, and a minute for
  /// its result to come back.
  static let finishWait: TimeInterval = claimWait + RelayEngine.commandTimeout + 60

  /// Where a send stands, and the text it sent or offers to share or copy.
  struct Progress: Equatable, Sendable {
    var state: State = .idle
    var text = ""
  }

  /// The Mac to send to: of those whose relay takes `diagnostics`, the one that reported last. nil: none does.
  static func target(_ macs: [MacRecord]) -> MacRecord? {
    macs.filter { $0.status.actions.contains(action) }.max { $0.reportedAt < $1.reportedAt }
  }

  /// Why there is no Mac to send to, for the button's line.
  static func noTarget(_ macs: [MacRecord]) -> String {
    macs.isEmpty
      ? "No Mac has reported to this phone yet."
      : "No Mac's relay takes diagnostics yet: it needs a newer relay. Share or copy them instead."
  }

  enum State: Equatable, Sendable {
    case idle
    /// The command's save to iCloud is under way.
    case saving
    /// Saved; the Mac has not finished it (requested or running).
    case waiting(mac: String)
    case delivered(mac: String)
    /// It did not get through; `reason` says why. Share and copy are offered.
    case failed(reason: String)
  }

  /// The state a command's record shows: done is delivered, failed or expired is failed with the Mac's words,
  /// anything else is still waiting, unless it waited `claimWait` already.
  static func state(of command: Command, mac: String, waited: TimeInterval) -> State {
    switch command.state {
    case .done: return .delivered(mac: mac)
    case .failed, .expired, .cancelled:
      let words = command.result.isEmpty ? command.state.rawValue : command.result
      return .failed(reason: "\(mac) didn't take them: \(words).")
    case .requested where waited >= claimWait:
      return .failed(reason: "\(mac) hasn't picked them up yet; its relay may be off or asleep.")
    case .running where waited >= finishWait:
      return .failed(reason: "\(mac) took them but hasn't said how it went.")
    case .requested, .running: return .waiting(mac: mac)
    }
  }

  static func buttonTitle(_ state: State) -> String {
    switch state {
    case .saving: "Sending…"
    case .waiting: "Waiting for the Mac…"
    case .failed: "Send diagnostics again"
    case .idle, .delivered: title
    }
  }

  static func line(_ state: State) -> String? {
    switch state {
    case .idle, .saving: nil
    case .waiting(let mac): "Sent to iCloud; waiting for \(mac) to take them."
    case .delivered(let mac): "Delivered: \(mac) handed them to its orchestrator."
    case .failed(let reason): reason
    }
  }

  static func busy(_ state: State) -> Bool {
    switch state {
    case .saving, .waiting: true
    case .idle, .delivered, .failed: false
    }
  }

  /// Share and copy are offered once it did not get through.
  static func offersFallback(_ state: State) -> Bool {
    if case .failed = state { return true }
    return false
  }
}
