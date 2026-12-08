// A Mac's seven days: chips in a row, or at the accessibility sizes one full-width row per day with its name and a
// check mark, so that nothing sits against an edge. On: teal, as a switch that is on; off: an outline with readable
// text. The page shows them (`toggle` nil); the Schedule Edit sheet makes each a button.
import SwiftUI

struct ScheduleDays: View {
  let days: String
  /// False while the Mac's password holds the days back: shown whole, nothing to press.
  var enabled = true
  /// The tests' id of each day: `<prefix>-<letter>`.
  var prefix = "day"
  var toggle: ((Character) -> Void)?
  @Environment(\.dynamicTypeSize) private var typeSize

  var body: some View {
    if typeSize.isAccessibilitySize {
      VStack(spacing: 6) {
        ForEach(MacDays.letters, id: \.self) { day($0, wide: true) }
      }
    } else if toggle != nil {
      // Each day a button of at least 44 points (Apple's tap minimum): one row where seven fit, else two rows,
      // four and three (an iPhone SE's sheet has about 41 points for each of seven).
      ViewThatFits(in: .horizontal) {
        HStack(spacing: Self.gap) { ForEach(MacDays.letters, id: \.self) { day($0, wide: false) } }
        Grid(horizontalSpacing: Self.gap, verticalSpacing: 6) {
          GridRow { ForEach(MacDays.letters.prefix(4), id: \.self) { day($0, wide: false) } }
          GridRow {
            ForEach(MacDays.letters.dropFirst(4), id: \.self) { day($0, wide: false) }
            Color.clear.gridCellUnsizedAxes([.horizontal, .vertical])
          }
        }
      }
    } else {
      HStack(spacing: Self.gap) {
        ForEach(MacDays.letters, id: \.self) { day($0, wide: false) }
      }
    }
  }

  private static let gap: CGFloat = 3

  @ViewBuilder private func day(_ letter: Character, wide: Bool) -> some View {
    let on = MacDays.selected(days).contains(letter)
    if let toggle {
      Button {
        toggle(letter)
      } label: {
        face(letter, on: on, wide: wide)
      }
      .buttonStyle(ReadableButtonStyle())
      .disabled(!enabled)
      .modifier(DayAccess(letter: letter, on: on, prefix: prefix))
    } else {
      face(letter, on: on, wide: wide)
        .accessibilityElement(children: .ignore)
        .modifier(DayAccess(letter: letter, on: on, prefix: prefix))
    }
  }

  @ViewBuilder private func face(_ letter: Character, on: Bool, wide: Bool) -> some View {
    if wide {
      HStack {
        // One line, scaled down rather than broken ("Wednes-day").
        Text(MacDays.fullNames[String(letter)] ?? String(letter)).lineLimit(1).minimumScaleFactor(0.6)
        Spacer()
        if on { Image(systemName: "checkmark") }
      }
      .font(.body.weight(.semibold))
      .padding(.horizontal, 14)
      .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
      .background(fill(on))
      .foregroundStyle(text(on))
    } else {
      Text(String(letter))
        .font(.body.weight(.semibold))
        .frame(minWidth: toggle == nil ? nil : 44, maxWidth: .infinity, minHeight: 44)
        .background(fill(on))
        .foregroundStyle(text(on))
    }
  }

  private func fill(_ on: Bool) -> some View {
    RoundedRectangle(cornerRadius: 8)
      .fill(on ? Palette.switchOn : Color.clear)
      .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(on ? Color.clear : Palette.muted, lineWidth: 1))
  }

  private func text(_ on: Bool) -> Color { on ? Palette.onTeal : Palette.muted }
}
