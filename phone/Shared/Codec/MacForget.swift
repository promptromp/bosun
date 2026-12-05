// Forgetting a Mac: a grey one leaves the Macs list and iCloud. A Mac whose relay still runs writes its record
// again with its next report, so only a dead one really goes.
import Foundation

enum MacForget {
  /// Only a Mac with a report that is not fresh, and no request in the fetch window: its requests would keep
  /// the row listed (`MacRows.build`), so Forget would seem to do nothing.
  static func allowed(_ row: MacRow) -> Bool {
    row.record != nil && !row.fresh && row.lastRequest == nil
  }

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

  static func title(_ name: String) -> String { "Forget \(name)?" }

  static func message(_ name: String) -> String {
    "\(name) leaves this list and iCloud. If its relay is still running, it comes back with its next report."
  }

  static let action = "Forget"
  static let pageAction = "Forget This Mac"
}
