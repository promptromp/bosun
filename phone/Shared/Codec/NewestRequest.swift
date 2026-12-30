// The one rule for "the newest request", which Siri reads and answers and the Lock Screen card shows
// (docs/design/phone.md, "Notices"; task:2026-12-30/rnkgy5).
import Foundation

enum NewestRequest {
  /// The newest of `asks`; when that is a notice, which asks nothing, the newest that takes an answer from the phone
  /// (`Ask.takesAnswer`), and the notice when none does. `waits`: whether one still waits, for a caller whose `asks`
  /// may hold requests already answered.
  static func pick(_ asks: [Ask], waits: (Ask) -> Bool = { _ in true }) -> Ask? {
    guard let newest = latest(asks), newest.isNotice else { return latest(asks) }
    return latest(asks.filter { $0.takesAnswer && waits($0) }) ?? newest
  }

  private static func latest(_ asks: [Ask]) -> Ask? { asks.max { $0.sentAt < $1.sentAt } }
}
