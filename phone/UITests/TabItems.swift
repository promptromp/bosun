// The app's tabs as the UI tests reach them: on an iPhone, the tab bar at the bottom; on an iPad, iPadOS's floating
// bar at the top, whose items are not a tab bar's but buttons named by their SF Symbol (`Tabs.swift`'s images).
import XCTest

enum TabItem: Int, CaseIterable {
  case waiting, history, macs, diagnostics

  /// The symbol a tab's button carries as its identifier on an iPad.
  var symbol: String {
    switch self {
    case .waiting: return "tray"
    case .history: return "clock.arrow.circlepath"
    case .macs: return "desktopcomputer"
    case .diagnostics: return "stethoscope"
    }
  }
}

extension XCUIApplication {
  /// Whether the tabs are a tab bar's (an iPhone, or an iPad's narrowest window), not the iPad's floating bar, which
  /// exposes no badge either.
  var hasTabBar: Bool { tabBars.firstMatch.exists }

  /// A tab's button, to tap.
  func tab(_ item: TabItem) -> XCUIElement {
    hasTabBar
      ? tabBars.buttons.element(boundBy: item.rawValue) : buttons.matching(identifier: item.symbol).firstMatch
  }

  /// How many tabs show: three, or four with Diagnostics.
  var tabCount: Int {
    hasTabBar
      ? tabBars.buttons.count
      : TabItem.allCases.filter { buttons.matching(identifier: $0.symbol).firstMatch.exists }.count
  }
}
