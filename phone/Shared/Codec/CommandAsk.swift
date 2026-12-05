// A long Bash command on the phone (docs/design/phone-relay.md, "Long commands"): bosun's report sends it as an ask of
// kind `command`, with the whole command beside the cut body. Its record stays at the Mac (`ASK_AT_MAC`), so no
// notification, Lock Screen card, Siri or swipe answers it; only the request's own view shows the whole command and
// answers it, behind Face ID, with `via` set to `CommandAsk.via`, the one answer the relay runs for it.
import Foundation

enum CommandAsk {
  /// The longest command bosun sends whole (`claude_prompts.whole_command`); a longer one stays at the Mac.
  static let limit = 10_000
  /// How the request's view marks its answer; the relay runs no other answer to a command.
  static let via = "in-app-command"
}
