// The engine's check of the ids it names iCloud records with (RecordName.swift): an ask whose id can't name one is
// dropped, and a Mac whose id can't is misconfigured, with nothing saved or polled for it.
import Foundation

extension RelayEngine {
  static let askIdProblem = "an ask id can't name an iCloud record"
  static let macIdProblem = "this Mac's id can't name an iCloud record: use letters, digits, - and _"

  /// The report's Mac id, or the one the relay falls back to, can't name a record.
  var macIdRefused: Bool { reportMacRefused || !RecordName.validMac(deployment) }

  /// False, with the reason in `lastError`, for a report whose Mac id can't name a record; the id is not kept.
  func acceptMacId(_ id: String) -> Bool {
    reportMacRefused = !RecordName.validMac(id)
    if reportMacRefused { noteError(Self.macIdProblem) }
    return !reportMacRefused
  }
}
