import AVFoundation
import Speech
import SwiftUI
import UserNotifications

/// How a permission reads on this screen.
enum PermissionState: String {
    case on = "On", off = "Off", notAsked = "Not asked"

    /// One state for two permissions: on only when both are granted; off when either is refused.
    static func combine(_ states: [PermissionState]) -> PermissionState {
        if states.contains(.off) { return .off }
        return states.allSatisfy { $0 == .on } ? .on : .notAsked
    }
}

struct SettingsView: View {
    @EnvironmentObject private var model: PhoneModel
    @Environment(\.scenePhase) private var scenePhase
    @AppStorage("diagnosticsShown") private var diagnosticsShown = false
    @State private var unlock = TapUnlock(window: Self.tapWindow)
    @State private var cardShown = false
    @State private var notifications = PermissionState.notAsked
    @State private var voice = PermissionState.notAsked
    @State private var approveNeedsFaceID = SiriSettings.approveNeedsFaceID

    var body: some View {
        List {
            cardSection
            permissionsSection
            Section("Siri") {
                Toggle("Approve by voice needs Face ID", isOn: $approveNeedsFaceID)
                    .accessibilityIdentifier("settings-siri-faceid")
                    .onChange(of: approveNeedsFaceID) { _, on in SiriSettings.approveNeedsFaceID = on }
            }
            Section("About") {
                HStack {
                    Text("Version")
                    Spacer()
                    Text(Self.version).foregroundStyle(.secondary)
                }
                .contentShape(Rectangle())
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("settings-version")
                .onTapGesture { tapVersion() }
            }
        }
        .navigationTitle("Settings")
        .task { await refreshState() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { Task { await refreshState() } }
        }
    }

    // MARK: Lock-screen card

    private var cardSection: some View {
        Section {
            Toggle("Show the card", isOn: Binding(get: { cardShown }, set: { setCard($0) }))
                .accessibilityIdentifier("settings-show-card")
            VStack(alignment: .leading, spacing: 4) {
                Toggle("Quiet notifications while it shows", isOn: Binding(
                    get: { model.cardSwitches.quietWhileCard },
                    set: { on in
                        var s = model.cardSwitches
                        s.quietWhileCard = on
                        model.setCardSwitches(s)
                    }))
                    .accessibilityIdentifier("settings-quiet")
                Text("Relies on iOS waking the app, which it can't promise. Urgent requests always alert.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            VStack(alignment: .leading, spacing: 4) {
                Button("Start it each morning") { openShortcuts() }
                    .accessibilityIdentifier("settings-morning")
                Text("Add an automation that runs Show bosun card")
                    .font(.footnote).foregroundStyle(.secondary)
            }
        } header: {
            Text("Lock-screen card")
        }
    }

    private func setCard(_ on: Bool) {
        cardShown = on
        Task {
            if on { await model.startCard() } else { await model.endCard() }
            cardShown = CardControl.live() != nil
        }
    }

    private func openShortcuts() {
        guard let url = URL(string: "shortcuts://") else { return }
        UIApplication.shared.open(url)
    }

    // MARK: Permissions

    private var permissionsSection: some View {
        Section("Permissions") {
            permissionRow("Notifications", state: notifications, id: "notifications") {
                _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge])
            }
            permissionRow("Microphone and speech", state: voice, id: "voice") {
                _ = await PhoneModel.requestMicrophone()
                _ = await PhoneModel.requestSpeech()
            }
        }
    }

    /// "Not asked" offers "Allow", which asks iOS (so the app appears in iOS Settings); "Off" can only
    /// be changed in iOS Settings.
    private func permissionRow(_ title: String, state: PermissionState, id: String,
                               ask: @escaping () async -> Void) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            // Side by side when they fit; at the large text sizes the state goes under the name.
            ViewThatFits(in: .horizontal) {
                HStack {
                    Text(title).lineLimit(1)
                    Spacer()
                    Text(state.rawValue).lineLimit(1).foregroundStyle(.secondary)
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text(title)
                    Text(state.rawValue).foregroundStyle(.secondary)
                }
            }
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("settings-\(id)-state")
            switch state {
            case .on: EmptyView()
            case .notAsked:
                Button("Allow") { Task { await ask(); await refreshState() } }
                    .accessibilityIdentifier("settings-\(id)-allow")
            case .off:
                Button("Open Settings") { openSettings() }
                    .accessibilityIdentifier("settings-\(id)-open")
            }
        }
    }

    private func openSettings() {
        guard let url = URL(string: UIApplication.openSettingsURLString) else { return }
        UIApplication.shared.open(url)
    }

    private func refreshState() async {
        cardShown = CardControl.live() != nil
        let s = await UNUserNotificationCenter.current().notificationSettings()
        notifications = Self.state(of: s.authorizationStatus)
        voice = PermissionState.combine([
            Self.state(of: AVAudioApplication.shared.recordPermission),
            Self.state(of: SFSpeechRecognizer.authorizationStatus()),
        ])
    }

    private static func state(of s: UNAuthorizationStatus) -> PermissionState {
        switch s {
        case .authorized, .provisional, .ephemeral: return .on
        case .denied: return .off
        default: return .notAsked
        }
    }

    private static func state(of s: AVAudioApplication.recordPermission) -> PermissionState {
        switch s {
        case .granted: return .on
        case .denied: return .off
        default: return .notAsked
        }
    }

    private static func state(of s: SFSpeechRecognizerAuthorizationStatus) -> PermissionState {
        switch s {
        case .authorized: return .on
        case .denied, .restricted: return .off
        default: return .notAsked
        }
    }

    // MARK: About

    /// The rule is seven taps in 3 s (unit-tested in `TapUnlock`). XCUITest's taps take about a second each,
    /// so a DEBUG build launched with `-bosunTapWindow <seconds>` widens the window for the UI test.
    private static var tapWindow: TimeInterval {
        #if DEBUG
        let args = ProcessInfo.processInfo.arguments
        if let i = args.firstIndex(of: "-bosunTapWindow"), i + 1 < args.count, let t = TimeInterval(args[i + 1]) { return t }
        #endif
        return 3
    }

    private func tapVersion() {
        if unlock.tap(at: Date()) { diagnosticsShown.toggle() }
    }

    private static var version: String {
        let info = Bundle.main.infoDictionary
        let short = info?["CFBundleShortVersionString"] as? String ?? "?"
        let build = info?["CFBundleVersion"] as? String ?? "?"
        return "\(short) (\(build))"
    }
}
