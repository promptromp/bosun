// What `BosunRelay status --json` prints: the snapshot the running relay last wrote to `status.json`, with
// `contract` and `running` added. bosun's `phone relay status` reads it, so its fields only grow, and it always
// holds `contract` and `running`.
import Foundation

enum RelayStatusOutput {
  static let contract = 1

  /// `status.json`'s bytes: ISO 8601 dates, sorted keys; a field that is nil is left out.
  static func encode(_ status: RelayStatus) throws -> Data {
    try JSONLines.encoder().encode(status)
  }

  /// What the relay writes while it can't start its loop: why, and nothing else.
  static func misconfigured(_ reason: String, build: String) -> RelayStatus {
    RelayStatus(
      health: .misconfigured, lastGoodPoll: nil, lastError: reason, pausedUntil: nil, openAsks: 0,
      build: build)
  }

  /// The snapshot's object (none, or one that doesn't parse, counts as empty) with `contract` and `running`.
  static func json(snapshot: Data?, running: Bool) -> Data {
    var object: [String: Any] = [:]
    if let snapshot, let parsed = try? JSONSerialization.jsonObject(with: snapshot) as? [String: Any] {
      object = parsed
    }
    object["contract"] = contract
    object["running"] = running
    let options: JSONSerialization.WritingOptions = [.sortedKeys, .withoutEscapingSlashes]
    return (try? JSONSerialization.data(withJSONObject: object, options: options))
      ?? Data(minimal(running: running).utf8)
  }

  /// The object with only `contract` and `running`: what is printed when nothing better can be.
  static func minimal(running: Bool) -> String {
    "{\"contract\":\(contract),\"running\":\(running)}"
  }
}
