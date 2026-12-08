// The shared pill, badge and control label (docs/design/phone-layout.md): each one line by design, measured by the
// layout checks (`layoutAudit`), so that a long name or the largest text size cannot wrap one or take a title's room.
import SwiftUI

/// A pill: its words on one line in a capsule, ending in "…" when its row cannot hold them; it never wraps.
struct Pill: View {
  let words: String
  let text: Color
  let ground: Color
  /// Names it in the layout checks' report: unique on screen.
  let auditId: String
  var font: Font = .caption.weight(.semibold)
  var digits = false

  var body: some View {
    let shown = digits ? font.monospacedDigit() : font
    Text(verbatim: words).font(shown)
      .lineLimit(1).truncationMode(.tail)
      .layoutAudit(auditId, .pill, text: words, font: shown)
      .foregroundStyle(text)
      .padding(.horizontal, 9).padding(.vertical, 3)
      .background(Capsule().fill(ground))
      // Its words grow no further than the second accessibility size, as the system's bar labels: past it a pill
      // alone on its line is cut to a word. VoiceOver reads them whole, and a request's page shows the outcome.
      .dynamicTypeSize(...DynamicTypeSize.accessibility2)
  }
}

/// A count in a capsule, always whole (a count is short; cut, it would say another number).
struct CountBadge: View {
  let count: Int
  let text: Color
  let ground: Color
  let auditId: String
  var font: Font = .subheadline.weight(.bold)

  var body: some View {
    Text(verbatim: "\(count)").font(font).monospacedDigit()
      .lineLimit(1).fixedSize()
      .layoutAudit(auditId, .pill, text: "\(count)", font: font)
      .foregroundStyle(text)
      .padding(.horizontal, 9).padding(.vertical, 2)
      .background(Capsule().fill(ground))
  }
}

/// A title and a pill in one row: the pill beside the title when it fits in what the title leaves, else under it
/// (`LayoutRules.pillPlacement`), so that a pill never takes its title's room at any size or name.
struct PillBeside<Title: View, PillView: View>: View {
  var spacing: CGFloat = 12
  var below: CGFloat = 8
  @ViewBuilder let title: () -> Title
  @ViewBuilder let pill: () -> PillView

  var body: some View {
    PillBesideLayout(spacing: spacing, below: below) {
      title()
      pill()
    }
  }
}

/// `PillBeside`'s layout: two subviews, the title and the pill.
struct PillBesideLayout: Layout {
  let spacing: CGFloat
  let below: CGFloat

  private struct Plan {
    let beside: Bool
    let title: CGSize
    let pill: CGSize
  }

  private func plan(_ width: CGFloat?, _ subviews: Subviews) -> Plan? {
    guard subviews.count == 2 else { return nil }
    let natural = subviews[1].sizeThatFits(.unspecified)
    let titleNatural = subviews[0].sizeThatFits(.unspecified)
    let row = width ?? titleNatural.width + spacing + natural.width
    let beside =
      LayoutRules.pillPlacement(
        rowWidth: Double(row), pillWidth: Double(natural.width), spacing: Double(spacing)) == .beside
    let titleWidth = beside ? max(row - natural.width - spacing, 0) : row
    let title = subviews[0].sizeThatFits(ProposedViewSize(width: titleWidth, height: nil))
    let pill = beside ? natural : subviews[1].sizeThatFits(ProposedViewSize(width: row, height: nil))
    return Plan(beside: beside, title: CGSize(width: titleWidth, height: title.height), pill: pill)
  }

  func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
    guard let plan = plan(proposal.width, subviews) else { return .zero }
    if plan.beside {
      return CGSize(
        width: plan.title.width + spacing + plan.pill.width, height: max(plan.title.height, plan.pill.height))
    }
    return CGSize(width: plan.title.width, height: plan.title.height + below + plan.pill.height)
  }

  func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
    guard let plan = plan(bounds.width, subviews) else { return }
    if plan.beside {
      subviews[0].place(
        at: CGPoint(x: bounds.minX, y: bounds.midY), anchor: .leading, proposal: ProposedViewSize(plan.title))
      subviews[1].place(
        at: CGPoint(x: bounds.maxX, y: bounds.midY), anchor: .trailing, proposal: ProposedViewSize(plan.pill))
    } else {
      subviews[0].place(at: bounds.origin, proposal: ProposedViewSize(plan.title))
      subviews[1].place(
        at: CGPoint(x: bounds.minX, y: bounds.minY + plan.title.height + below),
        proposal: ProposedViewSize(plan.pill))
    }
  }
}

extension View {
  /// A button's or a chip's label: one line, ending in "…" only when its row cannot hold it, and the first in its
  /// row to keep its width, so that it never wraps letter by letter.
  func oneLineControl(_ auditId: String, text: String, font: Font) -> some View {
    lineLimit(1).truncationMode(.tail).layoutPriority(1)
      .layoutAudit(auditId, .control, text: text, font: font)
  }
}
