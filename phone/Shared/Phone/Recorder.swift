// The outbox of records owed to CloudKit, and the recorder that fills it and uploads.
import CloudKit
import Foundation
import os

enum Outbox {
  static func file(for outgoing: Outgoing) -> URL {
    GroupFiles.outbox.appendingPathComponent(outgoing.recordName + ".json")
  }

  /// The records this process is sending now (`send`), and the answers it is about to (`sending`): not unsent yet,
  /// and never sent twice at once by a retry.
  private static let inFlight = OSAllocatedUnfairLock(initialState: Set<String>())

  /// One file per record, written before the save and removed after a confirmed one,
  /// so an extension killed mid-upload leaves it for the app to send later. False when it could not be written.
  @discardableResult
  static func enqueue(_ outgoing: Outgoing) -> Bool {
    try? FileManager.default.createDirectory(at: GroupFiles.outbox, withIntermediateDirectories: true)
    guard let data = try? JSONLines.encoder().encode(outgoing) else { return false }
    do {
      try data.write(to: file(for: outgoing), options: [.atomic])
      return true
    } catch {
      return false
    }
  }

  /// An answer this process uploads next: until that upload ends (`send`), it is in flight, not unsent, so an answer
  /// that goes at once never shows "Not sent yet".
  static func sending(_ outgoing: Outgoing) {
    _ = inFlight.withLock { $0.insert(outgoing.recordName) }
  }

  static func pending() -> [Outgoing] {
    let urls =
      (try? FileManager.default.contentsOfDirectory(at: GroupFiles.outbox, includingPropertiesForKeys: nil))
      ?? []
    let jsonDecoder = JSONLines.decoder()
    return urls.filter { $0.pathExtension == "json" }.compactMap { url in
      (try? Data(contentsOf: url)).flatMap { try? jsonDecoder.decode(Outgoing.self, from: $0) }
    }
  }

  /// Saves one record. Returns nil on success, else the error's description.
  static func send(_ outgoing: Outgoing) async -> String? {
    _ = inFlight.withLock { $0.insert(outgoing.recordName) }
    defer { _ = inFlight.withLock { $0.remove(outgoing.recordName) } }
    guard !BosunConfig.containerID.isEmpty else { return "no BosunContainerID in Info.plist" }
    let db = CKContainer(identifier: BosunConfig.containerID).privateCloudDatabase
    do {
      _ = try await db.save(RecordCodec.record(outgoing))
      try? FileManager.default.removeItem(at: file(for: outgoing))
      return nil
    } catch let error as CKError where error.code == .serverRecordChanged {
      // Already saved by an earlier attempt whose reply was lost: done.
      try? FileManager.default.removeItem(at: file(for: outgoing))
      return nil
    } catch let error as CKError where error.code == .invalidArguments {
      // Production refuses fields its schema lacks: an Answer's `deployment` until the
      // build 5 schema is deployed. Save it without, so answers still flow.
      guard case .answer(let answer) = outgoing else { return String(describing: error) }
      do {
        _ = try await db.save(RecordCodec.legacyRecord(answer))
        try? FileManager.default.removeItem(at: file(for: outgoing))
        let event = Event(
          id: UUID().uuidString, name: "answer-saved-legacy",
          detail: "\(answer.id) without deployment=\(answer.deployment): \(error.localizedDescription)",
          at: Date(), source: "outbox", locked: !LockProbe.protectedDataAvailable())
        EventLog.append(LogLine(event: event))
        return nil
      } catch {
        return String(describing: error)
      }
    } catch {
      return String(describing: error)
    }
  }

  /// Retries what is pending, answers first (`OutboxRule.order`), leaving out `excluding` (record names a caller is
  /// sending itself); `answersOnly`, the answers alone. Returns (sent, failed). Records no Event of its own, so a retry
  /// that fails never adds to what it retries.
  static func flush(excluding: Set<String> = [], answersOnly: Bool = false) async -> (Int, Int) {
    var sent = 0
    var failed = 0
    let busy = inFlight.withLock { $0 }
    for outgoing in OutboxRule.order(pending(), excluding: excluding.union(busy)) {
      if answersOnly, case .event = outgoing { continue }
      if await send(outgoing) == nil { sent += 1 } else { failed += 1 }
    }
    return (sent, failed)
  }

  /// This phone's answers not sent yet, by ask id (`OutboxRule.unsent`), which keep their requests in Waiting: those
  /// in the outbox that this process is not sending now. The demo sends nothing, so none there, unless
  /// `-bosunDemoUnsent` asks for its answers to stay unsent (the phone offline, for the screenshots and the UI tests).
  static func unsentAnswers() -> [String: String] {
    if BosunConfig.demo, !ProcessInfo.processInfo.arguments.contains("-bosunDemoUnsent") { return [:] }
    let busy = inFlight.withLock { $0 }
    return OutboxRule.unsent(pending().filter { !busy.contains($0.recordName) })
  }
}

enum Source {
  static let app = "app"
  static let intents = "intents"
  static let notify = "notify"
  static let widget = "widget"
}

