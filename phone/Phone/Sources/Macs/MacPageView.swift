// A Mac's page: its state, schedule, agents, bosun's version and Stop or Start. A control opens the
// command sheet; nothing here runs anything. The schedule shows what the Mac reported; its Edit opens
// `ScheduleEditSheet`.
import SwiftUI

extension Command: Identifiable, Hashable {
  var id: String { commandId }
  func hash(into hasher: inout Hasher) { hasher.combine(commandId) }
}

struct MacPageView: View {
  @EnvironmentObject var model: PhoneModel
  @ObservedObject private var router = AppRouter.shared
  let deployment: String
  @State private var command: Command?
  @State private var tell: TellTarget?
  @State private var editing: ScheduleDraft?
  /// The version an update sheet names, taken when the sheet opens so it cannot change under it.
  @State private var sheetVersion: String?
  @Environment(\.dynamicTypeSize) private var typeSize

  /// At the accessibility sizes the sheet needs the whole screen.
  private var detents: Set<PresentationDetent> {
    typeSize.isAccessibilitySize ? [.large] : [.medium, .large]
  }

  private var record: MacRecord? { model.macs.first { Deployment.clean($0.deployment) == deployment } }
  private var status: MacStatus { record?.status ?? MacStatus() }
  private var controls: MacControls { MacControls(status) }
  private var mac: String { MacName.text(deployment, macs: model.macs) }

  var body: some View {
    BosunList {
      stateSection
      scheduleSection
      agentsSection
      bosunSection
      tellSection
      runSection
      ForgetMacSection(deployment: deployment)
    }
    .navigationTitle(mac)
    .navigationBarTitleDisplayMode(.inline)
    .refreshable { await model.loadMacs() }
    .sheet(item: $command) { sheetCommand in
      NavigationStack { CommandSheet(command: sheetCommand, updateVersion: sheetVersion) }
        .environmentObject(model)
        .presentationDetents(detents)
    }
    .sheet(item: $tell) { target in
      NavigationStack { MessageSheet(target: target) }
        .environmentObject(model)
        .presentationDetents([.large])
    }
    .sheet(item: $editing) { draft in
      NavigationStack { ScheduleEditSheet(deployment: deployment, draft: draft) }
        .environmentObject(model)
        .presentationDetents([.large])
    }
    // A notice's notification opens the Waiting list: a command not sent goes, words and a schedule being edited stay.
    .onChange(of: router.waitingListAsked) { _, asked in if asked { command = nil } }
    .onAppear { openCommandIfAsked() }
  }

  // MARK: Sections

  private var stateSection: some View {
    Section {
      if let record {
        Text(
          MacRows.stateLine(
            running: status.running, since: status.since.map(Self.time),
            reportedAge: Ages.text(record.reportedAt))
        )
        .accessibilityIdentifier("mac-state")
      } else {
        Text("No report from this Mac yet").foregroundStyle(.secondary)
      }
    }
  }

  /// "Tell a window…", while the Mac has reported windows to tell.
  @ViewBuilder private var tellSection: some View {
    if let target = TellTarget(record: record) {
      Section {
        Button("Tell a window\u{2026}") { tell = target }
          .accessibilityIdentifier("tell-window-button")
      }
    }
  }

  private var scheduleSection: some View {
    Section {
      daysRow
      timeRow("Starts at", value: status.schedule?.start, locked: wakeLocked, key: "BOSUN_START_TIME")
      timeRow("Awake until", value: status.schedule?.awakeUntil, locked: false, key: "BOSUN_AWAKE_UNTIL")
      loginRow
    } header: {
      HStack {
        Text("Schedule")
        Spacer()
        if let draft = ScheduleDraft(status) {
          Button("Edit") { editing = draft }
            .font(.subheadline.weight(.semibold))
            .textCase(nil)
            .accessibilityIdentifier("schedule-edit")
        }
      }
    } footer: {
      if controls.showPasswordNote {
        Text(MacControls.passwordNote).accessibilityIdentifier("password-note")
      }
    }
  }

  /// A toggle once the Mac has reported it; until then "—" and nothing to press.
  @ViewBuilder private var loginRow: some View {
    if let on = status.schedule?.startAtLogin {
      Toggle(
        "Start at login",
        isOn: Binding(
          get: { on },
          set: { on in send(.schedule, ["BOSUN_START_AT_LOGIN": on ? "1" : "0"]) })
      )
      .disabled(!controls.startAtLogin)
      .accessibilityIdentifier("schedule-login")
    } else {
      Button {
      } label: {
        ValueRow(title: "Start at login", value: "—")
      }
      .disabled(true)
      .accessibilityIdentifier("schedule-login")
    }
  }

