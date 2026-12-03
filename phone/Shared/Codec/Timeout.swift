// A timeout race that returns at its deadline.
import Foundation

/// Returns `op`'s value, or nil when `seconds` pass first. Unlike a task group, it returns
/// at the deadline even if `op` ignores cancellation (it is cancelled and left to finish).
func withTimeout<T: Sendable>(_ seconds: Double, _ op: @escaping @Sendable () async -> T?) async -> T? {
  let once = Once<T?>()
  return await withCheckedContinuation { (continuation: CheckedContinuation<T?, Never>) in
    once.set(continuation)
    let work = Task {
      let value = await op()
      once.resume(value)
    }
    Task {
      try? await Task.sleep(nanoseconds: UInt64(max(0, seconds) * 1_000_000_000))
      once.resume(nil)
      work.cancel()
    }
  }
}

/// Resumes a continuation exactly once, from whichever side gets there first.
final class Once<T: Sendable>: @unchecked Sendable {
  private let lock = NSLock()
  private var continuation: CheckedContinuation<T, Never>?

  func set(_ newContinuation: CheckedContinuation<T, Never>) {
    lock.lock()
    continuation = newContinuation
    lock.unlock()
  }

  func resume(_ value: T) {
    lock.lock()
    let pendingContinuation = continuation
    continuation = nil
    lock.unlock()
    pendingContinuation?.resume(returning: value)
  }
}
