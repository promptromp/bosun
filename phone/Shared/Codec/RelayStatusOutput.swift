// What `BosunRelay status --json` prints: the snapshot the running relay last wrote to `status.json`, with
// `contract` and `running` added. bosun's `phone relay status` reads it, so its fields only grow, and it always
// holds `contract` and `running`. `loginItem` is read when `status --json` runs, never kept in `status.json`.
import Foundation

enum RelayStatusOutput {
  static let contract = 1

  /// `status.json`'s bytes: ISO 8601 dates, sorted keys; a field that is nil is left out.
  static func encode(_ status: RelayStatus) throws -> Data {
    try JSONLines.encoder().encode(status)
  }

  /// What the relay writes while it can't start its loop: why, and nothing else.
  static func misconfigured(_ reason: String, build: String, label: String? = nil) -> RelayStatus {
    RelayStatus(
      health: .misconfigured, lastGoodPoll: nil, lastError: reason, pausedUntil: nil, openAsks: 0,
      build: build, label: label)
  }

  /// The job's label the snapshot recorded, if it is one (`LoginItem.isLabel`).
  static func label(in snapshot: Data?) -> String? {
    guard let object = parse(snapshot), let label = object["label"] as? String, LoginItem.isLabel(label)
    else { return nil }
    return label
  }

  /// The snapshot's object (none, or one that doesn't parse, counts as empty) with `contract` and `running`, and
  /// `loginItem` when the relay could read the switch.
  static func json(snapshot: Data?, running: Bool, loginItem: LoginItem.State? = nil) -> Data {
    var object = parse(snapshot) ?? [:]
    object["contract"] = contract
    object["running"] = running
    if let loginItem { object["loginItem"] = LoginItem.word(loginItem) }
    let options: JSONSerialization.WritingOptions = [.sortedKeys, .withoutEscapingSlashes]
    return (try? JSONSerialization.data(withJSONObject: object, options: options))
      ?? Data(minimal(running: running).utf8)
  }

  private static func parse(_ snapshot: Data?) -> [String: Any]? {
    guard let snapshot else { return nil }
    return try? JSONSerialization.jsonObject(with: snapshot) as? [String: Any]
  }

  /// The object with only `contract` and `running`: what is printed when nothing better can be.
  static func minimal(running: Bool) -> String {
    "{\"contract\":\(contract),\"running\":\(running)}"
  }
}
