// What the phone shows after "Failed: " for a command the relay ran: the exit status's meaning for that command,
// never bosun's standard error, whose last line can hold a window's screen (a traceback, a pasted message). A run
// without an exit status keeps the runner's own words ("timed out after 120 s", "killed by signal 9",
// "couldn't start: ..."), which are the relay's, not bosun's.
import Foundation

enum CommandResult {
  /// A message a busy agent queued, to take when its turn ends: `bosun send`'s "delivery: queued" line.
  static let queued = "queued"
  static let ok = "ok"

  /// The result for a run that exited 0: for a message, whether its window took it or queued it (the last line of
  /// `bosun send`'s standard output under the relay); for a compose, what bosun filed (`ComposeAnswer`); "ok" for
  /// everything else, and for a send or a compose whose output does not say.
  static func success(_ action: CommandAction, _ result: RunResult) -> String {
    if action == .compose { return ComposeAnswer.parse(result.stdout)?.result ?? ok }
    guard action == .message else { return ok }
    let lines = (String(bytes: result.stdout, encoding: .utf8) ?? "").split(whereSeparator: \.isNewline)
    return lines.last { !$0.trimmingCharacters(in: .whitespaces).isEmpty } == "delivery: queued" ? queued : ok
  }

  /// The result for a run that did not exit 0.
  static func failure(_ action: CommandAction, _ result: RunResult) -> String {
    guard let code = result.exit else { return result.lastErrorLine }
    return "\(meaning(action, code)) (exit \(code))"
  }

  /// What exit `code` means for `action`'s bosun command; the commands' own `# Usage:` headers are the source.
  static func meaning(_ action: CommandAction, _ code: Int32) -> String {
    if code == 2 { return "bosun refused the command's arguments" }
    if action == .compose { return composeMeaning(code) }
    switch (action, code) {
    case (.message, 1): return "not delivered: the window is busy, waiting for you, or gone"
    case (.refresh, 3): return "a window is waiting for you or being typed in; try again later"
    case (.refresh, 4):
      return "refreshed, but a window started a new conversation and missed the update's prompt"
    case (.refresh, 5): return "a window did not start"
    case (.stop, 3): return "the wait for busy windows ran out; nothing was stopped"
    case (.start, 1): return "the morning start's job is not loaded, or launchd would not start it"
    case (.schedule, 1): return "bosun refused the setting"
    default: return "bosun's \(action.rawValue) failed"
    }
  }

  /// `bosun phone compose`'s exits (docs/design/phone-relay.md, "Compose on the phone").
  private static func composeMeaning(_ code: Int32) -> String {
    switch code {
    case 1: "the Mac's ledger takes no writes right now (an update); send it again in a minute"
    case 3: "the item is gone, or was not sent from the phone"
    case 4: "bosun refused the text"
    default: "bosun's compose failed"
    }
  }
}
