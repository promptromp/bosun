// The card's changes, one at a time per process.
import Foundation

/// Card changes run one at a time per process, in order (an actor alone is re-entrant at
/// every await: a refresh fetching CloudKit would let another change interleave).
actor CardGate {
  static let shared = CardGate()
  private var busy = false
  private var waiters: [CheckedContinuation<Void, Never>] = []

  func run<T: Sendable>(_ op: @Sendable () async -> T) async -> T {
    if busy {
      await withCheckedContinuation { waiters.append($0) }
    } else {
      busy = true
    }
    let value = await op()
    if waiters.isEmpty { busy = false } else { waiters.removeFirst().resume() }
    return value
  }
}
