// The probe's stand-in Mac: reports a status and answers commands in dry run, so the
// phone's Macs page can be tried before bosun does either. It never starts a process.
import CloudKit
import Foundation

func macReport(_ o: [String: String]) async {
    let scenario = o["scenario"] ?? "current"
    guard var status = DemoData.macStatus(scenario: scenario) else {
        usageError("--scenario must be one of current, outdated, update, stopped, password")
    }
    status.closed = StandIn.parseClosed(o["close"] ?? "")
    let who = deployment(o)
    do {
        let now = Date()
        let record = RecordCodec.record(MacRecord(deployment: who, reportedAt: now, status: status))
        let (saved, _) = try await database().modifyRecords(saving: [record], deleting: [], savePolicy: .allKeys)
        // The call throws only for the whole request; each record's own failure is in its result.
        _ = try saved[record.recordID]?.get()
        emit(["command": "mac-report", "deployment": who, "scenario": scenario, "reportedAt": ISO.format(now),
              "closed": status.closed])
    } catch {
        fail("save Mac: \(error)")
    }
}

func requestCommand(_ o: [String: String]) async {
    guard let raw = o["action"], let action = CommandAction(rawValue: raw) else {
        usageError("--action must be one of \(CommandAction.allCases.map(\.rawValue))")
    }
    let args: [String: String]
    switch StandIn.parseArgs((o["arg"] ?? "").isEmpty ? [] : o["arg"]!.components(separatedBy: repeatSeparator)) {
    case .success(let a): args = a
    case .failure(let f): usageError(f.reason)
    }
    let now = Date()
    let c = Command(commandId: Command.newId(now: now), deployment: deployment(o), action: action, args: args,
                    requestedAt: now)
    do {
        _ = try await database().save(RecordCodec.record(c))
        emit(["command": "command", "commandId": c.commandId, "deployment": c.deployment, "action": raw,
              "args": args, "state": c.state.rawValue])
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
    } catch let e as CKError where e.code == .serverRecordChanged {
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
    guard let c = RecordCodec.command(record) else {
        if undecodable.insert(record.recordID.recordName).inserted {
            print(StandIn.undecodableLine(record.recordID.recordName))
        }
        return
    }
    // Server time, never the client's requestedAt. A saved record always has one, so the fallback is unreachable.
    let created = record.creationDate ?? Date()
    let decision = CommandRules.decide(c, createdAt: created, now: Date())
    guard let outcome = StandIn.outcome(decision) else { return }
    var target = record
    if case .run = decision {
        record["state"] = CommandState.running.rawValue
        guard let claimed = try await saveIfUnchanged(record) else {
            print(StandIn.skippedLine(c.action.rawValue))
            return
        }
        target = claimed
    }
    // Expire and refuse are saved without a claim: two pollers would write the same outcome.
    do {
        try await finishCommand(target, outcome)
        print(StandIn.line(c.action.rawValue, outcome))
    } catch {
        // After a claim the record stays `running`; say so and let the batch go on.
        print(StandIn.stuckLine(c.action.rawValue, id: c.commandId, "\(error)"))
    }
}

func serveCommands(_ o: [String: String]) async {
    guard o["dry-run"] != nil else {
        FileHandle.standardError.write(Data((StandIn.dryRunOnly + "\n").utf8))
        exit(2)
    }
    let who = deployment(o)
    guard let interval = StandIn.positive(o["interval"] ?? "5") else { usageError("--interval must be a number above 0") }
    guard let timeout = StandIn.positive(o["timeout"] ?? "600") else { usageError("--timeout must be a number above 0") }
    let started = Date()
    emit(["command": "serve-commands", "deployment": who, "dryRun": true, "interval": interval])
    var undecodable = Set<String>()
    var firstPoll = true
    while true {
        do {
            let predicate = NSPredicate(format: "deployment == %@ AND state == %@", who,
                                        CommandState.requested.rawValue)
            for r in try await query(RecordType.command, predicate, sortKey: "requestedAt", ascending: true) {
                try await answer(r, undecodable: &undecodable)
            }
        } catch let e as CKError where firstPoll && (e.code == .invalidArguments || e.code == .unknownItem) {
            fail("serve-commands: \(e.localizedDescription); \(StandIn.indexHint)")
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
