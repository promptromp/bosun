import SwiftUI
import UIKit

enum AppTab: String {
  case waiting, history, macs, settings, diagnostics

  /// DEBUG builds only: `-bosunTab <name>` picks the first tab (for screenshots); `settings` opens Waiting with
  /// the Settings sheet up, Settings being a sheet from the header's gear, not a tab.
  static var launchChoice: AppTab? {
    #if DEBUG
      let args = ProcessInfo.processInfo.arguments
      guard let index = args.firstIndex(of: "-bosunTab"), index + 1 < args.count else { return nil }
      return AppTab(rawValue: args[index + 1])
    #else
      return nil
    #endif
  }
}

struct RootView: View {
  @StateObject private var model = PhoneModel()
  @ObservedObject private var router = AppRouter.shared
  @AppStorage("diagnosticsShown") private var storedDiagnosticsShown = false
  @Environment(\.scenePhase) private var scenePhase
  @Environment(\.horizontalSizeClass) private var horizontalSizeClass
  @Environment(\.colorScheme) private var colorScheme
  @State private var selection = AppTab.launchChoice.flatMap { $0 == .settings ? nil : $0 } ?? .waiting

  init() {
    // Waiting's count is something that waits on you: amber, never the system's red (which means a failure).
    UITabBar.appearance().standardAppearance = Self.tabBar { $0.configureWithDefaultBackground() }
    UITabBar.appearance().scrollEdgeAppearance = Self.tabBar { $0.configureWithTransparentBackground() }
    BosunType.applyToNavigationBars()
  }

  /// The tab bar's look with Waiting's badge in amber. Through each item appearance's badge colours, which iOS 26's
  /// floating tab bar reads, where it ignores `UITabBarItem.appearance().badgeColor`; the background as the system's
  /// own (iOS 18: a bar at rest, clear at the scroll edge; iOS 26 draws its glass either way).
  private static func tabBar(_ background: (UITabBarAppearance) -> Void) -> UITabBarAppearance {
    let tabs = UITabBarAppearance()
    background(tabs)
    let layouts = [
      tabs.stackedLayoutAppearance, tabs.inlineLayoutAppearance, tabs.compactInlineLayoutAppearance,
    ]
    for item in layouts {
      for state in [item.normal, item.selected] {
        state.badgeBackgroundColor = UIColor(Palette.amber)
        state.badgeTextAttributes = [.foregroundColor: UIColor(Palette.Card.onAmber)]
      }
    }
    return tabs
  }

  /// The iPad's full-width bar at the top (a regular width): its badge is the system's red whatever the appearance
  /// says, so the count goes into the icon there (`WaitingTabIcon`). A narrow iPad window and the iPhone have a tab
  /// bar, whose badge is amber through `tabBar(_:)`.
  private var drawsCountInIcon: Bool {
    UIDevice.current.userInterfaceIdiom == .pad && horizontalSizeClass == .regular && !model.waiting.isEmpty
  }

  @ViewBuilder private var waitingTabLabel: some View {
    let count = model.waiting.count
    let icon = WaitingTabIcon.image(
      count: count, selected: selection == .waiting,
      traits: UITraitCollection(userInterfaceStyle: colorScheme == .dark ? .dark : .light))
    if drawsCountInIcon, let icon {
      // The system's badge says the count to VoiceOver; the drawn one does it through the label.
      Label {
        Text("Waiting, \(count) waiting")
      } icon: {
        Image(uiImage: icon).renderingMode(.original)
      }
      .labelStyle(.iconOnly)
      .accessibilityIdentifier(WaitingTabIcon.identifier)
    } else {
      Label("Waiting", systemImage: "tray").labelStyle(.iconOnly)
    }
  }

  /// `-bosunTab diagnostics` shows the tab for that launch without changing the setting.
  private var diagnosticsShown: Bool { storedDiagnosticsShown || AppTab.launchChoice == .diagnostics }

  var body: some View {
    TabView(selection: $selection) {
      WaitingView()
        .tabItem { waitingTabLabel }
        .badge(drawsCountInIcon ? 0 : model.waiting.count)
        .tag(AppTab.waiting)
      HistoryView()
        .tabItem { Label("History", systemImage: "clock.arrow.circlepath").labelStyle(.iconOnly) }
        .tag(AppTab.history)
      MacsView()
        .tabItem { Label("Macs", systemImage: "desktopcomputer").labelStyle(.iconOnly) }
        .tag(AppTab.macs)
      if diagnosticsShown {
        NavigationStack { DiagnosticsView() }
          .tabItem { Label("Diagnostics", systemImage: "stethoscope").labelStyle(.iconOnly) }
          .tag(AppTab.diagnostics)
      }
    }
    .tint(Palette.action)
    .environmentObject(model)
    // The one load path of the asks: launch, coming to the front, a notification shown or a push
    // arriving while the app runs (`Notification.Name.bosunAsksChanged`), and pull to refresh.
    .task {
      await model.loadAsks()
      await model.loadMacs()
    }
    // A link to a page of Waiting (the Lock Screen card's or the Live Activity's Other… or long command) shows it,
    // whichever tab was in front.
    .onChange(of: router.otherAskId) { _, id in if id != nil { selection = .waiting } }
    .onChange(of: router.reviewAskId) { _, id in if id != nil { selection = .waiting } }
    .onChange(of: scenePhase) { _, phase in
      if phase == .active {
        Task {
          await model.loadAsks()
          await model.loadMacs()
        }
      }
    }
    .onReceive(NotificationCenter.default.publisher(for: .bosunAsksChanged)) { _ in
      Task {
        await model.loadAsks()
        await model.loadMacs()
      }
    }
    .sheet(isPresented: $router.settingsShown) {
      NavigationStack {
        SettingsView().toolbar {
          ToolbarItem(placement: .confirmationAction) {
            Button("Done") { router.settingsShown = false }.accessibilityIdentifier("settings-done")
          }
        }
      }
      .environmentObject(model)
      .tint(Palette.action)
    }
    // An answer started from a notification or the card comes over Settings: the sheet goes first.
    .onChange(of: router.voiceAsk) { _, ask in if ask != nil { router.settingsShown = false } }
    .onChange(of: router.chooseAsk) { _, ask in if ask != nil { router.settingsShown = false } }
    .onChange(of: router.reviewAskId) { _, id in
      guard id != nil else { return }
      router.settingsShown = false
      selection = .waiting
    }
    .onChange(of: router.otherAskId) { _, id in
      guard id != nil else { return }
      router.settingsShown = false
      selection = .waiting
    }
    .onAppear { if AppTab.launchChoice == .settings { router.settingsShown = true } }
    // Settings' Appearance on the app's windows: from the first screen, and as soon as it changes.
    .onAppear { AppearanceWindows.apply(model.appearance) }
    .onChange(of: model.appearance) { _, choice in AppearanceWindows.apply(choice) }
    .sheet(
      item: $router.voiceAsk,
      onDismiss: { Task { await model.loadAsks() } },
      content: { ask in NavigationStack { VoiceAnswerView(ask: ask) } }
    )
    .sheet(
      item: $router.chooseAsk,
      onDismiss: { Task { await model.loadAsks() } },
      content: { ask in NavigationStack { ChoiceView(ask: ask) }.environmentObject(model) }
    )
  }
}

extension Notification.Name {
  /// Posted when the asks may have changed under the app: a notification shown in the foreground, a push.
  static let bosunAsksChanged = Notification.Name("bosun.asksChanged")
}
