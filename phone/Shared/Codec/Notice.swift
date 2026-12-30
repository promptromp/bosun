// A notice from bosun (docs/design/phone.md, "Notices"): it tells me something and asks nothing, such as an approval
// typed in a window that waited for nothing. bosun's report sends it as a dialog at the Mac (category `ASK_AT_MAC`),
// which keeps every answer refused (`Ask.needsMac`), and the phone knows it by its id, `notice:<window>:<version>`,
// everywhere (the notification and the Lock Screen card have only the id). Only its words differ: what it speaks of
// is answered on the phone, so nothing says it needs the Mac.
import Foundation

enum Notice {
  /// The start of every notice's id (bosun's `phone_ids.notice_id`).
  static let idPrefix = "notice:"

  static func isNotice(_ askId: String) -> Bool { askId.hasPrefix(idPrefix) }

  /// What its card, its page and the Lock Screen card say where another request has its answers.
  static let label = "For your information"
  /// The line under it on its page.
  static let pageLine = "Nothing to answer on this one. The items it counts are on the Waiting list."

  /// Its card's words: all of what bosun says (which words, which window, how many wait), else the short form.
  static func words(_ ask: Ask) -> String? {
    [ask.body, ask.effect].map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.first { !$0.isEmpty }
  }

  /// Whether a response to a notification opens the Waiting list: a tap on a notice's (`opened`), never its being
  /// cleared. Another request's tap opens the app where it was left.
  static func opensWaiting(askId: String, opened: Bool) -> Bool { opened && isNotice(askId) }

  /// How a closed notice reads in History, nil for any other request or outcome. bosun closes a notice once an item it
  /// counts is answered, on the phone or at the Mac, so "closed on <Mac>" would be wrong as often as right; and one
  /// this phone saw no end of (`.ended`) had nothing to answer here.
  static func outcome(_ askId: String, _ outcome: Outcome) -> String? {
    guard isNotice(askId) else { return nil }
    switch outcome {
    case .closedOnMac, .ended: return "no longer needed"
    case .answered, .dismissed, .expired: return nil
    }
  }
}
