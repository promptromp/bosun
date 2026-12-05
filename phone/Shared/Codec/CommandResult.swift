// What the phone shows after "Failed: " for a command the relay ran: the exit status's meaning for that command,
// never bosun's standard error, whose last line can hold a window's screen (a traceback, a pasted message). A run
// without an exit status keeps the runner's own words ("timed out after 120 s", "killed by signal 9",
// "couldn't start: ..."), which are the relay's, not bosun's.
import Foundation

enum CommandResult {
  /// The result for a run that did not exit 0.
  static func failure(_ action: CommandAction, _ result: RunResult) -> String {
    guard let code = result.exit else { return result.lastErrorLine }
    return "\(meaning(action, code)) (exit \(code))"
  }

  /// What exit `code` means for `action`'s bosun command; the commands' own `# Usage:` headers are the source.
  static func meaning(_ action: CommandAction, _ code: Int32) -> String {
    if code == 2 { return "bosun refused the command's arguments" }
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
}