enum Recorder {
  /// Writes the Event to the App Group log and the outbox, and returns it; call
  /// `upload` to try CloudKit now.
  @discardableResult
  static func event(_ name: String, _ detail: String = "", source: String, locked: Bool? = nil) -> Outgoing {
    let recorded = Event(
      id: UUID().uuidString, name: name, detail: detail, at: Date(), source: source,
      locked: locked ?? !LockProbe.protectedDataAvailable())
    EventLog.append(LogLine(event: recorded))
    let outgoing = Outgoing.event(recorded)
    Outbox.enqueue(outgoing)
    return outgoing
  }

  /// An Event that is not part of a batch the caller uploads: logged, queued, and sent
  /// to CloudKit in the background right away (best effort; the outbox keeps it).
  static func note(_ name: String, _ detail: String = "", source: String, locked: Bool? = nil) {
    let outgoing = event(name, detail, source: source, locked: locked)
    Task.detached { await upload([outgoing], source: source) }
  }

  @discardableResult
  static func answer(
    askId: String, text: String, via: String, source: String, locked: Bool? = nil,
    deployment: String = Deployment.fallback, title: String = "", window: String = ""
  ) -> Outgoing {
    let answer = Answer(
      id: UUID().uuidString, askId: askId, text: text, via: via, at: Date(),
      locked: locked ?? !LockProbe.protectedDataAvailable(), source: source,
      deployment: Deployment.clean(deployment))
    // Queued first: a process killed after this still sends the answer (the app flushes the outbox).
    // Only then is it recorded as answered (which refuses a second answer) and its notification cleared, so
    // nothing says "answered" for an answer never queued: one that could not be queued is only sent, by the
    // caller's upload, and its request stays answerable until its Mac closes it. A queued one stays in Waiting,
    // "Not sent yet", if its upload fails, until the outbox has sent it (`OutboxRule.unsent`); while this
    // process sends it, it is in flight (`Outbox.sending`; the demo sends nothing).
    let outgoing = Outgoing.answer(answer)
    let queued = Outbox.enqueue(outgoing)
    if !BosunConfig.demo { Outbox.sending(outgoing) }
    EventLog.append(LogLine(answer: answer))
    guard queued else {
      let failed = Event(
        id: UUID().uuidString, name: "enqueue-failed", detail: "\(answer.id) askId=\(askId)", at: Date(),
        source: source, locked: answer.locked)
      EventLog.append(LogLine(event: failed))
      return outgoing
    }
    AnsweredAsks.add(askId, text: text)
    // The ids AnsweredAsks ignores (no ask at hand) have nothing to record or clear.
    if !askId.isEmpty, askId != "none", askId != "unknown" {
      HistoryStore.add(
        HistoryEntry(
          askId: askId, deployment: answer.deployment, window: window, title: title,
          at: Date(), outcome: .answered(text: text, via: via)))
      Task { await DeliveredNotifications.remove(askId: askId) }
    }
    return outgoing
  }

  /// Other… on a proposal: my words queued as an Answer (`via in-app-other`), which bosun records as a note and
  /// sends to the orchestrator. Never recorded as answered: the request stays in Waiting, its notification and
  /// card stay, and Approve or Reject still follow.
  static func proposalNote(askId: String, text: String, deployment: String) -> Outgoing {
    let answer = Answer(
      id: UUID().uuidString, askId: askId, text: text, via: ProposalNote.via, at: Date(),
      locked: !LockProbe.protectedDataAvailable(), source: Source.app,
      deployment: Deployment.clean(deployment))
    let outgoing = Outgoing.answer(answer)
    Outbox.enqueue(outgoing)
    EventLog.append(LogLine(answer: answer))
    return outgoing
  }

  /// Best effort: the caller's records first; then, when they all went (the phone gets through), the answers earlier
  /// uploads left in the outbox (the app sends the events it left when it comes to the front). An answer that fails
  /// leaves an `upload-failed` Event in the outbox beside it, so the Mac hears of it once something gets through
  /// (task:2026-12-12/3skyc8 found none had); another record's failure is logged here only. Returns the record names
  /// that did not go.
  @discardableResult
  static func upload(_ items: [Outgoing], source: String) async -> Set<String> {
    var failed: Set<String> = []
    for outgoing in items {
      guard let err = await Outbox.send(outgoing) else { continue }
      failed.insert(outgoing.recordName)
      if case .answer(let answer) = outgoing {
        event("upload-failed", "\(outgoing.recordName) askId=\(answer.askId): \(err)", source: source)
      } else {
        let event = Event(
          id: UUID().uuidString, name: "upload-failed", detail: "\(outgoing.recordName): \(err)",
          at: Date(), source: source, locked: !LockProbe.protectedDataAvailable())
        EventLog.append(LogLine(event: event))
      }
    }
    if failed.isEmpty, !BosunConfig.demo {
      _ = await Outbox.flush(excluding: Set(items.map(\.recordName)), answersOnly: true)
    }
    return failed
  }
}
