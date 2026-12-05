// A Mac's page: its state, schedule, agents, bosun's version and Stop or Start. A control opens the
// command sheet; nothing here runs anything.
import SwiftUI

extension Command: Identifiable, Hashable {
  var id: String { commandId }
  func hash(into hasher: inout Hasher) { hasher.combine(commandId) }
}

struct MacPageView: View {
  @EnvironmentObject var model: PhoneModel
  let deployment: String
  @State private var command: Command?
  @State private var picker: SchedulePicker?
  @State private var tell: TellTarget?
  @State private var daysDraft: String?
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
    .sheet(item: $picker) { schedulePicker in
      NavigationStack { TimePickerSheet(picker: schedulePicker, deployment: deployment, status: status) }
        .environmentObject(model)
        .presentationDetents(detents)
    }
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
      timeRow("Starts at", value: status.schedule?.start, enabled: controls.start, key: "BOSUN_START_TIME")
      timeRow(
        "Awake until", value: status.schedule?.awakeUntil, enabled: controls.awakeUntil,
        key: "BOSUN_AWAKE_UNTIL")
      loginRow
    } header: {
      Text("Schedule")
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

  private var daysRow: some View {
    let shown = daysDraft ?? status.schedule?.days ?? ""
    return VStack(alignment: .leading, spacing: 8) {
      ValueRow(title: "Days", value: shown.isEmpty ? "—" : MacDays.summary(shown))
      if typeSize.isAccessibilitySize {
        // One full-width row per day, the name and a check mark: nothing sits against an edge.
        VStack(spacing: 6) {
          ForEach(MacDays.letters, id: \.self) { dayRow($0, shown: shown) }
        }
      } else {
        HStack(spacing: 3) {
          ForEach(MacDays.letters, id: \.self) { dayButton($0, shown: shown) }
        }
      }
      if let draft = daysDraft, draft != status.schedule?.days {
        Button {
          send(.schedule, ["BOSUN_DAYS": draft])
        } label: {
          Text("Change days").foregroundStyle(Palette.onAction)
        }
        .buttonStyle(.borderedProminent)
        .accessibilityIdentifier("days-review")
      }
    }
  }

  private func toggleDay(_ letter: Character, shown: String) {
    if let next = MacDays.toggled(shown, letter) { daysDraft = next }
  }

  private func dayFill(_ on: Bool) -> some View {
    RoundedRectangle(cornerRadius: 8).fill(on ? Palette.action : Color.secondary.opacity(0.15))
  }

  private func dayButton(_ letter: Character, shown: String) -> some View {
    let on = MacDays.selected(shown).contains(letter)
    return Button {
      toggleDay(letter, shown: shown)
    } label: {
      Text(String(letter))
        .font(.body.weight(.semibold))
        .frame(maxWidth: .infinity, minHeight: 44)
        .background(dayFill(on))
        .foregroundStyle(on ? Palette.onAction : Color.primary)
    }
    .buttonStyle(.plain)
    .modifier(DayAccess(letter: letter, on: on, enabled: controls.days))
  }

  private func dayRow(_ letter: Character, shown: String) -> some View {
    let on = MacDays.selected(shown).contains(letter)
    return Button {
      toggleDay(letter, shown: shown)
    } label: {
      HStack {
        // One line, scaled down rather than broken ("Wednes-day").
        Text(MacDays.fullNames[String(letter)] ?? String(letter)).lineLimit(1).minimumScaleFactor(0.6)
        Spacer()
        if on { Image(systemName: "checkmark") }
      }
      .font(.body.weight(.semibold))
      .padding(.horizontal, 14)
      .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
      .background(dayFill(on))
      .foregroundStyle(on ? Palette.onAction : Color.primary)
    }
    .buttonStyle(.plain)
    .modifier(DayAccess(letter: letter, on: on, enabled: controls.days))
  }

  private func timeRow(_ title: String, value: String?, enabled: Bool, key: String) -> some View {
    Button {
      if let value, let parsed = ClockTime.parse(value) {
        picker = SchedulePicker(key: key, title: title, hour: parsed.hour, minute: parsed.minute)
      }
    } label: {
      ValueRow(title: title, value: value.flatMap { $0.isEmpty ? nil : $0 } ?? "—")
    }
    .disabled(!enabled || value.flatMap(ClockTime.parse) == nil)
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
    daysDraft = nil
  }

  private static func time(_ date: Date) -> String {
    date.formatted(date: .omitted, time: .shortened)
  }

  /// DEBUG only: `-bosunOpenCommand <action>` opens the sheet of that action at launch, for screenshots.
  private func openCommandIfAsked() {
    #if DEBUG
      let args = ProcessInfo.processInfo.arguments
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

/// A time to change: the schedule key it sets and where the wheel starts.
struct SchedulePicker: Identifiable {
  var key: String
  var title: String
  var hour: Int
  var minute: Int
  var id: String { key }
}

/// A wheel for a time of day; Review change goes on to the command sheet.
struct TimePickerSheet: View {
  let picker: SchedulePicker
  let deployment: String
  let status: MacStatus
  @Environment(\.dismiss) private var dismiss
  @State private var time: Date
  @State private var next: Command?

  init(picker: SchedulePicker, deployment: String, status: MacStatus) {
    self.picker = picker
    self.deployment = deployment
    self.status = status
    var components = DateComponents()
    components.hour = picker.hour
    components.minute = picker.minute
    _time = State(initialValue: Calendar.current.date(from: components) ?? Date())
  }

  private var value: String {
    let components = Calendar.current.dateComponents([.hour, .minute], from: time)
    return ClockTime.format(hour: components.hour ?? 0, minute: components.minute ?? 0)
  }

  private var unchanged: Bool { ClockTime.parse(value).map { $0 == (picker.hour, picker.minute) } ?? true }

  var body: some View {
    BosunForm {
      DatePicker(picker.title, selection: $time, displayedComponents: .hourAndMinute)
        .datePickerStyle(.wheel)
        .accessibilityIdentifier("time-picker")
      Button("Review change") {
        next = Command.draft(deployment: deployment, action: .schedule, args: [picker.key: value])
      }
      .disabled(unchanged)
      .accessibilityIdentifier("time-review")
    }
    .navigationTitle(picker.title)
    .navigationBarTitleDisplayMode(.inline)
    .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } } }
    .navigationDestination(item: $next) { CommandSheet(command: $0, updateVersion: nil) }
  }
}

