import SwiftUI

/// The Live Activity card's Lock Screen view with sample states, since ActivityKit does not run in the
/// unsigned Simulator build. The widget draws the very same view (Shared/CardViews), on the Lock Screen's
/// dark tint.
struct CardPreviewView: View {
  private var samples: [(String, CardState)] {
    let now = Date()
    let asks = DemoData.asks(now: now)
    let choice = CardState.waiting(asks[1], by: "app", at: now)
    let atMac = asks.first { $0.needsMac }.map { CardState.waiting($0, by: "app", at: now) }
    return [
      ("Idle", CardState.idle(by: "app", at: now)),
      ("Approval", CardState.waiting(asks[0], by: "app", at: now)),
      ("Proposal", CardState.waiting(DemoData.proposal(now: now), by: "app", at: now)),
      ("Choice, 70-character recommendation", choice),
      ("Answered", choice.answered(DemoData.longLabel, by: "button", at: now)),
      (
        "Answered, 3 more waiting",
        CardState.waiting(asks[0], by: "app", at: now)
          .answered("approve", by: "button", at: now, more: 3)
      ),
      (
        "Handled at the Mac, 2 more waiting",
        CardState.waiting(asks[0], by: "app", at: now)
          .handled(CardHandled.line(.mac), by: "button-stale", at: now, more: 2)
      ),
      (
        "Approved at the Mac, 1 more waiting",
        CardState.waiting(DemoData.proposal(now: now), by: "app", at: now)
          .handled(
            CardHandled.line(.mac, settled: settled("Approved", choice: false, now), now: now),
            by: "button-stale", at: now, more: 1)
      ),
      (
        "Chose on another device, long answer",
        choice.handled(
          CardHandled.line(
            .mac, settled: settled(DemoData.longLabel, choice: true, now, place: "phone"), now: now),
          by: "button-stale", at: now, more: 0)
      ),
      (
        "Expired",
        CardState.waiting(asks[0], by: "app", at: now)
          .handled(CardHandled.line(.expired), by: "button-stale", at: now, more: 0)
      ),
    ] + [atMac].compactMap { $0 }.map { ("Needs you at the Mac", $0) } + [
      ("Notice", CardState.waiting(DemoData.notice(now: now), by: "app", at: now))
    ]
  }

  private func settled(_ answer: String, choice: Bool, _ now: Date, place: String = "mac") -> SettledAsk {
    SettledAsk(ask: "sample", answer: answer, place: place, at: now.addingTimeInterval(-300), choice: choice)
  }

  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 16) {
        ForEach(samples, id: \.0) { name, state in
          VStack(alignment: .leading, spacing: 4) {
            Text(name).font(.caption).foregroundStyle(.secondary)
            // Exactly what the Lock Screen shows; the debugging stamp is below it, never on it.
            LockScreenCard(state: state)
              .padding(LockScreenCard.insets)
              .background(Color.black.opacity(0.8), in: RoundedRectangle(cornerRadius: 22))
            Stamp(state: state)
          }
        }
      }
      .padding()
    }
    .accessibilityIdentifier("card-preview")
  }
}
