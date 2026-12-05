// A choice request's recommendation on its Waiting row (option A, docs/design/apps-look.md): a small
// "Recommended" label, the option cut to two lines, and More, which opens the row in place to the whole option,
// the request's own words and the other options. The answer button says only "Use recommended" (CardActionRow).
import SwiftUI

struct RecommendationBlock: View {
  let recommendation: Recommendation
  let askId: String
  @Binding var expanded: Bool

  var body: some View {
    VStack(alignment: .leading, spacing: 3) {
      Label {
        Text("Recommended").lineLimit(1)
      } icon: {
        Image(systemName: "star.fill").imageScale(.small)
      }
      .font(.footnote.weight(.bold)).textCase(.uppercase)
      // A marker, one word that cannot wrap: past the second accessibility size it would be cut ("RECOMMEN…"), and a
      // Label's title does not shrink to fit. VoiceOver reads "Recommended: <option>"; the option scales in full.
      .dynamicTypeSize(...DynamicTypeSize.accessibility2)
      .foregroundStyle(Palette.tealText)
      .accessibilityHidden(true)
      Text(recommendation.label).font(.body).foregroundStyle(Palette.ink)
        .lineLimit(expanded ? nil : 2)
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityLabel(recommendation.spoken)
        .accessibilityIdentifier("recommendation-\(askId)")
      if expanded { more }
      toggle
    }
  }

  private var toggle: some View {
    Button {
      withAnimation(.snappy) { expanded.toggle() }
    } label: {
      HStack(spacing: 3) {
        Text(expanded ? "Less" : "More")
        Image(systemName: expanded ? "chevron.up" : "chevron.down").imageScale(.small)
      }
      .font(.subheadline.weight(.semibold)).foregroundStyle(Palette.tealText)
      .frame(minHeight: 44, alignment: .leading)
      .contentShape(Rectangle())
    }
    .buttonStyle(.plain)
    .accessibilityLabel(expanded ? "Show less" : "Show the other options")
    .accessibilityIdentifier("recommendation-more-\(askId)")
  }

  private var more: some View {
    VStack(alignment: .leading, spacing: 0) {
      if !recommendation.detail.isEmpty {
        Text(recommendation.detail).font(.subheadline).foregroundStyle(Palette.inkSoft)
          .fixedSize(horizontal: false, vertical: true)
          .padding(.top, 6)
      }
      if !recommendation.others.isEmpty {
        Text("Or").font(.footnote.weight(.bold)).textCase(.uppercase).foregroundStyle(Palette.muted)
          .padding(.top, 10).padding(.bottom, 4)
        ForEach(Array(recommendation.others.enumerated()), id: \.offset) { _, option in
          HStack(alignment: .firstTextBaseline, spacing: 10) {
            Circle().fill(Palette.muted).frame(width: 6, height: 6).accessibilityHidden(true)
            Text(option).font(.subheadline).foregroundStyle(Palette.inkSoft)
              .fixedSize(horizontal: false, vertical: true)
          }
          .frame(maxWidth: .infinity, alignment: .leading)
          .padding(.vertical, 7)
          .overlay(alignment: .top) { Palette.line.frame(height: 1) }
        }
      }
    }
    .accessibilityElement(children: .combine)
    .accessibilityIdentifier("recommendation-others-\(askId)")
  }
}
