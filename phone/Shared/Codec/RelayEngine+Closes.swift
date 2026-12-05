// The Closes record (Closes.swift): saved in the report's pass, right after `RelayAsks.closing` changed the closed set,
// before the Mac record, so the phone's silent subscription on it fires for a close at once. When to save is the
// codec's (`RelayAsks.closesDue`); this only makes the call.
import Foundation

extension RelayEngine {
  /// Saves `state.closed` as this Mac's Closes record when the set changed since the last save. A failed save leaves
  /// it due, for the next report; only a save that landed is remembered.
  func saveClosesIfDue(now: Date) async {
    guard RelayAsks.closesDue(state, now: now) else { return }
    let closes = MacCloses(deployment: deployment, savedAt: now, closed: state.closed)
    let saved = await reach("saving the closes record") { try await self.store.saveCloses(closes) }
    guard case .success = saved else { return }
    update { $0.closesSaved = closes.closed }
  }
}
