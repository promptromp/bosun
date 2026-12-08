// The records written to and read from CKRecord.
import CloudKit
import Foundation

enum RecordCodec {
  /// `zone` nil: the default zone (the query subscription's); else e.g. `AsksZone.id`.
  static func record(_ ask: Ask, zone: CKRecordZone.ID? = nil) -> CKRecord {
    let id = zone.map { CKRecord.ID(recordName: ask.askId, zoneID: $0) } ?? CKRecord.ID(recordName: ask.askId)
    let ckRecord = CKRecord(recordType: RecordType.ask, recordID: id)
    ckRecord["askId"] = ask.askId
    ckRecord["title"] = ask.title
    ckRecord["body"] = ask.body
    ckRecord["variant"] = ask.variant.rawValue
    ckRecord["window"] = ask.window
    ckRecord["category"] = ask.category
    ckRecord["meta"] = ask.meta.packed
    ckRecord["sentAt"] = ask.sentAt
    let effect = Effect.clean(ask.effect)
    if !effect.isEmpty { ckRecord["effect"] = effect }
    let subtitle = Subtitle.clean(ask.subtitle)
    if !subtitle.isEmpty { ckRecord["subtitle"] = subtitle }
    if !ask.command.isEmpty { ckRecord["command"] = ask.command }
    return ckRecord
  }

  static func record(_ answer: Answer) -> CKRecord {
    let ckRecord = CKRecord(recordType: RecordType.answer, recordID: CKRecord.ID(recordName: answer.id))
    ckRecord["askId"] = answer.askId
    ckRecord["text"] = answer.text
    ckRecord["via"] = answer.via
    ckRecord["at"] = answer.at
    ckRecord["locked"] = Int64(answer.locked ? 1 : 0)
    ckRecord["source"] = answer.source
    ckRecord["deployment"] = answer.deployment
    return ckRecord
  }

  /// The same Answer without the field build 5 added, for a Production schema that does
  /// not have it yet (CloudKit refuses a record with an unknown field there).
  static func legacyRecord(_ answer: Answer) -> CKRecord {
    let ckRecord = record(answer)
    ckRecord["deployment"] = nil
    return ckRecord
  }

  static func record(_ event: Event) -> CKRecord {
    let ckRecord = CKRecord(recordType: RecordType.event, recordID: CKRecord.ID(recordName: event.id))
    ckRecord["name"] = event.name
    ckRecord["detail"] = event.detail
    ckRecord["at"] = event.at
    ckRecord["source"] = event.source
    ckRecord["locked"] = Int64(event.locked ? 1 : 0)
    return ckRecord
  }

  static func record(_ outgoing: Outgoing) -> CKRecord {
    switch outgoing {
    case .answer(let answer): return record(answer)
    case .event(let event): return record(event)
    }
  }

  static func ask(_ record: CKRecord) -> Ask? {
    guard record.recordType == RecordType.ask else { return nil }
    let meta = AskMeta(packed: record["meta"] as? String)
    return Ask(
      askId: (record["askId"] as? String) ?? record.recordID.recordName,
      title: (record["title"] as? String) ?? "",
      body: (record["body"] as? String) ?? "",
      variant: Variant(lenient: (record["variant"] as? String) ?? meta?.variant.rawValue),
      window: (record["window"] as? String) ?? meta?.window ?? "bosun",
      category: AskCategory.lenient((record["category"] as? String) ?? meta?.category),
      sentAt: (record["sentAt"] as? Date) ?? record.creationDate ?? Date(timeIntervalSince1970: 0),
      deployment: meta?.deployment ?? Deployment.fallback,
      donation: meta?.donation ?? .v1,
      options: meta?.options ?? [],
      recommended: meta?.recommended,
      effect: Effect.clean(record["effect"] as? String),
      subtitle: Subtitle.clean(record["subtitle"] as? String),
      command: (record["command"] as? String).flatMap { $0.count <= CommandAsk.limit ? $0 : nil } ?? ""
    )
  }

  static func answer(_ record: CKRecord) -> Answer? {
    guard record.recordType == RecordType.answer else { return nil }
    return Answer(
      id: record.recordID.recordName,
      askId: (record["askId"] as? String) ?? "",
      text: (record["text"] as? String) ?? "",
      via: (record["via"] as? String) ?? "",
      at: (record["at"] as? Date) ?? record.creationDate ?? Date(timeIntervalSince1970: 0),
      locked: lockedFlag(record["locked"]),
      source: (record["source"] as? String) ?? "",
      deployment: Deployment.clean(record["deployment"] as? String)
    )
  }

  static func event(_ record: CKRecord) -> Event? {
    guard record.recordType == RecordType.event else { return nil }
    return Event(
      id: record.recordID.recordName,
      name: (record["name"] as? String) ?? "",
      detail: (record["detail"] as? String) ?? "",
      at: (record["at"] as? Date) ?? record.creationDate ?? Date(timeIntervalSince1970: 0),
      source: (record["source"] as? String) ?? "",
      locked: lockedFlag(record["locked"])
    )
  }

