// The requests set aside: each with its title, who asked, when it comes back, and Wake now.
import SwiftUI

struct SnoozedView: View {
  @EnvironmentObject var model: PhoneModel
  @Environment(\.dismiss) private var dismiss

  var body: some View {
    NavigationStack {
      List(model.snoozed, id: \.askId) { ask in
        row(ask)
          .listRowBackground(Palette.ground)
      }
      .scrollContentBackground(.hidden)
      .background(Palette.ground)
      .navigationTitle("Snoozed")
      .navigationBarTitleDisplayMode(.inline)
      .toolbar {
        ToolbarItem(placement: .confirmationAction) {
          Button("Done") { dismiss() }.accessibilityIdentifier("snoozed-done")
        }
      }
      // Waking the last one leaves nothing to show.
      .onChange(of: model.snoozed.isEmpty) { _, empty in
        if empty { dismiss() }
      }
    }
  }

  private func row(_ ask: Ask) -> some View {
    let now = Date()
    let entry = model.snoozes.first { $0.askId == ask.askId && $0.deployment == ask.deployment }
    return VStack(alignment: .leading, spacing: 6) {
      Text(ask.title).font(.headline).foregroundStyle(Palette.ink)
      let mac = MacName.text(ask.deployment, macs: model.macs)
      Text("\(mac) \u{00B7} \(WindowLabel.text(ask.window))")
        .font(.footnote).foregroundStyle(Palette.muted)
      HStack {
        if let entry {
          Text(SnoozeText.until(entry.until, now: now, calendar: .current, locale: .current))
            .font(.footnote).foregroundStyle(Palette.muted)
        }
        Spacer()
        Button("Wake now") { Task { await model.wake(ask.askId) } }
          .font(.subheadline.weight(.semibold)).foregroundStyle(Palette.tealText)
          .buttonStyle(.plain)
          .frame(minHeight: 44)
          .accessibilityIdentifier("wake-\(ask.askId)")
      }
    }
    .padding(.vertical, 4)
  }
}
