// Forgetting a Mac: any row of the Macs tab, green or grey, leaves the list and iCloud, and stays away until the
// Mac reports or sends a request after the forget. A Mac whose relay still runs writes its record again with its
// next report, so only a dead one really goes.
import Foundation

enum MacForget {
  /// How long a forget is kept: by then no record or request of the Mac is fetched any more.
  static let kept: TimeInterval = 30 * 86_400

  /// Every Mac record whose name, cleaned as the Mac cleans `--deployment`, is the row's.
  static func recordNames(_ deployment: String, macs: [MacRecord]) -> [String] {
    macs.filter { Deployment.clean($0.deployment) == deployment }.map { MacRecord.recordName($0.deployment) }
  }

  /// The Macs to show: a forgotten Mac's records stay hidden unless they report after the forget, since a
  /// query can still return a record just deleted, and the demo's Macs come back at every load. `forgotten`
  /// is when each cleaned name was forgotten.
  static func visible(_ macs: [MacRecord], forgotten: [String: Date]) -> [MacRecord] {
    macs.filter { mac in
      guard let at = forgotten[Deployment.clean(mac.deployment)] else { return true }
      return mac.reportedAt > at
    }
  }

  /// The rows to show: a forgotten row stays hidden while its newest report and its newest request are older
  /// than the forget, so a Mac known only from its requests goes too.
  static func visibleRows(_ rows: [MacRow], forgotten: [String: Date]) -> [MacRow] {
    rows.filter { row in
      guard let at = forgotten[row.deployment] else { return true }
      let newest = [row.record?.reportedAt, row.lastRequest].compactMap { $0 }.max()
      return newest.map { $0 > at } ?? false
    }
  }

  /// The forgets as the App Group keeps them: ISO 8601 text by cleaned name.
  static func stored(_ forgotten: [String: Date]) -> [String: String] { forgotten.mapValues(ISO.format) }

  /// The kept forgets back: an entry that doesn't read as a date, or is older than `kept`, is left out.
  static func loaded(_ stored: [String: String], now: Date) -> [String: Date] {
    stored.compactMapValues(ISO.parse).filter { now.timeIntervalSince($0.value) <= kept }
  }

  static func title(_ name: String) -> String { "Forget \(name)?" }

  /// `live`: the Mac reports now (its row is green), so it is back within the relay's longest gap between reports.
  static func message(_ name: String, live: Bool) -> String {
    live
      ? "\(name) is reporting now, so it comes back with its next report, within 5 minutes. To keep it away, "
        + "turn its relay off on that Mac."
      : "\(name) leaves this list and iCloud. It comes back if it reports or sends a request again."
  }

  static let action = "Forget"
  static let pageAction = "Forget This Mac"
}
