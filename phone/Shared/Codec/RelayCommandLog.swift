// The relay's log of its commands: when each was requested (iCloud's creation date), claimed and finished, one line
// each, so that a slow "Sent" or "Running" on the phone can be read later in the relay's launchd log
// (`relay.launchd.out` in bosun's logs folder). Never a message's text, only ids, actions, times and results.
import Foundation

/// Where the engine writes its log lines.
protocol RelayLog: Sendable {
  func line(_ text: String)
}

/// The relay's own log: its standard error, which launchd writes to `relay.launchd.out`, with the prefix of the
/// relay's other lines there (RelayMain's setup problems).
struct StandardErrorLog: RelayLog {
  func line(_ text: String) {
    FileHandle.standardError.write(Data(("bosun relay: " + text + "\n").utf8))
  }
}

/// The lines, pure: every date is passed in.
enum CommandLog {
  /// Claimed: when the phone's record was created, and how long the relay took to claim it.
  static func claimed(_ command: Command, requested: Date, at: Date) -> String {
    "\(head(command, at)): requested \(ISO.format(requested)), claimed \(seconds(at, after: requested)) later"
  }

  /// A command's state and result, as the phone reads them.
  typealias Outcome = (state: CommandState, result: String)

  /// Finished after a claim: the outcome the phone reads, and how long bosun took since the claim.
  static func finished(_ command: Command, _ outcome: Outcome, claimed: Date, at: Date) -> String {
    let took = seconds(at, after: claimed)
    return "\(head(command, at)): \(outcome.state.rawValue) (\(outcome.result)), \(took) after the claim"
  }

  /// Finished without a claim: expired, or refused before it ran.
  static func unclaimed(_ command: Command, _ outcome: Outcome, requested: Date, at: Date) -> String {
    let what = "\(outcome.state.rawValue) without running (\(outcome.result))"
    return "\(head(command, at)): requested \(ISO.format(requested)), \(what)"
  }

  /// A finish that reached iCloud a second or more after bosun ended (iCloud unreachable, or the relay restarted
  /// in between): the phone saw the outcome only then. Nil for one that landed at once.
  static func landedLate(_ command: Command, at: Date) -> String? {
    guard let ended = command.finishedAt, at.timeIntervalSince(ended) >= 1 else { return nil }
    return "\(head(command, at)): its outcome reached iCloud \(seconds(at, after: ended)) after bosun ended"
  }

  private static func head(_ command: Command, _ at: Date) -> String {
    "\(ISO.format(at)) command \(command.commandId) \(command.action.rawValue)"
  }

  private static func seconds(_ date: Date, after start: Date) -> String {
    "\(Int(max(0, date.timeIntervalSince(start)).rounded())) s"
  }
}
