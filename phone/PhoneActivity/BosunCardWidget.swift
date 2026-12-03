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
            let s = context.state
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    KnotLabel(s.state == .idle ? "bosun" : SpokenName.sender(window: s.window, deployment: s.deployment))
                        .font(.caption).lineLimit(1)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    PhaseChip(phase: s.state)
                }
                DynamicIslandExpandedRegion(.center) {
                    Text(s.title).font(.headline).lineLimit(1)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(s.state == .answered ? "Answered: \(s.answer)"
                             : (s.recommendedLabel.map { "Recommended: \($0)" } ?? s.body)).font(.caption).lineLimit(2)
                        if s.state == .waiting { CardButtons(state: s) }
                        CardMoreRow(state: s)
                    }
                }
            } compactLeading: {
                KnotGlyph()
            } compactTrailing: {
                Text(s.state == .waiting ? "ask" : (s.state == .answered ? "done" : "–")).font(.caption2)
            } minimal: {
                // The brand mark in every state; orange says "waiting" (the compact trailing text says "ask").
                KnotGlyph().foregroundStyle(s.state == .waiting ? Color.orange : Color.primary)
            }
            // Only while waiting: an idle or answered card has no ask to answer.
            .widgetURL(s.state == .waiting
                       ? (s.isChoice ? CardLink.choose(askId: s.askId) : CardLink.voice(askId: s.askId)) : nil)
            .keylineTint(.orange)
        }
    }
}
