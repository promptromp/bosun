// Where compose opens (docs/phone-app.md, "Compose"): on an iPhone with iOS 26, the tab bar's own trailing circle (a
// tab in the slot iOS gives search, which opens the sheet instead of a screen); on an iPad's wide window, and before
// iOS 26, a toolbar button beside Settings. Either shows only while some Mac takes compose.
import SwiftUI

enum ComposePlacement {
  /// Whether the tab bar holds the button: a bar at the bottom (compact width) that puts a search tab apart from the
  /// others, which only iOS 26's does.
  static func inTabBar(_ sizeClass: UserInterfaceSizeClass?) -> Bool {
    guard #available(iOS 26, *) else { return false }
    return sizeClass != .regular
  }

  /// Whether the toolbar holds it: where the tab bar does not, while a Mac takes compose.
  static func inToolbar(_ sizeClass: UserInterfaceSizeClass?, macs: [MacRecord]) -> Bool {
    !inTabBar(sizeClass) && !FromYou.targets(macs).isEmpty
  }

  static let symbol = "square.and.pencil"
  static let label = "New for bosun"
}

/// The toolbar's compose button, where the tab bar has no place for it.
struct ComposeToolbarButton: View {
  @EnvironmentObject var compose: ComposeModel

  var body: some View {
    Button {
      compose.draft = ComposeDraft()
    } label: {
      Image(systemName: ComposePlacement.symbol).foregroundStyle(Palette.ink)
    }
    .accessibilityLabel(ComposePlacement.label)
    .accessibilityIdentifier("compose-open")
  }
}
