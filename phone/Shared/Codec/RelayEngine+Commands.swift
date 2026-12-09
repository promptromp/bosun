// The engine's commands (the phone's requests for this Mac, claimed once, run through bosun) and its daily
// sweep of old records.
import Foundation

extension RelayEngine {
  static let commandTimeout: TimeInterval = 120
  /// Answers, Events and finished Commands older than this are swept; Asks never are.
  static let sweepAge: TimeInterval = 7 * 86_400
  static let sweepLimit = 200

  func runCommands() async {
    guard !macIdRefused else {
      noteError(Self.macIdProblem)
      return
    }
    await finishClaims()
    guard pass.stop == nil else { return }
    let deployment = deployment
    let read = await reach("reading commands") {
      try await self.store.requestedCommands(deployment: deployment)
    }
    guard case .success(let found) = read else { return }
    let oldestFirst = found.sorted { ($0.createdAt, $0.0.commandId) < ($1.createdAt, $1.0.commandId) }
    for (command, createdAt) in oldestFirst where pass.stop == nil {
      await handle(command, createdAt: createdAt)
    }
  }

  func runSweep() async {
    let now = clock.now()
    let cutoff = now.addingTimeInterval(-Self.sweepAge)
    let swept = await reach("sweeping old records") {
      try await self.store.sweep(olderThan: cutoff, limit: Self.sweepLimit)
    }
    guard case .success = swept else { return }
    update { $0.sweptAt = now }
  }

  /// Expired and refused commands are finished without a claim (two pollers would write the same); one to run
  /// is claimed first, and skipped when another poller took it. A command this relay claimed before is never run
  /// again, whatever iCloud lists.
  private func handle(_ command: Command, createdAt: Date) async {
    switch CommandRules.decide(command, createdAt: createdAt, now: clock.now()) {
    case .ignore:
      return
    case .expire:
      let result = CommandRules.expiredResult(command.action)
      log.line(CommandLog.unclaimed(command, (.expired, result), requested: createdAt, at: clock.now()))
      await finish(command, .expired, result)
    case .refuse(let reason):
      log.line(CommandLog.unclaimed(command, (.failed, reason), requested: createdAt, at: clock.now()))
      await finish(command, .failed, reason)
    case .run(let argv):
      let id = command.commandId
      guard state.claimed[id] == nil, state.claiming[id] == nil, await claimed(command) else { return }
      let claimedAt = clock.now()
      log.line(CommandLog.claimed(command, requested: createdAt, at: claimedAt))
      await run(command, args: argv.first == "bosun" ? Array(argv.dropFirst()) : argv, claimedAt: claimedAt)
    }
  }

  /// Runs a claimed command, then records its outcome and finishes it.
  private func run(_ command: Command, args: [String], claimedAt: Date) async {
    let id = command.commandId
    let outcome = await execute(command, args: args)
    let now = clock.now()
    log.line(CommandLog.finished(command, outcome, claimed: claimedAt, at: now))
    update {
      $0.claimed[id]?.state = outcome.state
      $0.claimed[id]?.result = outcome.result
      $0.claimed[id]?.finishedAt = now
    }
    await finishClaim(id)
  }

  /// Each claim with an outcome whose finish hasn't landed yet: sent again with the same result.
  private func finishClaims() async {
    for id in state.claimed.keys.sorted() where pass.stop == nil {
      await finishClaim(id)
    }
  }

  /// The claim leaves the state, and its event is saved, only once the finish landed; otherwise it is tried again
  /// on the next commands pass.
  private func finishClaim(_ id: String) async {
    guard let ended = state.claimed[id], ended.state != .running else { return }
    let saved = await reach("finishing a command") { try await self.store.finish(ended) }
    guard case .success = saved else { return }
    if let line = CommandLog.landedLate(ended, at: clock.now()) { log.line(line) }
    update { $0.claimed[id] = nil }
    await saveEvent("relay-command", "\(id) \(ended.result)")
  }

  /// A `claiming` entry goes into the state file before iCloud is asked, and becomes the claim (`running`) once
  /// iCloud says yes, all before bosun runs. Another poller's claim leaves nothing. A claim whose answer is
  /// unknown (it threw) is finished as failed and never run, since it may have landed. A claim that can't be
  /// recorded is finished as failed without running: never run unrecorded, never left `running`.
  private func claimed(_ command: Command) async -> Bool {
    let id = command.commandId
    var entry = command
    // Only the photos marker is kept, so that a finish after a restart still takes the photos out of iCloud.
    entry.args = command.args.filter { $0.key == "photos" }
    guard update({ $0.claiming[id] = entry }) else {
      state.claiming[id] = nil
      await finish(command, .failed, Self.unsavedResult)
      return false
    }
    let claim = await reach("claiming a command") { try await self.store.claim(command) }
    switch claim {
    case .success(true):
      var running = entry
      running.state = .running
      if update({
        $0.claiming[id] = nil
        $0.claimed[id] = running
      }) {
        return true
      }
      state.claiming[id] = nil
      state.claimed[id] = nil
      await finish(command, .failed, Self.unsavedResult)
    case .success(false):
      update { $0.claiming[id] = nil }
    case .failure:
      let now = clock.now()
      update { $0.failClaiming(id, at: now) }
      if pass.stop == nil { await finishClaim(id) }
    }
    return false
  }

  static let unsavedResult = "the relay couldn't save its state"

  /// What can outlast the budget starts detached (`CommandTable.detached`): "update started", "stop started", or
  /// "... didn't start". The rest run with a timeout.
  private func execute(_ command: Command, args: [String]) async -> (state: CommandState, result: String) {
    let photos = PhotoRules.count(command.args)
    guard photos > 0 else { return await executeNow(command, args: args) }
    guard let folder = try? inbox.folder(for: command.commandId) else {
      noteError("making the photos' folder for \(command.commandId) failed")
      return (.failed, Self.photosNotFetched)
    }
    defer { inbox.remove(folder) }
    let fetched = await reach("fetching a command's photos") {
      try await self.store.fetchPhotos(command, into: folder)
    }
    guard case .success(let count) = fetched, count == photos else {
      if case .success(let count) = fetched {
        noteError("\(command.commandId) had \(count) of its \(photos) photos")
      }
      return (.failed, Self.photosNotFetched)
    }
    return await executeNow(command, args: args + ["--photos", folder.path])
  }

  /// What the phone shows after "Failed: " for a compose whose photos the relay couldn't fetch or check.
  static let photosNotFetched = "the Mac couldn't fetch the photos; send it again"

  private func executeNow(_ command: Command, args: [String]) async -> (state: CommandState, result: String) {
    if CommandTable.detached(command) {
      let name = command.action.rawValue
      return bosun.startDetached(args) ? (.done, "\(name) started") : (.failed, "\(name) didn't start")
    }
    let result = await bosun.run(args, input: CommandTable.input(command), timeout: Self.commandTimeout)
    return result.exit == 0
      ? (.done, CommandResult.success(command.action, result))
      : (.failed, CommandResult.failure(command.action, result))
  }

  private func finish(_ command: Command, _ outcome: CommandState, _ result: String) async {
    var finished = command
    finished.state = outcome
    finished.result = result
    finished.finishedAt = clock.now()
    _ = await reach("finishing a command") { try await self.store.finish(finished) }
    guard pass.stop == nil else { return }
    await saveEvent("relay-command", "\(command.commandId) \(result)")
  }
}
