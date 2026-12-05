// What the Macs' reports say about requests, cached in the App Group for the card and Siri paths, which cannot
// ask CloudKit in time: the union of their `closed` lists (ClosedKey -> the Mac) and of their `missed` answers
// (ClosedKey -> the relay's word). Both are written whole by the app each time it reads the Macs.
import Foundation

/// A `[String: String]` file in the App Group, read and written whole on its own queue.
struct GroupMapFile: Sendable {
  let url: @Sendable () -> URL
  let queue: DispatchQueue

  func load() -> [String: String] {
    queue.sync {
      (try? Data(contentsOf: url())).flatMap { try? JSONDecoder().decode([String: String].self, from: $0) }
        ?? [:]
    }
  }

  func save(_ map: [String: String]) {
    queue.sync {
      if let data = try? JSONEncoder().encode(map) {
        try? data.write(to: url(), options: [.atomic])
      }
    }
  }
}

enum ClosedAsksStore {
  private static let file = GroupMapFile(
    url: { GroupFiles.closedAsks }, queue: DispatchQueue(label: "bosun.closed"))

  static func load() -> [String: String] { file.load() }
  static func save(_ closed: [String: String]) { file.save(closed) }
}

/// When each Mac was forgotten (cleaned name -> ISO 8601, `MacForget.stored`), so it stays away across launches.
enum ForgottenMacsStore {
  private static let file = GroupMapFile(
    url: { GroupFiles.forgottenMacs }, queue: DispatchQueue(label: "bosun.forgotten"))

  static func load() -> [String: String] { file.load() }
  static func save(_ forgotten: [String: String]) { file.save(forgotten) }
}

enum MissedAsksStore {
  private static let file = GroupMapFile(
    url: { GroupFiles.missedAsks }, queue: DispatchQueue(label: "bosun.missed"))

  static func load() -> [String: String] { file.load() }
  static func save(_ missed: [String: String]) { file.save(missed) }
}