  /// A wake setting (days, start time) the Mac holds back until its password is given: shown whole, with a lock.
  private var wakeLocked: Bool { status.wakeNeedsPassword == true }

  private var daysRow: some View {
    let days = status.schedule?.days ?? ""
    return VStack(alignment: .leading, spacing: 8) {
      ValueRow(
        title: "Days", value: days.isEmpty ? "—" : MacDays.summary(days), locked: wakeLocked && !days.isEmpty)
      ScheduleDays(days: days)
    }
  }

  /// A time the Mac reported, on this phone's clock ("—" when it did not); a lock while its password holds it back.
  private func timeRow(_ title: String, value: String?, locked: Bool, key: String) -> some View {
    ValueRow(title: title, value: ScheduleTime.shown(value), locked: locked && !(value ?? "").isEmpty)
      .accessibilityElement(children: .combine)
      .accessibilityIdentifier("schedule-\(key)")
  }

  private var agentsSection: some View {
    Section("Agents") {
      if status.agents.isEmpty { Text("—").foregroundStyle(.secondary) }
      ForEach(status.agents, id: \.agent) { agent in
        VStack(alignment: .leading, spacing: 4) {
          Text(agent.agent).font(.headline)
          let version = agent.version.isEmpty ? "—" : agent.version
          let windows = "\(agent.windows) \(agent.windows == 1 ? "window" : "windows")"
          Text("\(version) · \(windows)")
            .font(.subheadline).foregroundStyle(.secondary)
          if agent.outdated > 0 {
            Label(
              "\(agent.outdated) \(agent.outdated == 1 ? "window runs" : "windows run") an older version",
              systemImage: "exclamationmark.triangle.fill"
            )
            .font(.subheadline).foregroundStyle(.orange)
            .accessibilityIdentifier("agent-outdated")
          }
        }
      }
      Button("Restart idle windows on the new version") { send(.refresh, [:]) }
        .disabled(!controls.restart)
        .accessibilityIdentifier("action-refresh")
    }
  }

  private var bosunSection: some View {
    Section("bosun") {
      ValueRow(
        title: "Version", value: status.bosunVersion.flatMap { $0.isEmpty ? nil : $0 } ?? "—",
        oneLine: true)
      if let update = status.updateAvailable, !update.isEmpty {
        Button("Update to \(update)") { send(.update, [:]) }
          .disabled(!controls.update)
          .accessibilityIdentifier("action-update")
      }
    }
  }

  private var runSection: some View {
    Section {
      if status.running == false {
        Button("Start bosun") { send(.start, [:]) }
          .disabled(!controls.startBosun)
          .accessibilityIdentifier("action-start")
      } else {
        Button("Stop bosun for today, when its windows finish", role: .destructive) {
          send(.stop, ["letFinish": "true"])
        }
        .disabled(!controls.stop)
        .accessibilityIdentifier("action-stop")
        Button("Stop bosun for today now", role: .destructive) { send(.stop, ["letFinish": "false"]) }
          .disabled(!controls.stop)
          .accessibilityIdentifier("action-stop-now")
      }
    }
  }

  // MARK: Helpers

  private func send(_ action: CommandAction, _ args: [String: String]) {
    sheetVersion = status.updateAvailable.flatMap { $0.isEmpty ? nil : $0 }
    command = Command.draft(deployment: deployment, action: action, args: args)
  }

  private static func time(_ date: Date) -> String {
    date.formatted(date: .omitted, time: .shortened)
  }

  /// DEBUG only: `-bosunOpenCommand <action>` opens the sheet of that action at launch, and `-bosunOpenScheduleEdit`
  /// the Schedule editor, for screenshots.
  private func openCommandIfAsked() {
    #if DEBUG
      let args = ProcessInfo.processInfo.arguments
      if editing == nil, args.contains("-bosunOpenScheduleEdit") {
        editing = ScheduleDraft(status)
        return
      }
      guard command == nil, let index = args.firstIndex(of: "-bosunOpenCommand"), index + 1 < args.count,
        let action = CommandAction(rawValue: args[index + 1])
      else { return }
      switch action {
      case .schedule: send(.schedule, ["BOSUN_DAYS": "MTWRFS"])
      case .stop: send(.stop, ["letFinish": "true"])
      default: send(action, [:])
      }
    #endif
  }
}
