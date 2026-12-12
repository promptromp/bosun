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
        // A long command's page, on a tap: the only way the card leads to answering it.
        .widgetURL(context.state.state == .waiting && context.state.review ? Self.link(context.state) : nil)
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
          PhaseChip(phase: cardState.state, unsent: cardState.unsent)
        }
        DynamicIslandExpandedRegion(.center) {
          Text(cardState.title).font(.headline).lineLimit(1)
        }
        DynamicIslandExpandedRegion(.bottom) {
          VStack(alignment: .leading, spacing: 6) {
            Text(
              cardState.state == .answered
                ? AnswerUnsent.cardLine(cardState.answer, unsent: cardState.unsent)
                : (cardState.recommendedLabel.map { "Recommended: \($0)" } ?? cardState.body)
            ).font(.caption).lineLimit(2)
            if cardState.state == .waiting { CardButtons(state: cardState) }
            CardMoreRow(state: cardState)
          }
        }
      } compactLeading: {
        KnotGlyph()
      } compactTrailing: {
        Text(
          cardState.state == .waiting
            ? "ask" : (cardState.state == .answered ? (cardState.unsent ? "unsent" : "done") : "–")
        )
        .font(.caption2)
      } minimal: {
        // The brand mark in every state; amber says "waiting" (the compact trailing text says "ask").
        KnotGlyph().foregroundStyle(cardState.state == .waiting ? Palette.Card.amber : Color.primary)
      }
      // Only while waiting: an idle or answered card has no ask to answer.
      .widgetURL(Self.link(cardState))
      .keylineTint(Palette.Card.amber)
    }
  }

  /// Where a tap goes while a request waits: a long command's page; a proposal's page with Other… open; for another
  /// request the card can answer, the option list or the voice answer; none for a request only the Mac answers, or
  /// when nothing waits.
  static func link(_ cardState: CardState) -> URL? {
    guard cardState.state == .waiting else { return nil }
    if cardState.review { return CardLink.review(askId: cardState.askId) }
    guard !cardState.atMac else { return nil }
    // A proposal takes no spoken answer: its page, with the Other… box open.
    if CardActions.offersOther(askId: cardState.askId) { return CardLink.other(askId: cardState.askId) }
    return cardState.isChoice
      ? CardLink.choose(askId: cardState.askId) : CardLink.voice(askId: cardState.askId)
  }
}
