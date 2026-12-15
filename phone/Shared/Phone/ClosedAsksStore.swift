// What the Macs' reports say about requests, cached in the App Group for the card and Siri paths, which cannot
// ask CloudKit in time: the union of their `closed` lists (ClosedKey -> the Mac), of their `missed` answers
// (ClosedKey -> the relay's word) and of their `settled` lists (ClosedKey -> what settled it). Each is written whole
// each time the Macs are read.
import Foundation

/// A `[String: Value]` file in the App Group, read and written whole on its own queue.
struct GroupMapFile<Value: Codable & Sendable>: Sendable {
  let url: @Sendable () -> URL
  let queue: DispatchQueue

  func load() -> [String: Value] {
    queue.sync {
      (try? Data(contentsOf: url())).flatMap { try? JSONDecoder().decode([String: Value].self, from: $0) }
        ?? [:]
    }
  }

  func save(_ map: [String: Value]) {
    queue.sync {
      if let data = try? JSONEncoder().encode(map) {
        try? data.write(to: url(), options: [.atomic])
      }
    }
  }
}

enum ClosedAsksStore {
  private static let file = GroupMapFile<String>(
    url: { GroupFiles.closedAsks }, queue: DispatchQueue(label: "bosun.closed"))

  static func load() -> [String: String] { file.load() }
  static func save(_ closed: [String: String]) { file.save(closed) }
}

/// When each Mac was forgotten (cleaned name -> ISO 8601, `MacForget.stored`), so it stays away across launches.
enum ForgottenMacsStore {
  private static let file = GroupMapFile<String>(
    url: { GroupFiles.forgottenMacs }, queue: DispatchQueue(label: "bosun.forgotten"))

  static func load() -> [String: String] { file.load() }
  static func save(_ forgotten: [String: String]) { file.save(forgotten) }
}

enum MissedAsksStore {
  private static let file = GroupMapFile<String>(
    url: { GroupFiles.missedAsks }, queue: DispatchQueue(label: "bosun.missed"))

  static func load() -> [String: String] { file.load() }
  static func save(_ missed: [String: String]) { file.save(missed) }
}

enum SettledAsksStore {
  private static let file = GroupMapFile<SettledAsk>(
    url: { GroupFiles.settledAsks }, queue: DispatchQueue(label: "bosun.settled"))

  static func load() -> [String: SettledAsk] { file.load() }
  static func save(_ settled: [String: SettledAsk]) { file.save(settled) }
}
