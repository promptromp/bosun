// The relay's own commands: `run`, the loop launchd keeps running, and `status --json`, what the loop last wrote
// and whether it runs. The decisions are the codec's (RelayLock, RelayEngine, RelayStatusOutput); this is the
// glue to the kernel, the files and AppKit. The lock is RelayLockFile.swift, the loop RelayLoop.swift, its
// folder watches RelayWatch.swift.
import AppKit
import Darwin
import Foundation
import ServiceManagement

struct SystemClock: RelayClock {
  func now() -> Date { Date() }
}

/// Where the relay keeps its files.
struct RelayPaths: Sendable {
  let folder: URL
  var status: URL { folder.appendingPathComponent("status.json") }
  /// Where the relay fetches a command's photos, one folder per command (bosun's prune removes what is left).
  var inbox: URL { folder.appendingPathComponent("inbox", isDirectory: true) }
  /// Who holds the lock, for `status` and people.
  var lock: URL { folder.appendingPathComponent("relay.lock") }
  /// The lock itself: the kernel's `flock` on this file.
  var flock: URL { folder.appendingPathComponent("relay.flock") }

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

enum RelayMain {
  static let statusOptions: Set<String> = ["json", "state"]
  /// launchd's ThrottleInterval: the relay never exits sooner after it started.
  static let minimumLife: TimeInterval = 10

  static func line(_ text: String, to handle: FileHandle = .standardOutput) {
    handle.write(Data((text + "\n").utf8))
  }

  /// A line of the relay's log (its standard error, which launchd writes to `relay.launchd.out`), with the time.
  static func log(_ text: String) {
    line(HealthLog.stamped(text, at: Date()), to: .standardError)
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
    let running = LockFile.heldByAnother(paths.flock)
    let snapshot = try? Data(contentsOf: paths.status)
    let printed = RelayStatusOutput.json(
      snapshot: snapshot, running: running, loginItem: loginItem(RelayStatusOutput.label(in: snapshot)))
    line(String(bytes: printed, encoding: .utf8) ?? RelayStatusOutput.minimal(running: running))
    exit(0)
  }

  /// The Login Items switch of the job `label` names, read now, so that it is right while the relay is stopped
  /// too; nil without a label (a relay run by hand) or for an answer this build doesn't know.
  static func loginItem(_ label: String?) -> LoginItem.State? {
    let home = FileManager.default.homeDirectoryForCurrentUser
    guard let label, let plist = LoginItem.plist(label: label, home: home) else { return nil }
    switch SMAppService.statusForLegacyPlist(at: plist) {
    case .enabled: return .enabled
    case .requiresApproval: return .requiresApproval
    case .notRegistered: return .notRegistered
    case .notFound: return .notFound
    @unknown default: return nil
    }
  }

  // MARK: run

  /// The loop runs until SIGTERM, on AppKit's run loop. A setup problem is never an exit: the relay says why
  /// once and tries again every 10 s, since launchd would only start it again. That covers its arguments too:
  /// an unknown flag is ignored with one line, and a missing or unusable `--bosun`, or a known flag without a
  /// value, is `misconfigured` (in `status.json` once the state folder is known).
  @MainActor
  static func run(_ arguments: RelayRunArguments) async -> Never {
    for flag in arguments.ignored {
      log("ignoring \(flag), which this relay doesn't know")
    }
    let options = arguments.values
    let started = Date()
    let terminator = Terminator(started: started, minimumLife: minimumLife)
    // Without its value the state folder is unknown, so there is nowhere to say why but the log.
    if let reason = arguments.problems["state"] { retrying { reason } }
    let paths = RelayPaths(options)
    retrying { () -> String? in
      do {
        try PrivateFile.makeFolder(paths.folder)
        return nil
      } catch {
        return "can't make \(paths.folder.path): \(error)"
      }
    }
    let launchd = RelayLock.launchedByLaunchd(
      environment: ProcessInfo.processInfo.environment, label: options["label"])
    lockDescriptor = takeLock(paths, launchd: launchd)
    recordHolder(paths, LockInfo(pid: getpid(), startedAt: started, build: build), terminator: terminator)
    let label = options["label"].flatMap { LoginItem.isLabel($0) ? $0 : nil }
    // The container is checked before `database()`, which would exit at once.
    retrying(
      { setupProblem(arguments) }, failing: { reason in writeMisconfigured(reason, paths, label: label) })
    // Present and executable: setupProblem checked it.
    let bosun = options["bosun"] ?? ""
    let loop = RelayLoop(
      engine: engine(options, bosun: bosun, paths: paths), paths: paths, terminator: terminator, label: label)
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
  /// The flock's descriptor, open for the process's life; the kernel frees the lock when the process dies.
  @MainActor private static var lockDescriptor: Int32 = -1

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
      states: FileStateStore(folder: paths.folder), deploymentFallback: deployment, build: build,
      inbox: FolderPhotoInbox(root: paths.inbox))
  }

