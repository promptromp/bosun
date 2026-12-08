// The compose circle while a list scrolls (decision:task:2026-12-08/0mtq9a/trmhas): it goes while the list moves
// toward its end, so it never sits over a row being read, and comes back as soon as the scrolling stops or turns back
// toward the top. Pure: the view feeds it the scroll's phase and how far the content moved.
import Foundation

enum CircleOnScroll {
  /// Movement smaller than this (in points) changes nothing: a list settling at its end jitters by a fraction.
  static let threshold = 1.0

  /// Whether the circle shows next. `moving`: the list is dragged or still gliding; `delta`: how far its content moved
  /// since the last reading, positive toward the end.
  static func shown(_ shown: Bool, moving: Bool, delta: Double) -> Bool {
    guard moving else { return true }
    if delta > threshold { return false }
    if delta < -threshold { return true }
    return shown
  }
}
