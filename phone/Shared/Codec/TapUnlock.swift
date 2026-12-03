import Foundation

/// Counts taps on a row: `taps` taps within `window` seconds of the first one trigger it
/// (the Settings Version row's seven taps). A longer pause restarts the count.
struct TapUnlock: Sendable {
  let taps: Int
  let window: TimeInterval
  private var tapCount = 0
  private var first = Date.distantPast

  init(taps: Int = 7, window: TimeInterval = 3) {
    self.taps = taps
    self.window = window
  }

  /// True on the tap that completes the run; the count then starts over.
  mutating func tap(at now: Date) -> Bool {
    if tapCount == 0 || now.timeIntervalSince(first) > window {
      tapCount = 0
      first = now
    }
    tapCount += 1
    guard tapCount >= taps else { return false }
    tapCount = 0
    return true
  }
}
