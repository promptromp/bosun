// The relay's engine: each tick runs the work `RelaySchedule` says is due (the report with its asks and the
// Mac record, the phone's answers, its commands, the sweep) over the ports in RelayPorts.swift, keeps its
// state file, and says how it is going. The decisions are the codec's (RelayAsks, RelayAnswers,
// CommandRules); this only sequences them. Answers are in RelayEngine+Answers.swift, commands and the sweep
// in RelayEngine+Commands.swift.
import CryptoKit
import Foundation

/// What one tick's store calls came to.
struct RelayPass: Sendable {
  /// The first throttle, network or account error: it ends the pass.
  var stop: StoreError?
  /// A store call succeeded (`.exists` included: the record is there).
  var reached = false
  /// The work whose store calls succeeded, and the work iCloud refused (`.other`).
  var reachedWork: Set<RelayWork> = []
  var refusedWork: Set<RelayWork> = []
  /// A store call failed with a record's own error (`.changed` or `.other`): the pass was not a good poll.
  var storeErrored = false
  /// Something went to `lastError` during the pass.
  var errored = false
  /// The work running now, which a store call's outcome is counted for.
  var work: RelayWork?
}

actor RelayEngine {
  static let reportTimeout: TimeInterval = 30

  let store: any RecordStore
  let bosun: any BosunRunner
  let clock: any RelayClock
  let states: any StateStore
  let deploymentFallback: String
  let build: String
  let log: any RelayLog
  let inbox: any PhotoInbox

  var state: RelayState
  var schedule = RelaySchedule()
  /// The last report that ran and decoded: its asks in `state.sent` are the open ones.
  var lastReport: RelayReport?
  var pass = RelayPass()
  var storeHealth = RelayHealth.ok
  /// The work iCloud refused, until its calls succeed again: health is `storeFailed` meanwhile.
  var refusedWork: Set<RelayWork> = []
  var reportHealth = RelayHealth.ok
  var lastGoodPoll: Date?
  var lastError: String?
  /// The errors logged since the last fully good pass: each is logged once until then.
  var loggedErrors: Set<String> = []
  /// Since when `health` has been what it is, for the log's line when it changes.
  var healthSince: Date
  /// The last report's Mac id can't name an iCloud record: nothing is saved or polled for this Mac.
  var reportMacRefused = false
  /// A tick is running: another one returns at once, keeping its watch event and any wake for the next.
  private var busy = false
  private var watchLatched = false
  private var wokeWhileBusy = false

  /// Makes the report due at the next tick, as a watch event does: after an answer, so its outcome (the ask
  /// closed, or a miss in `missed`) reaches the Mac record in seconds rather than at the next 30 s report.
  func reportAtNextTick() {
    watchLatched = true
  }

  init(
    store: any RecordStore, bosun: any BosunRunner, clock: any RelayClock, states: any StateStore,
    deploymentFallback: String, build: String, inbox: any PhotoInbox, log: any RelayLog = StandardErrorLog()
  ) {
    self.store = store
    self.bosun = bosun
    self.clock = clock
    self.states = states
    self.deploymentFallback = deploymentFallback
    self.build = build
    self.log = log
    self.inbox = inbox
    healthSince = clock.now()
    state = states.load()
    // A claim still running was left by a relay that died before it finished: it ends failed, never run again.
    state.failInterruptedClaims(at: clock.now())
    // A restart doesn't sweep again before the day is out.
    schedule.last[.sweep] = state.sweptAt
  }

  /// Runs whatever is due, in the order report, answers, commands, sweep; a stop error ends the pass.
  func tick(watchFired: Bool) async {
    guard !busy else {
      watchLatched = watchLatched || watchFired
      return
    }
    busy = true
    let before = health
    let watched = watchFired || watchLatched
    watchLatched = false
    pass = RelayPass()
    let due = schedule.due(
      now: clock.now(), openAsks: !openAsks.isEmpty || !RelayAsks.lateWatch(state, now: clock.now()).isEmpty,
      holdEnds: holdEnds, watchFired: watched)
    for work in RelayWork.allCases where due.contains(work) && pass.stop == nil {
      await run(work)
      // A sweep a network error cut short isn't stamped, so the day's sweep doesn't slip a day.
      if work != .sweep || pass.stop != .network { schedule.ran(work, at: clock.now()) }
    }
    endPass(due: due)
    logHealth(from: before)
    busy = false
  }

  func woke() {
    schedule.woke()
    if busy { wokeWhileBusy = true }
  }

  /// A Mac id that can't name a record first, then a store problem, then a report problem, else ok.
  var health: RelayHealth {
    if macIdRefused { return .misconfigured }
    return storeHealth != .ok ? storeHealth : reportHealth
  }

  var snapshot: RelayStatus {
    let paused = schedule.pausedUntil.flatMap { $0 > clock.now() ? $0 : nil }
    return RelayStatus(
      health: health, lastGoodPoll: lastGoodPoll, lastError: lastError, pausedUntil: paused,
      openAsks: openAsks.count, build: build)
  }

  /// The asks of the last good report that were saved to iCloud.
  var openAsks: [ReportAsk] { lastReport?.asks.filter { state.sent[$0.id] != nil } ?? [] }

  /// When the first held ask's capped hold ends (`heldUntil`); nil when no held ask has a cap.
  var holdEnds: Date? { lastReport?.asks.filter(\.held).compactMap(\.heldUntil).min() }

  /// The folders the last good report said to watch; the relay re-arms its watches when they change.
  var watchFolders: [String] { lastReport?.watch ?? [] }

  /// The last good report's Mac name, or the fallback before there was one.
  var deployment: String { state.deployment ?? deploymentFallback }

  private func run(_ work: RelayWork) async {
    pass.work = work
    switch work {
    case .report: await runReport()
    case .answers: await runAnswers()
    case .commands: await runCommands()
    case .sweep: await runSweep()
    }
  }

  private func endPass(due: Set<RelayWork>) {
    let now = clock.now()
    switch pass.stop {
    case .throttled(let retryAfter)?:
      schedule.throttled(retryAfter: retryAfter, now: now)
      storeHealth = .throttled
      let until = now.addingTimeInterval(retryAfter)
      log.line(HealthLog.throttled(retryAfter: retryAfter, until: until, at: now))
    case .network?:
      // Every kind of work that was due waits out the backoff, not only the one that failed. The sweep keeps its
      // own day, and the backoff from `failedAt` holds it back meanwhile.
      for work in due where work != .sweep { schedule.ran(work, at: now) }
      schedule.networkFailed(at: now)
      storeHealth = .offline
    case .noAccount?:
      storeHealth = .noAccount
    default:
      settleStore(now: now)
    }
    let wake = wokeWhileBusy
    wokeWhileBusy = false
    schedule.ticked(at: now)
    if wake { schedule.woke() }
  }

  // MARK: The report, asks and the Mac record

  private func runReport() async {
    let result = await bosun.run(["phone", "report", "--json"], input: nil, timeout: Self.reportTimeout)
    guard let report = readReport(result), acceptMacId(report.mac.deployment) else { return }
    reportHealth = .ok
    lastReport = report
    update { $0.deployment = report.mac.deployment }
    await sendAsks(report)
    guard pass.stop == nil else { return }
    let now = clock.now()
    update { RelayAsks.closing(report, &$0, now: now) }
    await saveClosesIfDue(now: now)
    guard pass.stop == nil else { return }
    await saveMacIfDue(report)
    guard pass.stop == nil else { return }
    await saveLateClosesIfDue(now: now)
  }

  /// The report, or nil with the report's health and `lastError` set; the state is left alone.
  private func readReport(_ result: RunResult) -> RelayReport? {
    switch result.exit {
    case 0:
      if let report = try? RelayReport.decode(result.stdout) { return report }
      reportFailed(.reportFailed, "bosun phone report printed JSON the relay can't read")
    case 2, 127:
      reportFailed(.bosunTooOld, "bosun phone report: this bosun has no phone report")
    case let code?:
      reportFailed(.reportFailed, "bosun phone report: exit \(code)")
    case nil:
      reportFailed(.reportFailed, "bosun phone report: \(result.lastErrorLine)")
    }
    return nil
  }

  private func reportFailed(_ health: RelayHealth, _ reason: String) {
    reportHealth = health
    noteError(reason)
  }

  /// Saves each unheld ask not yet sent; one that exists already counts as sent.
  private func sendAsks(_ report: RelayReport) async {
    let deployment = deployment
    for ask in RelayAsks.toSend(report, state) where pass.stop == nil {
      guard RecordName.valid(ask.id) else {
        noteError(Self.askIdProblem)
        continue
      }
      let record = ask.record(deployment: deployment)
      let saved = await reach("saving an ask") { try await self.store.saveNewAsk(record) }
      switch saved {
      case .success, .failure(.exists):
        let now = clock.now()
        update { $0.sent[ask.id] = now }
      case .failure:
        break
      }
    }
  }

  private func saveMacIfDue(_ report: RelayReport) async {
    let closed = RelayAsks.closedIds(state)
    let missed = RelayAsks.missed(state, open: Set(report.asks.map(\.id)))
    guard let status = try? MacStatusPatch.patched(report.mac.status, closed: closed, missed: missed) else {
      noteError("the Mac's status is not a JSON object")
      return
    }
    let digest = Self.digest(status)
    let now = clock.now()
    guard RelayAsks.macDue(digest: digest, state, now: now) else { return }
    let deployment = deployment
    let saved = await reach("saving the Mac record") {
      try await self.store.saveMac(deployment: deployment, status: status, at: now)
    }
    guard case .success = saved else { return }
    update {
      $0.macDigest = digest
      $0.macSavedAt = now
      $0.lateInMac = Set(missed.filter { $0.value == AnswerOutcome.late.rawValue }.keys)
    }
  }

  /// A stable digest of the patched status bytes (sorted keys), as lowercase SHA-256 hex.
  static func digest(_ data: Data) -> String {
    SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
  }

  // MARK: What every part shares

  /// One store call. A throttle, network or account error ends the pass; every error but `.exists` goes to
  /// `lastError`, without the record's contents. The closure is untyped only because Swift 6.0 doesn't infer
  /// a closure's typed throws from a generic parameter; the ports throw nothing but `StoreError`.
  func reach<T: Sendable>(_ what: String, _ call: () async throws -> T) async -> Result<T, StoreError> {
    do {
      let value = try await call()
      pass.reachedStore()
      return .success(value)
    } catch {
      let error = error as? StoreError ?? .other("not a store error")
      // A throttle, network or account error is the health line's cause, not a line of its own.
      var logged = true
      switch error {
      case .throttled, .network, .noAccount:
        pass.stop = pass.stop ?? error
        logged = false
      case .exists: pass.reachedStore()
      case .changed, .other: pass.storeFailed(error)
      }
      if error != .exists { noteError("\(what): \(Self.reason(error))", logged: logged) }
      return .failure(error)
    }
  }

  private static func reason(_ error: StoreError) -> String {
    switch error {
    case .throttled(let retryAfter): "iCloud asked to wait \(Int(retryAfter.rounded(.up))) s"
    case .network: "no network"
    case .noAccount: "no iCloud account"
    case .exists: "the record exists"
    case .changed: "the record changed"
    case .other: "iCloud refused it"
    }
  }

  /// Changes the state and saves it when it changed. False when the save failed (the change stays in memory).
  @discardableResult
  func update(_ change: (inout RelayState) -> Void) -> Bool {
    var next = state
    change(&next)
    guard next != state else { return true }
    state = next
    do {
      try states.save(state)
      return true
    } catch {
      noteError("couldn't save the state file")
      return false
    }
  }

  /// Every error goes through here, so a pass knows whether it was fully good. Each is logged once until a fully
  /// good pass, so an error that every pass meets (iCloud refusing a write) is one line, not one every few seconds.
  func noteError(_ reason: String, logged: Bool = true) {
    lastError = reason
    pass.errored = true
    if logged, loggedErrors.insert(reason).inserted { log.line(HealthLog.error(reason, at: clock.now())) }
  }

  func saveEvent(_ name: String, _ detail: String) async {
    let event = Event(
      id: UUID().uuidString.lowercased(), name: name, detail: detail, at: clock.now(), source: "relay",
      locked: false)
    _ = await reach("saving an event") { try await self.store.saveEvent(event) }
  }
}