  // The Mac, Closes and Command records live in the default zone: the alerting subscriptions never fire for them.

  static func record(_ mac: MacRecord) -> CKRecord {
    record(deployment: mac.deployment, reportedAt: mac.reportedAt, statusJSON: mac.status.json)
  }

  /// The Mac record from status text already encoded (the relay keeps the fields it doesn't know).
  static func record(deployment: String, reportedAt: Date, statusJSON: String) -> CKRecord {
    let ckRecord = CKRecord(
      recordType: RecordType.mac, recordID: CKRecord.ID(recordName: MacRecord.recordName(deployment)))
    ckRecord["deployment"] = deployment
    ckRecord["reportedAt"] = reportedAt
    ckRecord["status"] = statusJSON
    return ckRecord
  }

  static func macRecord(_ record: CKRecord) -> MacRecord? {
    guard record.recordType == RecordType.mac, let deployment = record["deployment"] as? String,
      let reportedAt = record["reportedAt"] as? Date
    else { return nil }
    return MacRecord(
      deployment: deployment, reportedAt: reportedAt,
      status: MacStatus.decode((record["status"] as? String) ?? ""))
  }

  /// A Mac's Closes record, in the default zone like its Mac record: a custom zone would set off the alerting
  /// database subscription.
  static func record(_ closes: MacCloses) -> CKRecord {
    let ckRecord = CKRecord(
      recordType: RecordType.closes,
      recordID: CKRecord.ID(recordName: MacCloses.recordName(closes.deployment)))
    ckRecord["deployment"] = closes.deployment
    ckRecord["savedAt"] = closes.savedAt
    ckRecord["closed"] = MacCloses.closedJSON(closes.closed)
    return ckRecord
  }

  /// nil without the type, the deployment or the time; a missing or unreadable list reads as none.
  static func closes(_ record: CKRecord) -> MacCloses? {
    guard record.recordType == RecordType.closes, let deployment = record["deployment"] as? String,
      let savedAt = record["savedAt"] as? Date
    else { return nil }
    return MacCloses(
      deployment: deployment, savedAt: savedAt,
      closed: MacCloses.decodeClosed((record["closed"] as? String) ?? ""))
  }

  /// A Command's field of photos (`LIST<ASSET>`), the one place its name is written.
  static let photosKey = "photos"
  /// Every other field of a Command: what a read that does not need the photos asks for, so that it never downloads
  /// them (the relay's poll, claim and finish, the phone's re-read and cancel).
  static let commandKeys = [
    "commandId", "deployment", "action", "args", "requestedAt", "state", "result", "finishedAt",
  ]

  /// The record of `command`, with `photos` (files of JPEGs) as its assets when there are any.
  static func record(_ command: Command, photos: [URL] = []) -> CKRecord {
    let ckRecord = CKRecord(
      recordType: RecordType.command, recordID: CKRecord.ID(recordName: Command.recordName(command.commandId))
    )
    ckRecord["commandId"] = command.commandId
    ckRecord["deployment"] = command.deployment
    ckRecord["action"] = command.action.rawValue
    ckRecord["args"] = command.argsJSON
    ckRecord["requestedAt"] = command.requestedAt
    ckRecord["state"] = command.state.rawValue
    ckRecord["result"] = command.result
    ckRecord["finishedAt"] = command.finishedAt
    if !photos.isEmpty { ckRecord[photosKey] = photos.map(CKAsset.init(fileURL:)) }
    return ckRecord
  }

  /// Takes a Command's photos out of its record (set only on a command that had some: a save naming a field the
  /// schema lacks would fail).
  static func clearPhotos(_ record: CKRecord) {
    record[photosKey] = nil
  }

  /// Sets a Command record's outcome fields, the one place their names are written for an update. Used on a
  /// record that `command(_:)` can't read as well as on one it can.
  static func setOutcome(_ record: CKRecord, state: CommandState, result: String, at finishedAt: Date) {
    record["state"] = state.rawValue
    record["result"] = result
    record["finishedAt"] = finishedAt
  }

  /// nil when the action or state is not a known value or a required field is missing.
  static func command(_ record: CKRecord) -> Command? {
    guard record.recordType == RecordType.command,
      let commandId = record["commandId"] as? String, let deployment = record["deployment"] as? String,
      let action = (record["action"] as? String).flatMap(CommandAction.init(rawValue:)),
      let args = (record["args"] as? String).flatMap(Command.decodeArgs),
      let requestedAt = record["requestedAt"] as? Date,
      let state = (record["state"] as? String).flatMap(CommandState.init(rawValue:))
    else { return nil }
    return Command(
      commandId: commandId, deployment: deployment, action: action, args: args,
      requestedAt: requestedAt, state: state, result: (record["result"] as? String) ?? "",
      finishedAt: record["finishedAt"] as? Date)
  }

  private static func lockedFlag(_ value: Any?) -> Bool {
    if let number = value as? NSNumber { return number.int64Value != 0 }
    if let integer = value as? Int64 { return integer != 0 }
    return false
  }
}
