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
  /// is claimed first, and skipped when another poller took it.
  private func handle(_ command: Command, createdAt: Date) async {
    switch CommandRules.decide(command, createdAt: createdAt, now: clock.now()) {
    case .ignore:
      return
    case .expire:
      await finish(command, .expired, "older than an hour")
    case .refuse(let reason):
      await finish(command, .failed, reason)
    case .run(let argv):
      guard await claimed(command) else { return }
      let args = argv.first == "bosun" ? Array(argv.dropFirst()) : argv
      let outcome = await execute(command, args: args)
      await finish(command, outcome.state, outcome.result)
    }
  }

  private func claimed(_ command: Command) async -> Bool {
    let claim = await reach("claiming a command") { try await self.store.claim(command) }
    if case .success(true) = claim { return true }
    return false
  }

  /// What can outlast the budget starts detached (`CommandTable.detached`): "update started", "stop started", or
  /// "... didn't start". The rest run with a timeout.
  private func execute(_ command: Command, args: [String]) async -> (state: CommandState, result: String) {
    if CommandTable.detached(command) {
      let name = command.action.rawValue
      return bosun.startDetached(args) ? (.done, "\(name) started") : (.failed, "\(name) didn't start")
    }
    let result = await bosun.run(args, input: CommandTable.input(command), timeout: Self.commandTimeout)
    return result.exit == 0 ? (.done, "ok") : (.failed, Self.failure(result))
  }

  /// A failed command's result, which the phone shows after "Failed: ".
  static func failure(_ result: RunResult) -> String {
    guard let code = result.exit else { return "timed out after \(Int(commandTimeout)) s" }
    return result.lastErrorLine.isEmpty ? "exit \(code)" : result.lastErrorLine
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
