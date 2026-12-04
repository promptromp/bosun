// The relay's own commands: `run`, the loop launchd keeps running, and `status --json`, what the loop last wrote
// and whether it runs. The decisions are the codec's (RelayLock, RelayEngine, RelayStatusOutput); this is the
// glue to the kernel, the files and AppKit. The loop itself is RelayLoop.swift, its folder watches
// RelayWatch.swift.
import AppKit
import Darwin
import Foundation

struct SystemClock: RelayClock {
  func now() -> Date { Date() }
}

/// Where the relay keeps its files.
struct RelayPaths: Sendable {
  let folder: URL
  var status: URL { folder.appendingPathComponent("status.json") }
  var lock: URL { folder.appendingPathComponent("relay.lock") }

  /// `--state <dir>`, else `~/Library/Application Support/BosunRelay`.
  init(_ options: [String: String]) {
    if let given = options["state"], !given.isEmpty {
      folder = URL(fileURLWithPath: (given as NSString).expandingTildeInPath, isDirectory: true)
    } else {
      let support = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(
        "Library/Application Support", isDirectory: true)
      folder = support.appendingPathComponent("BosunRelay", isDirectory: true)
    }
  }
}

/// The lock file and what the kernel says about it.
enum LockFile {
  static func read(_ url: URL) -> LockInfo? {
    (try? Data(contentsOf: url)).flatMap(RelayLock.decode)
  }

  static func write(_ info: LockInfo, to url: URL) throws {
    try PrivateFile.write(RelayLock.encode(info), to: url)
  }

  /// Removes the lock only while it is still this process's.
  static func removeIfMine(_ url: URL) {
    if read(url)?.pid == getpid() { unlink(url.path) }
  }

  /// `kill(pid, 0)`: EPERM means it exists but is another user's. 0 and below name groups, never a copy.
  static func pidAlive(_ pid: Int32) -> Bool {
    pid > 0 && (kill(pid, 0) == 0 || errno == EPERM)
  }

  /// `kern.boottime`; the distant past when it can't be read, so that an old lock is honoured, not taken.
  static func bootTime() -> Date {
    var boot = timeval()
    var size = MemoryLayout<timeval>.size
    var mib: [Int32] = [CTL_KERN, KERN_BOOTTIME]
    guard sysctl(&mib, 2, &boot, &size, nil, 0) == 0 else { return .distantPast }
    return Date(timeIntervalSince1970: TimeInterval(boot.tv_sec) + TimeInterval(boot.tv_usec) / 1_000_000)
  }

  /// The lock, and whether its pid is alive; this process's own pid counts as dead (a reused pid's leftover).
  static func look(_ url: URL) -> (existing: LockInfo?, alive: Bool) {
    let existing = read(url)
    return (existing, existing.map { $0.pid != getpid() && pidAlive($0.pid) } ?? false)
  }
}

enum RelayMain {
  static let runOptions: Set<String> = ["bosun", "state", "deployment", "label"]
  static let statusOptions: Set<String> = ["json", "state"]
  /// launchd's ThrottleInterval: the relay never exits sooner after it started.
  static let minimumLife: TimeInterval = 10

  static func line(_ text: String, to handle: FileHandle = .standardOutput) {
    handle.write(Data((text + "\n").utf8))
  }

  private static func only(_ allowed: Set<String>, in options: [String: String], for command: String) {
    for key in options.keys.sorted() where !allowed.contains(key) {
      usageError("\(command) takes no --\(key)")
    }
  }

  /// The bundle's `CFBundleVersion`, or "dev".
  static var build: String {
    let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? ""
    return version.isEmpty ? "dev" : version
  }

  // MARK: status --json

