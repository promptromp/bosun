// Settings' Appearance (`Appearance`, docs/design/apps-look.md): kept in the app's folder, and set on the app's
// windows, so that every screen, sheet and alert follows it. System hands the choice back to the phone.
import UIKit

enum AppearanceStore {
  static func load() -> Appearance {
    Appearance(stored: try? String(contentsOf: GroupFiles.appearance, encoding: .utf8))
  }

  static func save(_ appearance: Appearance) {
    try? appearance.stored.write(to: GroupFiles.appearance, atomically: true, encoding: .utf8)
  }
}

enum AppearanceWindows {
  @MainActor static func apply(_ appearance: Appearance) {
    let style: UIUserInterfaceStyle =
      switch appearance {
      case .system: .unspecified
      case .light: .light
      case .dark: .dark
      }
    for case let scene as UIWindowScene in UIApplication.shared.connectedScenes {
      for window in scene.windows { window.overrideUserInterfaceStyle = style }
    }
  }
}
