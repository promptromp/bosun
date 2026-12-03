import Foundation

/// Counts taps on a row: `taps` taps within `window` seconds of the first one trigger it
/// (the Settings Version row's seven taps). A longer pause restarts the count.
struct TapUnlock: Sendable {
    let taps: Int
    let window: TimeInterval
    private var count = 0
    private var first = Date.distantPast

    init(taps: Int = 7, window: TimeInterval = 3) {
        self.taps = taps
        self.window = window
    }

    /// True on the tap that completes the run; the count then starts over.
    mutating func tap(at now: Date) -> Bool {
        if count == 0 || now.timeIntervalSince(first) > window {
            count = 0
            first = now
        }
        count += 1
        guard count >= taps else { return false }
        count = 0
        return true
    }
}
