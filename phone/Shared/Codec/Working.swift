import Foundation

/// One window's line in the Working section: what it is doing, or what it waits on.
struct WorkingRow: Equatable, Sendable {
  enum Reading: Equatable, Sendable {
    case working(doing: String?)
    case waitsOnYou(askId: String)
    case waitsSnoozed
    case waitsAtMac
  }

  var deployment: String
  var window: String
  var reading: Reading
  var since: Date
  /// When the Mac last reported, if that is too long ago for the row to read as current; nil when fresh.
  var asOf: Date?
}

struct WorkingList: Equatable, Sendable {
  var rows: [WorkingRow]
  var idle: Int
  var working: Int
  /// Whether any Mac reported any window's activity at all.
  var reported: Bool
}

enum WorkingRule {
  /// The working windows by `since` (newest first), then the waiting ones the same way; idle windows are counted.
  static func list(macs: [MacRecord], shown: [Ask], snoozed: [Ask], now: Date) -> WorkingList {
    var working: [WorkingRow] = []
    var waiting: [WorkingRow] = []
    var idle = 0
    var reported = false
    for mac in macs {
      let deployment = Deployment.clean(mac.deployment)
      let asOf = MacFreshness.fresh(reportedAt: mac.reportedAt, now: now) ? nil : mac.reportedAt
      for entry in mac.status.activity {
        reported = true
        let window = WindowName.clean(entry.window)
        func row(_ reading: WorkingRow.Reading) -> WorkingRow {
          WorkingRow(
            deployment: deployment, window: window, reading: reading, since: entry.since, asOf: asOf)
        }
        switch entry.state {
        case .idle: idle += 1
        case .working: working.append(row(.working(doing: entry.doing)))
        case .waiting:
          waiting.append(row(waitingReading(deployment, window, shown: shown, snoozed: snoozed)))
        }
      }
    }
    return WorkingList(
      rows: newestFirst(working) + newestFirst(waiting), idle: idle, working: working.count,
      reported: reported)
  }

  private static func newestFirst(_ rows: [WorkingRow]) -> [WorkingRow] {
    rows.sorted { $0.since > $1.since }
  }

  private static func waitingReading(
    _ deployment: String, _ window: String, shown: [Ask], snoozed: [Ask]
  ) -> WorkingRow.Reading {
    func matches(_ ask: Ask) -> Bool {
      Deployment.clean(ask.deployment) == deployment && WindowName.clean(ask.window) == window
    }
    if let newest = shown.filter(matches).max(by: { $0.sentAt < $1.sentAt }) {
      return .waitsOnYou(askId: newest.askId)
    }
    return snoozed.contains(where: matches) ? .waitsSnoozed : .waitsAtMac
  }
}
