// The Schedule section's Edit: the days, the start time and the awake-until time of a Mac, drafted here
// (`ScheduleDraft`), then Review opens the command sheet, which says the change in one sentence and sends it with
// Face ID. While the Mac's password holds its wake back, the days and the start time are shown locked under the
// password note, and only Awake until can change; the command sheet shows the Mac's refusal if it comes anyway.
import SwiftUI

/// One editor at a time, so the draft's id is a constant.
extension ScheduleDraft: Identifiable {
  var id: String { "schedule" }
}

struct ScheduleEditSheet: View {
  let deployment: String
  @State private var draft: ScheduleDraft
  @State private var next: Command?
  @Environment(\.dismiss) private var dismiss

  init(deployment: String, draft: ScheduleDraft) {
    self.deployment = deployment
    _draft = State(initialValue: draft)
  }

  var body: some View {
    BosunForm {
      Section {
        ScheduleDays(days: draft.days, enabled: draft.canChangeDays, prefix: "edit-day") { draft.toggle($0) }
      } header: {
        Text("Days")
      } footer: {
        if draft.wakeLocked {
          Text(MacControls.passwordNote).accessibilityIdentifier("edit-password-note")
        }
      }
      Section("Hours") {
        time(.start)
        time(.awakeUntil)
      }
    }
    .navigationTitle("Edit schedule")
    .navigationBarTitleDisplayMode(.inline)
    .toolbar {
      ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
      ToolbarItem(placement: .confirmationAction) {
        Button("Review") { next = draft.command(deployment: deployment) }
          .disabled(!draft.canReview)
          .accessibilityIdentifier("schedule-review")
      }
    }
    // Back goes on editing; Close, once sent or not, closes the whole sheet: the page then shows what the Mac reports.
    .navigationDestination(item: $next) {
      CommandSheet(command: $0, updateVersion: nil, onClose: { dismiss() })
    }
  }

  private enum Hour { case start, awakeUntil }

  /// A wheel-less time picker, or the value with a lock (held back by the password) or as it was reported ("—").
  @ViewBuilder private func time(_ hour: Hour) -> some View {
    let start = hour == .start
    let title = start ? "Starts at" : "Awake until"
    let value = start ? draft.start : draft.awakeUntil
    let enabled = start ? draft.canChangeStart : draft.canChangeAwakeUntil
    // Only the start moves the wake, which the password holds back.
    let locked = start && draft.wakeLocked
    let id = start ? "edit-start" : "edit-until"
    if enabled, let parsed = ClockTime.parse(value) {
      DatePicker(
        title,
        selection: Binding(
          get: { ScheduleTime.date(hour: parsed.hour, minute: parsed.minute) },
          set: { date in
            let parts = Calendar.current.dateComponents([.hour, .minute], from: date)
            if start {
              draft.setStart(hour: parts.hour ?? 0, minute: parts.minute ?? 0)
            } else {
              draft.setAwakeUntil(hour: parts.hour ?? 0, minute: parts.minute ?? 0)
            }
          }),
        displayedComponents: .hourAndMinute
      )
      .accessibilityIdentifier(id)
    } else {
      ValueRow(title: title, value: ScheduleTime.shown(value), locked: locked && !value.isEmpty)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier(id)
    }
  }
}

/// A Mac's `HH:mm` as this phone's clock shows a time (12- or 24-hour), the same on the page and in the editor's
/// pickers; "—" when unreported, and as reported when it is no time.
enum ScheduleTime {
  static func shown(_ value: String?) -> String {
    guard let value, !value.isEmpty else { return "—" }
    guard let parsed = ClockTime.parse(value) else { return value }
    return date(hour: parsed.hour, minute: parsed.minute).formatted(date: .omitted, time: .shortened)
  }

  static func date(hour: Int, minute: Int) -> Date {
    var parts = DateComponents()
    parts.hour = hour
    parts.minute = minute
    return Calendar.current.date(from: parts) ?? Date()
  }
}