/// Day buttons' accessibility: the day's name, on or off, and the id the tests use.
private struct DayAccess: ViewModifier {
  let letter: Character
  let on: Bool
  let enabled: Bool

  func body(content: Content) -> some View {
    content
      .disabled(!enabled)
      .opacity(enabled ? 1 : 0.4)
      .accessibilityLabel(MacDays.fullNames[String(letter)] ?? String(letter))
      .accessibilityValue(on ? "on" : "off")
      .accessibilityIdentifier("day-\(letter)")
  }
}

/// A label and its value: side by side, or at the accessibility sizes the label over the value, so that no
/// word or version is broken across lines.
struct ValueRow: View {
  let title: String
  let value: String
  var oneLine = false
  @Environment(\.dynamicTypeSize) private var typeSize

  var body: some View {
    if typeSize.isAccessibilitySize {
      VStack(alignment: .leading, spacing: 2) {
        Text(title).foregroundStyle(Color.primary)
        valueText
      }
      .frame(maxWidth: .infinity, alignment: .leading)
    } else {
      HStack {
        Text(title).foregroundStyle(Color.primary)
        Spacer()
        valueText
      }
    }
  }

  @ViewBuilder private var valueText: some View {
    if oneLine {
      Text(value).foregroundStyle(.secondary).lineLimit(1).minimumScaleFactor(0.5)
    } else {
      Text(value).foregroundStyle(.secondary)
    }
  }
}
