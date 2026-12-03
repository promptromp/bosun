// The state this phone last set on a card, kept in the App Group.
import Foundation

/// The state this phone last set on a card (App Group), in case `Activity.content` reports
/// an update late (a guess, not established: the logs carry both states to tell).
enum CardMemory {
  private struct Saved: Codable {
    var activityId: String
    var state: CardState
  }

  private static var file: URL { GroupFiles.root.appendingPathComponent("card-last.json") }

  static func load(activityId: String) -> CardState? {
    guard let data = try? Data(contentsOf: file),
      let saved = try? JSONDecoder().decode(Saved.self, from: data),
      saved.activityId == activityId
    else { return nil }
    return saved.state
  }

  static func save(activityId: String, _ state: CardState) {
    if let data = try? JSONEncoder().encode(Saved(activityId: activityId, state: state)) {
      try? data.write(to: file, options: [.atomic])
    }
  }
}
