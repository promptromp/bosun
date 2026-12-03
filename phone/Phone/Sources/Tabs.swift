import SwiftUI

enum AppTab: String {
    case waiting, history, macs, settings, diagnostics

    /// DEBUG builds only: `-bosunTab <name>` picks the first tab (for screenshots).
    static var launchChoice: AppTab? {
        #if DEBUG
        let args = ProcessInfo.processInfo.arguments
        guard let i = args.firstIndex(of: "-bosunTab"), i + 1 < args.count else { return nil }
        return AppTab(rawValue: args[i + 1])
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
    @State private var selection = AppTab.launchChoice ?? .waiting

    /// `-bosunTab diagnostics` shows the tab for that launch without changing the setting.
    private var diagnosticsShown: Bool { storedDiagnosticsShown || AppTab.launchChoice == .diagnostics }

    var body: some View {
        TabView(selection: $selection) {
            WaitingView()
                .tabItem { Label("Waiting", systemImage: "tray").labelStyle(.iconOnly) }
                .badge(model.waiting.count)
                .tag(AppTab.waiting)
            HistoryView()
                .tabItem { Label("History", systemImage: "clock.arrow.circlepath").labelStyle(.iconOnly) }
                .tag(AppTab.history)
            MacsView()
                .tabItem { Label("Macs", systemImage: "desktopcomputer").labelStyle(.iconOnly) }
                .tag(AppTab.macs)
            NavigationStack { SettingsView() }
                .tabItem { Label("Settings", systemImage: "gearshape").labelStyle(.iconOnly) }
                .tag(AppTab.settings)
            if diagnosticsShown {
                NavigationStack { DiagnosticsView() }
                    .tabItem { Label("Diagnostics", systemImage: "stethoscope").labelStyle(.iconOnly) }
                .tag(AppTab.diagnostics)
            }
        }
        .environmentObject(model)
        // The one load path of the asks: launch, coming to the front, a notification shown or a push
        // arriving while the app runs (`Notification.Name.bosunAsksChanged`), and pull to refresh.
        .task { await model.loadAsks(); await model.loadMacs() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { Task { await model.loadAsks(); await model.loadMacs() } }
        }
        .onReceive(NotificationCenter.default.publisher(for: .bosunAsksChanged)) { _ in
            Task { await model.loadAsks(); await model.loadMacs() }
        }
        .sheet(item: $router.voiceAsk, onDismiss: { Task { await model.loadAsks() } }) { ask in
            NavigationStack { VoiceAnswerView(ask: ask) }
        }
        .sheet(item: $router.chooseAsk, onDismiss: { Task { await model.loadAsks() } }) { ask in
            NavigationStack { ChoiceView(ask: ask) }.environmentObject(model)
        }
    }
}

extension Notification.Name {
    /// Posted when the asks may have changed under the app: a notification shown in the foreground, a push.
    static let bosunAsksChanged = Notification.Name("bosun.asksChanged")
}
