// The app's own Light or Dark, chosen in Settings (docs/design/apps-look.md), or the phone's (System, the default).
// It reaches only the app's own screens: the Lock Screen card and notifications follow the phone's setting.
import Foundation

enum Appearance: String, CaseIterable, Sendable {
  case system, light, dark

  /// The choice as Settings names it.
  var label: String {
    switch self {
    case .system: "System"
    case .light: "Light"
    case .dark: "Dark"
    }
  }

  /// The choice as its file holds it.
  var stored: String { rawValue }

  /// What the file holds; nothing, or anything unknown, is System.
  init(stored: String?) {
    let text = (stored ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    self = Appearance(rawValue: text) ?? .system
  }
}
