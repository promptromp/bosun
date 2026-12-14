// How a pass's store calls become the relay's health: only a call that succeeded reached iCloud, a refused one
// (`.other`) is `storeFailed` until that work's calls succeed again, and `lastGoodPoll` moves only on a pass with no
// store error of any kind.
import Foundation

extension RelayPass {
  mutating func reachedStore() {
    reached = true
    if let work { reachedWork.insert(work) }
  }

  /// A record's own error: `.changed` (another writer) or `.other` (iCloud refused it).
  mutating func storeFailed(_ error: StoreError) {
    storeErrored = true
    if case .other = error, let work { refusedWork.insert(work) }
  }
}

extension RelayEngine {
  /// A pass that no throttle, network or account error ended.
  func settleStore(now: Date) {
    let cleared = pass.reachedWork.subtracting(pass.refusedWork)
    refusedWork = refusedWork.subtracting(cleared).union(pass.refusedWork)
    // The store answered, so the network is back.
    if pass.reached { schedule.succeeded() }
    if !refusedWork.isEmpty {
      storeHealth = .storeFailed
    } else if pass.reached {
      storeHealth = .ok
    }
    guard pass.reached, !pass.storeErrored else { return }
    lastGoodPoll = now
    // A fully good pass: nothing failed in it, and no earlier failure still stands.
    if !pass.errored && health == .ok {
      lastError = nil
      loggedErrors = []
    }
  }

  /// Logs a change of health since `old`, the health before the tick, with how long `old` held.
  func logHealth(from old: RelayHealth) {
    let new = health
    guard new != old else { return }
    let now = clock.now()
    let cause = new == .ok ? nil : lastError
    log.line(HealthLog.changed(to: new, from: old, since: healthSince, cause: cause, at: now))
    healthSince = now
  }
}