  static func status(_ options: [String: String]) -> Never {
    only(statusOptions, in: options, for: "status --json")
    let paths = RelayPaths(options)
    let lock = LockFile.look(paths.lock)
    let running = RelayLock.held(lock.existing, pidAlive: lock.alive, bootTime: LockFile.bootTime())
    let snapshot = try? Data(contentsOf: paths.status)
    let printed = RelayStatusOutput.json(snapshot: snapshot, running: running)
    line(String(bytes: printed, encoding: .utf8) ?? "{}")
    exit(0)
  }

  // MARK: run

  /// The loop runs until SIGTERM, on AppKit's run loop.
  @MainActor
  static func run(_ options: [String: String]) async -> Never {
    only(runOptions, in: options, for: "run")
    guard let bosun = options["bosun"], !bosun.isEmpty else { usageError("run needs --bosun <path>") }
    let started = Date()
    let terminator = Terminator(started: started, minimumLife: minimumLife)
    let paths = RelayPaths(options)
    do {
      try PrivateFile.makeFolder(paths.folder)
    } catch {
      line("bosun relay: can't make \(paths.folder.path): \(error)", to: .standardError)
      terminator.exit(code: 1)
      await park()
    }
    // Checked here, since `database()` would exit at once, inside the first 10 s and holding the lock.
    guard !BosunConfig.containerID.isEmpty else {
      line("bosun relay: no BosunContainerID in Info.plist", to: .standardError)
      terminator.exit(code: 1)
      await park()
    }
    let launchd = RelayLock.launchedByLaunchd(
      environment: ProcessInfo.processInfo.environment, label: options["label"])
    takeLock(paths.lock, mine: LockInfo(pid: getpid(), startedAt: started, build: build), launchd: launchd)
    let loop = RelayLoop(
      engine: engine(options, bosun: bosun, paths: paths), paths: paths, terminator: terminator)
    current = loop
    loop.start()
    NSApplication.shared.setActivationPolicy(.prohibited)
    // As a run-loop block, not on the main queue: the top-level code is a main-queue job already, so AppKit's
    // run loop started inside it would never drain the main queue.
    RunLoop.main.perform { MainActor.assumeIsolated { NSApplication.shared.run() } }
    await park()
  }

  /// Keeps the loop for the process's life.
  @MainActor private static var current: RelayLoop?

  /// Suspends the top-level task for good, which leaves the main queue and run loop to AppKit.
  private static func park() async -> Never {
    while true { try? await Task.sleep(for: .seconds(86_400)) }
  }

  private static func engine(_ options: [String: String], bosun: String, paths: RelayPaths) -> RelayEngine {
    let deployment = options["deployment"].map(Deployment.clean) ?? Deployment.fallback
    let runner = ProcessBosunRunner(
      bosun: URL(fileURLWithPath: bosun), environment: ProcessInfo.processInfo.environment)
    return RelayEngine(
      store: CloudStore(database: database()), bosun: runner, clock: SystemClock(),
      states: FileStateStore(folder: paths.folder), deploymentFallback: deployment, build: build)
  }

  /// Takes the lock, waits while launchd's copy finds it held, or exits 0 when a copy started by hand does.
  private static func takeLock(_ url: URL, mine: LockInfo, launchd: Bool) {
    while true {
      let (existing, alive) = LockFile.look(url)
      let decision = RelayLock.decide(
        existing: existing, pidAlive: alive, bootTime: LockFile.bootTime(), launchedByLaunchd: launchd)
      switch decision {
      case .take:
        do {
          try LockFile.write(mine, to: url)
          // Another copy may have written between the read and the write: the file says who won.
          if LockFile.read(url)?.pid == mine.pid { return }
        } catch {
          line("bosun relay: can't write \(url.path): \(error)", to: .standardError)
          Thread.sleep(forTimeInterval: RelayLock.recheck)
        }
      case .wait:
        Thread.sleep(forTimeInterval: RelayLock.recheck)
      case .exit:
        line("the relay is already running (pid \(existing?.pid ?? 0))")
        exit(0)
      }
    }
  }
}
