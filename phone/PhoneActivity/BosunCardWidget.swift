// The Live Activity card's views: the Lock Screen and the Dynamic Island. No entitlements:
// the widget reads only the content state ActivityKit hands it; its buttons' intents run
// in the app (see Shared/CardIntents). The Lock Screen view itself is in Shared/CardViews, so
// the app's Diagnostics can draw it too.
import ActivityKit
import AppIntents
import SwiftUI
import WidgetKit

@main
struct BosunActivityBundle: WidgetBundle {
  var body: some Widget {
    BosunCardWidget()
  }
}

struct BosunCardWidget: Widget {
  var body: some WidgetConfiguration {
    ActivityConfiguration(for: BosunCardAttributes.self) { context in
      LockScreenCard(state: context.state)
        .padding(LockScreenCard.insets)
        .activityBackgroundTint(Color.black.opacity(0.8))
        .activitySystemActionForegroundColor(.white)
    } dynamicIsland: { context in
      let state = context.state
      return DynamicIsland {
        DynamicIslandExpandedRegion(.leading) {
          KnotLabel(
            state.state == .idle
              ? "bosun" : SpokenName.sender(window: state.window, deployment: state.deployment)
          )
          .font(.caption).lineLimit(1)
        }
        DynamicIslandExpandedRegion(.trailing) {
          PhaseChip(phase: state.state)
        }
        DynamicIslandExpandedRegion(.center) {
          Text(state.title).font(.headline).lineLimit(1)
        }
        DynamicIslandExpandedRegion(.bottom) {
          VStack(alignment: .leading, spacing: 6) {
            Text(
              state.state == .answered
                ? "Answered: \(state.answer)"
                : (state.recommendedLabel.map { "Recommended: \($0)" } ?? state.body)
            ).font(.caption).lineLimit(2)
            if state.state == .waiting { CardButtons(state: state) }
            CardMoreRow(state: state)
          }
        }
      } compactLeading: {
        KnotGlyph()
      } compactTrailing: {
        Text(state.state == .waiting ? "ask" : (state.state == .answered ? "done" : "–")).font(.caption2)
      } minimal: {
        // The brand mark in every state; orange says "waiting" (the compact trailing text says "ask").
        KnotGlyph().foregroundStyle(state.state == .waiting ? Color.orange : Color.primary)
      }
      // Only while waiting: an idle or answered card has no ask to answer.
      .widgetURL(
        state.state == .waiting
          ? (state.isChoice ? CardLink.choose(askId: state.askId) : CardLink.voice(askId: state.askId)) : nil
      )
      .keylineTint(.orange)
    }
  }
}
