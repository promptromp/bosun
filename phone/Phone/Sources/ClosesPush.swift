import CloudKit
import UIKit

/// The closes push (`bosun-closes-silent-v1`, `la-update path=closes`): a Mac saved its Closes record, so a request it
/// closed leaves the Lock Screen card and Notification Center without the app being opened.
extension CardBackground {
  /// The reads and the card's move may take this long, and the event's upload `uploadBudget` more: iOS allows a
  /// background push about 30 seconds.
  static let closesBudget: Double = 15
  static let uploadBudget: Double = 8
  /// How long the reads (the requests, the Macs' records) may take.
  static let closesFetch: Double = 4

  /// Reads the Macs' records (`pushed`, the Closes record the push named, by its id), writes the closed map whole,
  /// removes the closed requests' notifications and moves the card off a closed request
  /// (`CardControl.refreshReporting`), then calls `done` once, on the main queue, with what the read found: new
  /// data, no data, or failed.
  static func closesPush(
    _ pushed: CKRecord.ID?, appState: Int, done: @escaping (UIBackgroundFetchResult) -> Void
  ) {
    let handler = UncheckedBox(done)
    Task.detached {
      let result = await closes(pushed, appState: appState)
      DispatchQueue.main.async { handler.value(result.fetchResult) }
    }
  }

  /// The push's work within its budgets, so the completion handler is always called in time. The result is the
  /// read's alone: a slow upload of the event (queued in the outbox first, so the app sends it later) never turns it
  /// into a failure. With something newly closed, Waiting is told (`bosunAsksChanged`), for an app in front.
  static func closes(_ pushed: CKRecord.ID?, appState: Int) async -> BackgroundResult {
    let refreshed = await withTimeout(closesBudget) {
      await CardControl.refreshReporting(path: "closes", fetch: closesFetch, pushed: pushed)
    }
    guard let refreshed else {
      Recorder.note("la-update", "path=closes result=timeout budget=\(Int(closesBudget))", source: Source.app)
      return ClosesOutcome.timedOut.result
    }
    let (detail, outcome) = refreshed
    if outcome.added > 0 {
      await MainActor.run { NotificationCenter.default.post(name: .bosunAsksChanged, object: nil) }
    }
    let line = "\(detail) record=\(pushed?.recordName ?? "nil") appState=\(appState)"
    let event = Recorder.event("la-update", line, source: Source.app)
    _ = await withTimeout(uploadBudget) { () -> Bool? in
      await Recorder.upload([event], source: Source.app)
      return true
    }
    return outcome.result
  }
}

extension BackgroundResult {
  var fetchResult: UIBackgroundFetchResult {
    switch self {
    case .newData: return .newData
    case .noData: return .noData
    case .failed: return .failed
    }
  }
}
