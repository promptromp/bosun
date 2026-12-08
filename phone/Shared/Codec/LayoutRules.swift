// The layout checks' rules (docs/design/phone-layout.md): what makes a measured text or a pair of frames a fault.
// Pure, so that the rules are unit-tested here; the app's DEBUG measuring (`LayoutAudit`) and the UI tests that
// read its report only carry them out.
import CoreGraphics
import Foundation

/// A text as a shared component laid it out, measured against what it needs.
struct TextFit: Equatable, Sendable {
  enum Kind: String, Sendable {
    /// A pill or a badge: one line, whole.
    case pill
    /// A button's or a chip's label: one line, never cut short of `LayoutRules.minimumVisible` characters.
    case control
    /// A title or a line of text: it may wrap and end in "…", but shows at least `minimumVisible` characters.
    case title
    /// A title that shares its line with a pill: cut only while it has at least `LayoutRules.titleShare` of the
    /// row, so that a pill never takes its title's room.
    case besidePill
    /// A text field inside a capsule: one line, since a capsule's rounded ends cut into a second.
    case capsuleField
  }

  let id: String
  let kind: Kind
  let text: String
  /// The size it was given.
  let width: Double
  let height: Double
  /// One line of it, whole: its natural width and the height of one line.
  let lineWidth: Double
  let lineHeight: Double
  /// The height it needs at `width` with no line limit: more than `height` when it was cut.
  let fullHeight: Double
  /// The width of the row it shares with a pill (`besidePill`), 0 when not known.
  var rowWidth: Double = 0
}

enum LayoutRules {
  /// The fewest characters a cut title or control label may still show.
  static let minimumVisible = 12
  /// Points of rounding a measurement may carry.
  static let slack = 1.0
  /// The least of a row a title beside a pill keeps; the pill takes at most the rest (`PillBesideLayout`).
  static let titleShare = 0.65
  /// The least height of a label wrapped into a column (about three lines of body text).
  static let columnHeight = 100.0

  /// The fault in a measured text, nil when it fits by its kind's rule.
  static func fault(_ fit: TextFit) -> String? {
    guard fit.width > 0, fit.lineWidth > 0, fit.lineHeight > 0, !fit.text.isEmpty else { return nil }
    let lines = Int((fit.height / fit.lineHeight).rounded())
    let wraps = lines > 1
    let cut = fit.fullHeight > fit.height + slack || (!wraps && fit.width + slack < fit.lineWidth)
    let shown = visible(fit, lines: max(lines, 1))
    let tooShort = cut && shown < min(minimumVisible, fit.text.count)
    switch fit.kind {
    case .pill, .control:
      let what = fit.kind == .pill ? "the pill" : "the label"
      if wraps { return "\(fit.id): \(what) \"\(fit.text)\" wraps onto \(lines) lines" }
      return tooShort ? "\(fit.id): \(what) \"\(fit.text)\" is cut to \(shown) characters" : nil
    case .title:
      return tooShort ? "\(fit.id): \"\(fit.text)\" is cut to \(shown) characters" : nil
    case .capsuleField:
      return wraps
        ? "\(fit.id): the text in a capsule field runs onto \(lines) lines, past its rounded ends" : nil
    case .besidePill:
      if cut, let squeezed = squeezedShare(fit) {
        return "\(fit.id): a pill takes the room of \"\(fit.text)\", cut with \(squeezed)% of its row"
      }
      return tooShort ? "\(fit.id): \"\(fit.text)\" is cut to \(shown) characters" : nil
    }
  }

  /// The title's share of its row in percent when a pill left it less than `titleShare`, else nil.
  private static func squeezedShare(_ fit: TextFit) -> Int? {
    guard fit.rowWidth > 0, fit.width + slack < fit.rowWidth * titleShare else { return nil }
    return Int((fit.width / fit.rowWidth * 100).rounded())
  }

