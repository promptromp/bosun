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

  /// The result for a run that did not exit 0. A schedule change bosun refused says why in bosun's own words
  /// (`bosun settings set --json`'s error object on standard output, such as the Mac's password), so that the
  /// phone can say it.
  static func failure(_ action: CommandAction, _ result: RunResult) -> String {
    guard let code = result.exit else { return result.lastErrorLine }
    if action == .schedule, code == 1, let reason = settingsRefusal(result.stdout) {
      return "\(reason) (exit \(code))"
    }
    return "\(meaning(action, code)) (exit \(code))"
  }

  /// The longest refusal kept, as the runner keeps a line of its own.
  static let refusalLimit = 300

  /// `{"contract": 1, "error": "<why>"}`, the object `bosun settings set --json` prints when it refuses: the reason
  /// on one line, cut at `refusalLimit`; nil for anything else.
  static func settingsRefusal(_ stdout: Data) -> String? {
    guard
      let object = (try? JSONSerialization.jsonObject(with: stdout)) as? [String: Any],
      object["contract"] as? Int == 1, let error = object["error"] as? String
    else { return nil }
    let line = error.split(whereSeparator: \.isNewline).joined(separator: " ")
      .trimmingCharacters(in: .whitespaces)
    return line.isEmpty ? nil : String(line.prefix(refusalLimit))
  }

  /// What exit `code` means for `action`'s bosun command; the commands' own `# Usage:` headers are the source.
  static func meaning(_ action: CommandAction, _ code: Int32) -> String {
    if code == 2 { return "bosun refused the command's arguments" }
    if action == .compose { return composeMeaning(code) }
    return knownMeaning(action, code) ?? "bosun's \(action.rawValue) failed"
  }

  /// The exits a command's usage names, other than 2 and compose's.
  private static func knownMeaning(_ action: CommandAction, _ code: Int32) -> String? {
    switch (action, code) {
    case (.diagnostics, 4): return "bosun refused the diagnostics"
    case (.diagnostics, 5): return "kept on the Mac, but its orchestrator couldn't be told"
    case (.message, 1): return "not delivered: the window is busy, waiting for you, or gone"
    case (.refresh, 3): return "a window is waiting for you or being typed in; try again later"
    case (.refresh, 4):
      return "refreshed, but a window started a new conversation and missed the update's prompt"
    case (.refresh, 5): return "a window did not start"
    case (.stop, 3): return "the wait for busy windows ran out; nothing was stopped"
    case (.start, 1): return "the morning start's job is not loaded, or launchd would not start it"
    case (.schedule, 1): return "bosun refused the setting"
    default: return nil
    }
  }

  /// `bosun phone compose`'s exits (docs/design/phone-relay.md, "Compose on the phone").
  private static func composeMeaning(_ code: Int32) -> String {
    switch code {
    case 1: "the Mac's ledger takes no writes right now (an update); send it again in a minute"
    case 3: "the item is gone, or was not sent from the phone"
    case 4: "bosun refused the text"
    case 5: "bosun couldn't keep the photos; send it again"
    default: "bosun's compose failed"
    }
  }
}
