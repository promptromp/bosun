import Foundation

// The keep-awake for today in the menu (docs/menu-bar-app.md, "Keeping the Mac awake"): Keep Mac Awake (or Keep
// Awake Longer while one holds) with a choice of hours, Let the Mac Sleep Now while one holds, and Change Your
// Hours…, which opens Settings, where the schedule is. Each runs `bosun awake`, which acts on today only: your hours
// and tomorrow's start stay as they are. Shown only by a bosun whose status has `keep_awake`, the field that came
// with `bosun awake`; what the keep-awake is now is bosun's own line above, never the app's.

/// `keep_awake` in `bosun status --json`: when the keep-awake ends, ISO 8601 with its offset, or nil when the Mac
/// may sleep.
public struct KeepAwake: Decodable, Equatable, Sendable {
  public let until: String?

  public init(until: String?) {
    self.until = until
  }
}

/// The choices of the keep-awake submenu, in minutes.
public enum KeepAwakeChoice {
  public static let minutes = [60, 120, 240]

  /// "1 More Hour" while a keep-awake holds (it moves the end), "For 1 Hour" when none does (it starts one).
  static func title(minutes: Int, held: Bool) -> String {
    let hours = minutes / 60
    let unit = hours == 1 ? "Hour" : "Hours"
    return held ? "\(hours) More \(unit)" : "For \(hours) \(unit)"
  }
}

extension StatusSnapshot {
  /// Whether a keep-awake holds the Mac up now, as bosun says it.
  public var keptAwake: Bool { keepAwake?.until != nil }
}

extension Bosun {
  /// The keep-awake moved `minutes` later (or held that long from now); 45 s, as it waits up to 30 for a `settings
  /// set`. Without `--json`: a refusal's line is on stderr, which a failure shows, and the status says the rest.
  public static func keepAwakeLonger(minutes: Int) -> Command {
    Command(args: ["awake", "longer", String(minutes)], timeout: .seconds(45))
  }

  public static let letSleep = Command(args: ["awake", "sleep"], timeout: .seconds(45))
}

/// The menu's keep-awake section: empty from a bosun without `bosun awake`, and while bosun is stopped (its quit
/// already chose whether the Mac may sleep; Start brings the section back). Greyed while a flow runs, or with a
/// status that is not current (what it would change may have changed).
func awakeSection(_ status: StatusSnapshot, enabled: Bool) -> [MenuItem] {
  guard status.keepAwake != nil, status.level != .stopped else { return [] }
  let held = status.keptAwake
  let choices = KeepAwakeChoice.minutes.map {
    MenuItem(
      id: .keepAwake(minutes: $0), title: KeepAwakeChoice.title(minutes: $0, held: held), enabled: enabled)
  }
  var items = [
    MenuItem(
      id: .awakeMenu, title: held ? "Keep Awake Longer" : "Keep Mac Awake", enabled: enabled,
      children: choices)
  ]
  if held { items.append(MenuItem(id: .letSleep, title: "Let the Mac Sleep Now", enabled: enabled)) }
  items.append(MenuItem(id: .changeHours, title: "Change Your Hours…"))
  return items
}
