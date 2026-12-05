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
        .activityBackgroundTint(Palette.Card.ground.opacity(0.86))
        .activitySystemActionForegroundColor(.white)
    } dynamicIsland: { context in
      let cardState = context.state
      return DynamicIsland {
        DynamicIslandExpandedRegion(.leading) {
          KnotLabel(
            cardState.state == .idle
              ? "bosun" : SpokenName.sender(window: cardState.window, deployment: cardState.deployment)
          )
          .font(.caption).lineLimit(1)
        }
        DynamicIslandExpandedRegion(.trailing) {
          PhaseChip(phase: cardState.state)
        }
        DynamicIslandExpandedRegion(.center) {
          Text(cardState.title).font(.headline).lineLimit(1)
        }
        DynamicIslandExpandedRegion(.bottom) {
          VStack(alignment: .leading, spacing: 6) {
            Text(
              cardState.state == .answered
                ? "Answered: \(cardState.answer)"
                : (cardState.recommendedLabel.map { "Recommended: \($0)" } ?? cardState.body)
            ).font(.caption).lineLimit(2)
            if cardState.state == .waiting { CardButtons(state: cardState) }
            CardMoreRow(state: cardState)
          }
        }
      } compactLeading: {
        KnotGlyph()
      } compactTrailing: {
        Text(cardState.state == .waiting ? "ask" : (cardState.state == .answered ? "done" : "–"))
          .font(.caption2)
      } minimal: {
        // The brand mark in every state; amber says "waiting" (the compact trailing text says "ask").
        KnotGlyph().foregroundStyle(cardState.state == .waiting ? Palette.Card.amber : Color.primary)
      }
      // Only while waiting: an idle or answered card has no ask to answer.
      .widgetURL(
        cardState.state == .waiting && !cardState.atMac
          ? (cardState.isChoice
            ? CardLink.choose(askId: cardState.askId) : CardLink.voice(askId: cardState.askId)) : nil
      )
      .keylineTint(Palette.Card.amber)
    }
  }
}
