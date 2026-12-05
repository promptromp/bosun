// The relay's loop: a tick of the engine every second (0.5 s leeway), the folder watches, wake and the iCloud
// account's changes, `status.json`, and SIGTERM. Everything it changes is changed on its one serial queue.
import AppKit
import CloudKit
import Foundation

/// SIGTERM, from the start of the run: before the loop exists it just exits 0; after, the loop stops first.
/// Never sooner than `minimumLife` after the start, launchd's ThrottleInterval.
final class Terminator: @unchecked Sendable {
  let queue = DispatchQueue(label: "bosun.relay.loop")
  private let started: Date
  private let minimumLife: TimeInterval
  private let source: DispatchSourceSignal
  /// Touched only on `queue`.
  private var stop: (() -> Void)?

  init(started: Date, minimumLife: TimeInterval) {
    self.started = started
    self.minimumLife = minimumLife
    signal(SIGTERM, SIG_IGN)
    source = DispatchSource.makeSignalSource(signal: SIGTERM, queue: queue)
    source.setEventHandler { [unowned self] in
      if let stop { stop() } else { exit(code: 0) }
    }
    source.resume()
  }

  /// From now on SIGTERM calls `stop`, on the queue.
  func handOver(to stop: @escaping @Sendable () -> Void) {
    queue.async { self.stop = stop }
  }

  /// Runs `then` on the queue once the run is `minimumLife` old.
  func afterMinimumLife(_ then: @escaping @Sendable () -> Void) {
    let left = max(0, minimumLife - Date().timeIntervalSince(started))
    queue.asyncAfter(deadline: .now() + left, execute: then)
  }

  func exit(code: Int32) {
    afterMinimumLife { Darwin.exit(code) }
  }
}

/// Every mutable field is touched only on `queue`, hence `@unchecked Sendable`.
final class RelayLoop: @unchecked Sendable {
  static let interval: DispatchTimeInterval = .seconds(1)
  static let leeway: DispatchTimeInterval = .milliseconds(500)

  let engine: RelayEngine
  let paths: RelayPaths
  let terminator: Terminator
  /// `run --label`, recorded in `status.json` for `status --json`'s Login Items switch.
  let label: String?
  var queue: DispatchQueue { terminator.queue }
  private var timer: DispatchSourceTimer?
  private var watch: FolderWatch?
  /// A watch folder was written to since the last tick began.
  private var watchFired = false
  private var ticking = false
  private var stopping = false
  private var lastWritten: RelayStatus?
  /// Kept for the run's life: the wake observers and the one activity, which allows idle sleep.
  private var observers: [NSObjectProtocol] = []
  private var activity: NSObjectProtocol?

  init(engine: RelayEngine, paths: RelayPaths, terminator: Terminator, label: String?) {
    self.engine = engine
    self.paths = paths
    self.terminator = terminator
    self.label = label
  }

  func start() {
    queue.async { self.begin() }
    terminator.handOver { self.stop() }
  }

  private func begin() {
    activity = ProcessInfo.processInfo.beginActivity(
      options: [.userInitiatedAllowingIdleSystemSleep], reason: "bosun relay")
    observeWakes()
    watch = FolderWatch(queue: queue) { [unowned self] in watchFired = true }
    let timer = DispatchSource.makeTimerSource(queue: queue)
    timer.schedule(deadline: .now(), repeating: Self.interval, leeway: Self.leeway)
    timer.setEventHandler { [unowned self] in fire() }
    timer.resume()
    self.timer = timer
  }

  /// One tick at a time: a fire while one runs is skipped, and its watch event kept for the next.
  private func fire() {
    guard !stopping, !ticking else { return }
    ticking = true
    let fired = watchFired
    watchFired = false
    let engine = engine
    Task {
      await engine.tick(watchFired: fired)
      let snapshot = await engine.snapshot
      let folders = await engine.watchFolders
      queue.async { self.ticked(snapshot, folders) }
    }
  }

  private func ticked(_ snapshot: RelayStatus, _ folders: [String]) {
    ticking = false
    writeStatus(snapshot)
    watch?.arm(folders)
    if stopping { finish() }
  }

  private func writeStatus(_ engineSnapshot: RelayStatus) {
    var snapshot = engineSnapshot
    snapshot.label = label
    guard snapshot != lastWritten else { return }
    do {
      try PrivateFile.write(RelayStatusOutput.encode(snapshot), to: paths.status)
      lastWritten = snapshot
    } catch {
      RelayMain.line("bosun relay: can't write status.json: \(error)", to: .standardError)
    }
  }

  private func observeWakes() {
    let engine = engine
    let woke: @Sendable (Notification) -> Void = { _ in Task { await engine.woke() } }
    let workspace = NSWorkspace.shared.notificationCenter
    let center = NotificationCenter.default
    observers.append(
      workspace.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: nil, using: woke))
    observers.append(center.addObserver(forName: .CKAccountChanged, object: nil, queue: nil, using: woke))
  }

  // MARK: SIGTERM

  /// Stops the timer and lets a tick in flight finish; `ticked` then finishes the stop.
  private func stop() {
    guard !stopping else { return }
    stopping = true
    timer?.cancel()
    if !ticking { finish() }
  }

  /// Once the run is old enough: saves the state, removes the lock if it is still ours, and exits 0.
  private func finish() {
    let engine = engine
    let paths = paths
    terminator.afterMinimumLife {
      Task {
        let state = await engine.state
        do {
          try FileStateStore(folder: paths.folder).save(state)
        } catch {
          RelayMain.line("bosun relay: can't save the state at exit: \(error)", to: .standardError)
        }
        LockFile.removeIfMine(paths.lock)
        exit(0)
      }
    }
  }
}
