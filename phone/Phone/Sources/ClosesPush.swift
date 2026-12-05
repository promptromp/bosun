import CloudKit
import UIKit

/// The closes push (`bosun-closes-silent-v1`, `la-update path=closes`): a Mac saved its Closes record, so a request it
/// closed leaves the Lock Screen card and Notification Center without the app being opened.
extension CardBackground {
  /// The whole of it may take this long; iOS allows a background push about 30 seconds.
  static let closesBudget: Double = 20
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

  /// The push's work within `closesBudget`, so the completion handler is always called in time.
  static func closes(_ pushed: CKRecord.ID?, appState: Int) async -> BackgroundResult {
    let outcome: ClosesOutcome? = await withTimeout(closesBudget) {
      let (detail, closes) = await CardControl.refreshReporting(
        path: "closes", fetch: closesFetch, pushed: pushed)
      let line = "\(detail) record=\(pushed?.recordName ?? "nil") appState=\(appState)"
      await Recorder.upload([Recorder.event("la-update", line, source: Source.app)], source: Source.app)
      return closes
    }
    guard let outcome else {
      Recorder.note("la-update", "path=closes result=timeout budget=\(Int(closesBudget))", source: Source.app)
      return ClosesOutcome.timedOut.result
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