  // MARK: Setup

  /// Why the loop can't start yet: a known flag without a value, a missing or unusable `--bosun`, or no container
  /// id in the bundle; nil when it can.
  private static func setupProblem(_ arguments: RelayRunArguments) -> String? {
    if let problem = arguments.firstProblem { return problem }
    guard let bosun = arguments.values["bosun"] else { return "run needs --bosun <path>" }
    guard FileManager.default.isExecutableFile(atPath: bosun) else {
      return "--bosun \(bosun) is not an executable file"
    }
    return BosunConfig.containerID.isEmpty ? "no BosunContainerID in Info.plist" : nil
  }

  /// Runs `attempt` until it returns nil, every `RelayLock.recheck` seconds. Each new reason is logged once and
  /// handed to `failing`. SIGTERM still ends the run meanwhile (`Terminator`).
  private static func retrying(_ attempt: () -> String?, failing: (String) -> Void = { _ in }) {
    var logged: String?
    while let reason = attempt() {
      logOnce(reason, &logged)
      failing(reason)
      Thread.sleep(forTimeInterval: RelayLock.recheck)
    }
  }

  private static func logOnce(_ reason: String, _ logged: inout String?) {
    guard reason != logged else { return }
    log("\(reason); trying again every \(Int(RelayLock.recheck)) s")
    logged = reason
  }

  /// Takes the flock and returns its descriptor. While another copy holds it, launchd's copy tries again every
  /// 10 s and a copy started by hand says so and exits 0.
  private static func takeLock(_ paths: RelayPaths, launchd: Bool) -> Int32 {
    var logged: String?
    while true {
      let attempt = LockFile.take(paths.flock)
      if case .failed(let reason) = attempt {
        logOnce(reason, &logged)
        Thread.sleep(forTimeInterval: RelayLock.recheck)
        continue
      }
      let taken: Int32? = if case .taken(let fd) = attempt { fd } else { nil }
      switch RelayLock.decide(heldByAnother: taken == nil, launchedByLaunchd: launchd) {
      case .take:
        if let taken { return taken }
      case .wait:
        Thread.sleep(forTimeInterval: RelayLock.recheck)
      case .exit:
        let holder = LockFile.read(paths.lock).map { String($0.pid) } ?? "unknown"
        line("the relay is already running (pid \(holder))")
        exit(0)
      }
    }
  }

  /// Writes `relay.lock`; from now on a SIGTERM before the loop starts removes it too.
  private static func recordHolder(_ paths: RelayPaths, _ mine: LockInfo, terminator: Terminator) {
    do {
      try LockFile.write(mine, to: paths.lock)
    } catch {
      log("can't write \(paths.lock.path): \(error)")
    }
    terminator.handOver {
      LockFile.removeIfMine(paths.lock)
      terminator.exit(code: 0)
    }
  }

  /// What `status --json` shows while the loop can't start; written only while this copy holds the lock.
  private static func writeMisconfigured(_ reason: String, _ paths: RelayPaths, label: String?) {
    let snapshot = RelayStatusOutput.misconfigured(reason, build: build, label: label)
    try? PrivateFile.write(RelayStatusOutput.encode(snapshot), to: paths.status)
  }
}
