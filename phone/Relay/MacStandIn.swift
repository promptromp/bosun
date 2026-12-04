// The probe's stand-in Mac: reports a status and answers commands in dry run, so the
// phone's Macs page can be tried before bosun does either. It never starts a process.
import CloudKit
import Foundation

func macReport(_ optionValues: [String: String]) async {
  let scenario = optionValues["scenario"] ?? "current"
  let now = Date()
  guard var status = DemoData.macStatus(scenario: scenario, now: now) else {
    usageError("--scenario must be one of current, outdated, update, stopped, password, working")
  }
  status.closed = StandIn.parseClosed(optionValues["close"] ?? "")
  let who = deployment(optionValues)
  do {
    let record = RecordCodec.record(MacRecord(deployment: who, reportedAt: now, status: status))
    let (saved, _) = try await database().modifyRecords(saving: [record], deleting: [], savePolicy: .allKeys)
    // The call throws only for the whole request; each record's own failure is in its result.
    _ = try saved[record.recordID]?.get()
    emit([
      "command": "mac-report", "deployment": who, "scenario": scenario, "reportedAt": ISO.format(now),
      "closed": status.closed,
    ])
  } catch {
    fail("save Mac: \(error)")
  }
}

func requestCommand(_ optionValues: [String: String]) async {
  guard let raw = optionValues["action"], let action = CommandAction(rawValue: raw) else {
    usageError("--action must be one of \(CommandAction.allCases.map(\.rawValue))")
  }
  let args: [String: String]
  let argText = optionValues["arg"] ?? ""
  let argPairs = argText.isEmpty ? [] : argText.components(separatedBy: repeatSeparator)
  switch StandIn.parseArgs(argPairs) {
  case .success(let parsed): args = parsed
  case .failure(let failure): usageError(failure.reason)
  }
  let now = Date()
  let command = Command(
    commandId: Command.newId(now: now), deployment: deployment(optionValues), action: action, args: args,
    requestedAt: now)
  do {
    _ = try await database().save(RecordCodec.record(command))
    emit([
      "command": "command", "commandId": command.commandId, "deployment": command.deployment, "action": raw,
      "args": args, "state": command.state.rawValue,
    ])
  } catch {
    fail("save Command: \(error)")
  }
}

/// Saves `record` only if the server's copy is the one fetched. false: another poller changed it.
func saveIfUnchanged(_ record: CKRecord) async throws -> CKRecord? {
  let (saved, _) = try await database().modifyRecords(
    saving: [record], deleting: [], savePolicy: .ifServerRecordUnchanged)
  do {
    return try saved[record.recordID]?.get()
  } catch let ckError as CKError where ckError.code == .serverRecordChanged {
    return nil
  }
}

func finishCommand(_ record: CKRecord, _ outcome: StandIn.Outcome) async throws {
  record["state"] = outcome.state.rawValue
  record["result"] = outcome.result
  record["finishedAt"] = Date()
  _ = try await database().save(record)
}

/// Answers one `.requested` command; prints one line.
func answer(_ record: CKRecord, undecodable: inout Set<String>) async throws {
  guard let command = RecordCodec.command(record) else {
    if undecodable.insert(record.recordID.recordName).inserted {
      print(StandIn.undecodableLine(record.recordID.recordName))
    }
    return
  }
  // Server time, never the client's requestedAt. A saved record always has one, so the fallback is unreachable.
  let created = record.creationDate ?? Date()
  let decision = CommandRules.decide(command, createdAt: created, now: Date())
  guard let outcome = StandIn.outcome(decision) else { return }
  var target = record
  if case .run = decision {
    record["state"] = CommandState.running.rawValue
    guard let claimed = try await saveIfUnchanged(record) else {
      print(StandIn.skippedLine(command.action.rawValue))
      return
    }
    target = claimed
  }
  // Expire and refuse are saved without a claim: two pollers would write the same outcome.
  do {
    try await finishCommand(target, outcome)
    print(StandIn.line(command.action.rawValue, outcome))
  } catch {
    // After a claim the record stays `running`; say so and let the batch go on.
    print(StandIn.stuckLine(command.action.rawValue, id: command.commandId, "\(error)"))
  }
}

/// The query index or record type the stand-in needs is not in the schema yet.
func isMissingIndex(_ error: CKError) -> Bool {
  [.invalidArguments, .unknownItem].contains(error.code)
}

func serveCommands(_ optionValues: [String: String]) async {
  guard optionValues["dry-run"] != nil else {
    FileHandle.standardError.write(Data((StandIn.dryRunOnly + "\n").utf8))
    exit(2)
  }
  let who = deployment(optionValues)
  guard let interval = StandIn.positive(optionValues["interval"] ?? "5") else {
    usageError("--interval must be a number above 0")
  }
  guard let timeout = StandIn.positive(optionValues["timeout"] ?? "600") else {
    usageError("--timeout must be a number above 0")
  }
  let started = Date()
  emit(["command": "serve-commands", "deployment": who, "dryRun": true, "interval": interval])
  var undecodable = Set<String>()
  var firstPoll = true
  while true {
    do {
      let predicate = NSPredicate(
        format: "deployment == %@ AND state == %@", who,
        CommandState.requested.rawValue)
      for record in try await query(RecordType.command, predicate, sortKey: "requestedAt", ascending: true) {
        try await answer(record, undecodable: &undecodable)
      }
    } catch let ckError as CKError where firstPoll && isMissingIndex(ckError) {
      fail("serve-commands: \(ckError.localizedDescription); \(StandIn.indexHint)")
    } catch {
      emit(["warning": "serve-commands: \(error)"])
    }
    firstPoll = false
    if Date().timeIntervalSince(started) >= timeout {
      emit(["command": "serve-commands", "done": "timeout"])
      return
    }
    try? await Task.sleep(for: .seconds(interval))
  }
}
