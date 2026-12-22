import Foundation

/// One window's line in the Working section: what it is doing, or what it waits on.
struct WorkingRow: Equatable, Sendable {
  enum Reading: Equatable, Sendable {
    case working(doing: String?)
    case waitsOnYou(askId: String)
    case waitsSnoozed
    case waitsAtMac
    /// The Mac says it waits, and the phone could not read the requests to say on what.
    case waitingUnknown
    /// Its agent ended, in the Mac's words ("agent exited 10:21 (status 0)"); nil when it sent none.
    case exited(words: String?)
  }

  var deployment: String
  var window: String
  var reading: Reading
  var since: Date
  /// When the Mac last reported, if that is too long ago for the row to read as current; nil when fresh.
  var asOf: Date?
  /// The Mac's display name from its status (see `MacTitle`); nil when it reports none.
  var macName: String?
}

struct WorkingList: Equatable, Sendable {
  var rows: [WorkingRow]
  var idle: Int
  /// The windows working now, of the Macs whose report is fresh (`MacFreshness`): the headline's count.
  var working: Int
  /// Whether any Mac reported any window's activity at all.
  var reported: Bool
}

enum WorkingRule {
  /// The working windows by `since` (newest first), then the waiting ones and those whose agent exited the same
  /// way; idle windows are counted.
  /// A Mac whose report is older than `WaitingRule.maxAge` is left out whole. `asksRead` is false when the
  /// requests could not be read: a waiting window the phone knows no request of then reads `waitingUnknown`.
  static func list(
    macs: [MacRecord], shown: [Ask], snoozed: [Ask], now: Date, asksRead: Bool = true
  ) -> WorkingList {
    let known = Requests(shown: shown, snoozed: snoozed, read: asksRead)
    var tally = Tally()
    for mac in macs where now.timeIntervalSince(mac.reportedAt) <= WaitingRule.maxAge {
      tally.add(mac, now: now, known: known)
    }
    return WorkingList(
      rows: newestFirst(tally.working) + newestFirst(tally.waiting) + newestFirst(tally.exited),
      idle: tally.idle,
      working: tally.counted, reported: tally.reported)
  }

  private static func newestFirst(_ rows: [WorkingRow]) -> [WorkingRow] {
    rows.sorted { $0.since > $1.since }
  }

  /// What the phone knows of the requests, to say what a waiting window waits on.
  private struct Requests {
    let shown: [Ask]
    let snoozed: [Ask]
    let read: Bool

    func reading(_ deployment: String, _ window: String) -> WorkingRow.Reading {
      func matches(_ ask: Ask) -> Bool {
        Deployment.clean(ask.deployment) == deployment && WindowName.clean(ask.window) == window
      }
      if let newest = shown.filter(matches).max(by: { $0.sentAt < $1.sentAt }) {
        return .waitsOnYou(askId: newest.askId)
      }
      if snoozed.contains(where: matches) { return .waitsSnoozed }
      return read ? .waitsAtMac : .waitingUnknown
    }
  }

  /// The rows and counts so far, one Mac at a time.
  private struct Tally {
    var working: [WorkingRow] = []
    var waiting: [WorkingRow] = []
    var exited: [WorkingRow] = []
    var idle = 0
    /// The working windows of Macs with a fresh report.
    var counted = 0
    var reported = false

    mutating func add(_ mac: MacRecord, now: Date, known: Requests) {
      let fresh = MacFreshness.fresh(reportedAt: mac.reportedAt, now: now)
      let deployment = Deployment.clean(mac.deployment)
      for entry in mac.status.activity {
        reported = true
        let window = WindowName.clean(entry.window)
        func row(_ reading: WorkingRow.Reading) -> WorkingRow {
          WorkingRow(
            deployment: deployment, window: window, reading: reading, since: entry.since,
            asOf: fresh ? nil : mac.reportedAt, macName: mac.status.name)
        }
        switch entry.state {
        case .idle: idle += 1
        case .working:
          working.append(row(.working(doing: entry.doing)))
          if fresh { counted += 1 }
        case .waiting: waiting.append(row(known.reading(deployment, window)))
        case .exited: exited.append(row(.exited(words: entry.doing)))
        }
      }
    }
  }
}
