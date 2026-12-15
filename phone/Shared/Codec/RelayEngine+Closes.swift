// The Closes record (Closes.swift): saved in the report's pass, right after `RelayAsks.closing` changed the closed set,
// before the Mac record, so the phone's silent subscription on it fires for a close at once; and again after the Mac
// record when that lists a late answer, so the phone wakes to read it. When to save is the codec's
// (`RelayAsks.closesDue`, `RelayAsks.lateClosesDue`); this only makes the call.
import Foundation

extension RelayEngine {
  /// Saves `state.closed` as this Mac's Closes record when the set changed since the last save. A failed save leaves
  /// it due, for the next report; only a save that landed is remembered.
  func saveClosesIfDue(now: Date) async {
    guard RelayAsks.closesDue(state, now: now) else { return }
    await saveCloses(now: now)
  }

  /// After the Mac record: when it lists a late answer that no Closes save has followed, saves the Closes record again
  /// (the same closed set, a new `savedAt`), so that the phone's silent subscription fires and the phone reads the Mac
  /// record's `missed`.
  func saveLateClosesIfDue(now: Date) async {
    guard RelayAsks.lateClosesDue(state) else { return }
    await saveCloses(now: now)
  }

  /// A save that landed covers the closed set and every late answer the last saved Mac record lists.
  private func saveCloses(now: Date) async {
    let closes = MacCloses(deployment: deployment, savedAt: now, closed: state.closed)
    let saved = await reach("saving the closes record") { try await self.store.saveCloses(closes) }
    guard case .success = saved else { return }
    update {
      $0.closesSaved = closes.closed
      $0.lateSaved = $0.lateInMac
    }
  }
}