  /// About how many characters show: the share of its whole length the room it had holds (on one line its width
  /// of the line's, on several its height of the whole text's).
  static func visible(_ fit: TextFit, lines: Int) -> Int {
    let whole = Double(fit.text.count)
    let share =
      lines > 1 && fit.fullHeight > fit.height + slack
      ? fit.height / fit.fullHeight : min(1, fit.width * Double(lines) / fit.lineWidth)
    return Int((whole * share).rounded(.down))
  }

  /// Where a pill goes beside a title in a row `rowWidth` wide: beside it when it fits in what the title leaves
  /// (`1 - titleShare` of the row, less the spacing), else under it, so that it never takes the title's room.
  enum PillPlacement: Equatable, Sendable { case beside, below }

  static func pillPlacement(rowWidth: Double, pillWidth: Double, spacing: Double) -> PillPlacement {
    pillWidth + spacing <= rowWidth * (1 - titleShare) + slack ? .beside : .below
  }

  /// Whether two frames overlap by more than `slack` points each way (touching edges do not).
  static func overlaps(_ first: CGRect, _ second: CGRect) -> Bool {
    let shared = first.intersection(second)
    return !shared.isNull && shared.width > slack && shared.height > slack
  }

  /// An element of a screen as the UI test reads it.
  struct Element: Equatable, Sendable {
    let id: String
    let frame: CGRect
    let isButton: Bool
  }

  /// The overlaps on a screen at rest: two buttons inside `area` (the content between the bars) that overlap
  /// (a button that holds the other whole is its row, not an overlap), and, at the foot of a scrolled list
  /// (`atFoot`), anything a `floating` button covers: the compose circle, a pinned Send. Mid-list a floating button
  /// over the content is the pattern; at the foot the content must clear it, or it can never be reached.
  static func overlapFaults(
    _ elements: [Element], area: CGRect, floating: Set<String> = [], atFoot: Bool = false
  ) -> [String] {
    let inside = elements.filter { area.contains($0.frame) && !floating.contains($0.id) }
    var faults: [String] = []
    let buttons = inside.filter(\.isButton)
    for (index, first) in buttons.enumerated() {
      for second in buttons[(index + 1)...] where clash(first.frame, second.frame) {
        faults.append("\(first.id) and \(second.id) overlap")
      }
    }
    guard atFoot else { return faults }
    for float in elements where floating.contains(float.id) {
      // A row that holds the circle whole is covered by it; only a container (not a button) holds it harmlessly.
      for element in inside where covers(float.frame, element) {
        faults.append("\(float.id) covers \(element.id) at the foot of the list")
      }
    }
    return faults
  }

  /// A floating button over an element it hides: a button, or a container that does not hold it whole; never
  /// what lies inside the button (its own glyph or label).
  private static func covers(_ float: CGRect, _ element: Element) -> Bool {
    guard overlaps(float, element.frame), !float.contains(element.frame) else { return false }
    return element.isButton || !element.frame.contains(float)
  }

  /// Buttons squeezed into a column: narrower than half the screen and half as tall again as wide, the shape of
  /// a label wrapping word by word or letter by letter (a row, however tall, is wider than that). This catches a
  /// wrapped label the in-app measuring cannot reach, such as a Menu's, which UIKit draws.
  /// `screenWidth` is the content's width (the narrow column's, when the app runs in one). A button shorter than
  /// `columnHeight` is an icon, not a wrapped label.
  static func columnFaults(_ elements: [Element], screenWidth: Double) -> [String] {
    elements.filter { element in
      let size = element.frame.size
      return element.isButton && size.width > 0 && Double(size.width) < screenWidth / 2
        && Double(size.height) > Double(size.width) * 1.5 && Double(size.height) >= columnHeight
    }
    .map {
      "\($0.id): a button \(Int($0.frame.width)) points wide and \(Int($0.frame.height)) tall, its label wrapping"
    }
  }

  private static func clash(_ first: CGRect, _ second: CGRect) -> Bool {
    overlaps(first, second) && !first.contains(second) && !second.contains(first)
  }

  /// The faults as the report's text, one per line in a stable order; empty when there are none.
  static func report(_ faults: some Collection<String>) -> String {
    faults.sorted().joined(separator: "\n")
  }
}
