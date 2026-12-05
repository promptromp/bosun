import AVFoundation
import Speech
import SwiftUI
import UserNotifications

/// How a permission reads on this screen.
enum PermissionState: String {
  case on = "On"
  case off = "Off"
  case notAsked = "Not asked"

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
  /// Whether iOS lets bosun show Live Activities (its own switch in iOS Settings).
  @State private var cardsAllowed = true
  @State private var notifications = PermissionState.notAsked
  @State private var voice = PermissionState.notAsked
  @State private var approveNeedsFaceID = SiriSettings.approveNeedsFaceID

  var body: some View {
    BosunList {
      cardSection
      permissionsSection
      Section("Siri") {
        Toggle("Approve by voice needs Face ID", isOn: $approveNeedsFaceID)
          .accessibilityIdentifier("settings-siri-faceid")
          .onChange(of: approveNeedsFaceID) { _, on in SiriSettings.approveNeedsFaceID = on }
      }
      appearanceSection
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

  // MARK: Appearance

  private var appearanceSection: some View {
    Section {
      Picker(
        "Appearance", selection: Binding(get: { model.appearance }, set: { model.setAppearance($0) })
      ) {
        ForEach(Appearance.allCases, id: \.self) { Text($0.label).tag($0) }
      }
      .pickerStyle(.segmented)
      .accessibilityIdentifier("settings-appearance")
    } header: {
      Text("Appearance")
    } footer: {
      Text("System follows the phone. The Lock Screen card and notifications always follow the phone.")
    }
  }

  // MARK: Lock-screen card

  private var cardSection: some View {
    Section {
      VStack(alignment: .leading, spacing: 4) {
        Toggle("Show the card", isOn: Binding(get: { model.cardSwitches.card }, set: { setCard($0) }))
          .accessibilityIdentifier("settings-show-card")
        Text(cardNote)
          .font(.footnote).foregroundStyle(.secondary)
          .accessibilityIdentifier("settings-card-note")
        if model.cardSwitches.card, !cardsAllowed {
          Button("Open Settings") { openSettings() }
        }
      }
      VStack(alignment: .leading, spacing: 4) {
        Toggle(
          "Quiet notifications while it shows",
          isOn: Binding(
            get: { model.cardSwitches.quietWhileCard },
            set: { on in
              var switches = model.cardSwitches
              switches.quietWhileCard = on
              model.setCardSwitches(switches)
            })
        )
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

  /// What the switch means, or that iOS has bosun's Live Activities off.
  private var cardNote: String {
    guard model.cardSwitches.card else {
      return "No card on the Lock Screen, also not from Siri or Shortcuts."
    }
    guard cardsAllowed else { return "Live Activities are off for bosun in iOS Settings." }
    return "Shows what's waiting on the Lock Screen. Swipe it away for now: it comes back with the next new "
      + "request, once bosun is open."
  }

  /// The setting first; on, a card at once (idle when nothing waits, so new requests can show on it while the app
  /// is closed); off, every card ends.
  private func setCard(_ on: Bool) {
    var switches = model.cardSwitches
    switches.card = on
    model.setCardSwitches(switches)
    Task {
      if on { await model.startCard() } else { await model.endCard() }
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
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [
          .alert, .sound, .badge,
        ])
      }
      permissionRow("Microphone and speech", state: voice, id: "voice") {
        _ = await PhoneModel.requestMicrophone()
        _ = await PhoneModel.requestSpeech()
      }
    }
  }

  /// "Not asked" offers "Allow", which asks iOS (so the app appears in iOS Settings); "Off" can only
  /// be changed in iOS Settings.
  private func permissionRow(
    _ title: String, state: PermissionState, id: String,
    ask: @escaping () async -> Void
  ) -> some View {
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
        Button("Allow") {
          Task {
            await ask()
            await refreshState()
          }
        }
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
    cardsAllowed = CardControl.enabled
    let settings = await UNUserNotificationCenter.current().notificationSettings()
    notifications = Self.state(of: settings.authorizationStatus)
    voice = PermissionState.combine([
      Self.state(of: AVAudioApplication.shared.recordPermission),
      Self.state(of: SFSpeechRecognizer.authorizationStatus()),
    ])
  }

  private static func state(of status: UNAuthorizationStatus) -> PermissionState {
    switch status {
    case .authorized, .provisional, .ephemeral: return .on
    case .denied: return .off
    default: return .notAsked
    }
  }

  private static func state(of permission: AVAudioApplication.recordPermission) -> PermissionState {
    switch permission {
    case .granted: return .on
    case .denied: return .off
    default: return .notAsked
    }
  }

  private static func state(of status: SFSpeechRecognizerAuthorizationStatus) -> PermissionState {
    switch status {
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
      if let index = args.firstIndex(of: "-bosunTapWindow"), index + 1 < args.count {
        if let window = TimeInterval(args[index + 1]) { return window }
      }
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
