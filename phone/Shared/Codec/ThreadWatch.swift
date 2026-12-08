// How often an open item page (From you) reads its Mac again. The Mac record has no push, so without this a reply
// from bosun, or your own reply's progress, showed only once you left the page (task:2026-12-08/2mr6nc). Often while
// a reply of yours is on its way or the thread just changed, then slower once it has been quiet a while; the page's
// loop stops when it closes or the app leaves the front.
import Foundation

enum ThreadWatch {
  /// While a reply is on its way: the relay takes commands every 10 seconds and reports right after.
  static let replying: TimeInterval = 5
  /// While the thread changed lately: bosun's answer tends to follow within a minute or two.
  static let lively: TimeInterval = 10
  /// After `quietAfter` with no change.
  static let quiet: TimeInterval = 30
  static let quietAfter: TimeInterval = 300

  /// Seconds before the next read. `sinceChange`: since the page opened or the item last changed.
  static func delay(replyOnItsWay: Bool, sinceChange: TimeInterval) -> TimeInterval {
    if replyOnItsWay { return replying }
    return sinceChange < quietAfter ? lively : quiet
  }
}
