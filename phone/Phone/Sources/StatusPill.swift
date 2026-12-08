// One pill for a row's status (From you, Working's time, a compose's or an item's page): one line, cut at its end,
// never wider than `maxWidth`, so it never takes the space of the title beside it.
import SwiftUI

struct StatusPill: View {
  let words: String
  let ground: Color
  let text: Color
  /// About a dozen characters at the default text size; it grows with the text.
  @ScaledMetric(relativeTo: .caption) private var maxWidth: CGFloat = 132

  var body: some View {
    CappedWidth(cap: maxWidth) {
      Text(words)
        .font(.caption.weight(.semibold)).monospacedDigit()
        .foregroundStyle(text)
        .lineLimit(1).truncationMode(.tail)
        .padding(.horizontal, 9).padding(.vertical, 3)
        .background(Capsule().fill(ground))
    }
  }
}

extension StatusPill {
  /// A row's text and its pill: beside each other, the pill under the text at the accessibility sizes, where beside it
  /// would leave the words no room.
  static func rowLayout(_ typeSize: DynamicTypeSize) -> AnyLayout {
    typeSize.isAccessibilitySize
      ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8)) : AnyLayout(HStackLayout(spacing: 12))
  }
}

/// Its one view at its own width, up to `cap` and what it is offered: `.frame(maxWidth:)` would take the whole cap
/// for a short pill and leave a gap beside it.
struct CappedWidth: Layout {
  let cap: CGFloat

  func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
    guard let view = subviews.first else { return .zero }
    return view.sizeThatFits(ProposedViewSize(width: width(view, proposal), height: proposal.height))
  }

  func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
    subviews.first?.place(
      at: bounds.origin, proposal: ProposedViewSize(width: bounds.width, height: bounds.height))
  }

  private func width(_ view: LayoutSubview, _ proposal: ProposedViewSize) -> CGFloat {
    min(view.sizeThatFits(.unspecified).width, cap, proposal.width ?? .infinity)
  }
}
