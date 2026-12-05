// The Working section at the foot of Waiting: the windows of the owner's Macs that work or wait, as open rows
// parted by thin lines, each with how long and a tap that goes where the row's reading says. (The heading and
// the group are two list rows of `WaitingList`; the row is `WorkingRowView`, split off to keep each view short.)
import SwiftUI

/// A section heading: a dot and the title in the section's colour, read as one with its count ("Needs you, 4").
/// The counts are in the summary under the screen's title, so the heading does not repeat them.
struct CountHeading: View {
  let title: String
  let count: Int
  let dot: Color
  let text: Color
  let identifier: String

  var body: some View {
    HStack(spacing: 8) {
      Circle().fill(dot).frame(width: 8, height: 8)
      Text(title).font(BosunType.sectionHeading).foregroundStyle(text)
      Spacer()
    }
    .accessibilityElement(children: .ignore)
    .accessibilityLabel("\(title), \(count)")
    .accessibilityAddTraits(.isHeader)
    .accessibilityIdentifier(identifier)
  }
}

/// A Mac's page, opened from a Working row (the Macs tab opens the same page by the Mac's name).
struct MacPageRoute: Hashable {
  let deployment: String
}

/// The heading and the group of Working rows, as two list rows.
struct WorkingSection: View {
  let list: WorkingList
  /// Whether a card or the Snoozed row sits above, which the 28 points above the heading are counted from.
  let hasAbove: Bool
  let onTap: (WorkingRow) -> Void
  /// Whether a working row may be told something (its Mac reported that window), and what telling does.
  let canTell: (WorkingRow) -> Bool
  let onTell: (WorkingRow) -> Void

  var body: some View {
    if !list.rows.isEmpty {
      CountHeading(
        title: "Working", count: list.rows.count, dot: Palette.teal, text: Palette.tealText,
        identifier: "working-heading"
      )
      .plainRow(top: hasAbove ? 18 : 4, bottom: 2)
      group.plainRow(top: 0, bottom: 8)
    }
  }

  private var group: some View {
    let now = Date()
    return VStack(spacing: 0) {
      ForEach(Array(list.rows.enumerated()), id: \.offset) { index, row in
        if index > 0 { separator }
        rowControl(row, now: now)
          .accessibilityLabel(WorkingText.spoken(row, now: now))
          .accessibilityIdentifier("working-\(row.deployment)-\(row.window)")
      }
      if list.idle > 0 {
        separator
        Text("\(list.idle) idle").font(.subheadline).foregroundStyle(Palette.muted)
          .padding(.vertical, 12)
          .frame(maxWidth: .infinity, alignment: .leading)
          .accessibilityIdentifier("working-idle")
      }
    }
  }

  /// A tap goes where the row's reading says. A working row that can be told something is a `Menu` whose
  /// primary action is that tap, so that a long press offers "Tell this window…" for this row: one
  /// `.contextMenu` per row does not work, the list keeping one for the whole group's cell.
  @ViewBuilder private func rowControl(_ row: WorkingRow, now: Date) -> some View {
    let label = WorkingRowView(row: row, now: now)
    if isWorking(row), canTell(row) {
      Menu {
        Button("Tell this window\u{2026}", systemImage: "text.bubble") { onTell(row) }
      } label: {
        label
      } primaryAction: {
        onTap(row)
      }
      .buttonStyle(.plain)
    } else {
      Button {
        onTap(row)
      } label: {
        label
      }
      .buttonStyle(.plain)
    }
  }

  private func isWorking(_ row: WorkingRow) -> Bool {
    if case .working = row.reading { return true }
    return false
  }

  private var separator: some View { Palette.line.frame(height: 1) }
}

/// One window: its name, the Mac and what it is doing under it, and how long in a pill.
struct WorkingRowView: View {
  let row: WorkingRow
  let now: Date
  @Environment(\.dynamicTypeSize) private var typeSize

  /// Beside the text; under it at the accessibility sizes, where the pill would leave the words no room.
  private var layout: AnyLayout {
    typeSize.isAccessibilitySize
      ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8)) : AnyLayout(HStackLayout(spacing: 12))
  }

  var body: some View {
    layout {
      VStack(alignment: .leading, spacing: 2) {
        Text(WindowLabel.text(row.window)).font(.body.weight(.semibold))
          .foregroundStyle(Palette.ink)
        Text(WorkingText.second(row, now: now)).font(.subheadline).foregroundStyle(Palette.muted)
      }
      .frame(maxWidth: .infinity, alignment: .leading)
      .fixedSize(horizontal: false, vertical: true)
      pill
    }
    .padding(.vertical, 12)
    .frame(maxWidth: .infinity)
    .opacity(row.asOf == nil ? 1 : 0.5)
    .contentShape(Rectangle())
  }

  private var pill: some View {
    let colors = WorkingText.pillColors(row.reading)
    return Text(ShortDuration.text(since: row.since, now: now))
      .font(.caption.weight(.semibold)).monospacedDigit()
      .foregroundStyle(colors.text)
      .padding(.horizontal, 9).padding(.vertical, 3)
      .background(Capsule().fill(colors.ground))
      .fixedSize()
  }
}

/// The words and colours of a Working row.
enum WorkingText {
  /// "Work · running the tests", "Home · waits on you", "Lab · waits at the Mac · as of 14:02", "Lab · waiting"
  /// (the requests could not be read), "Attic · working · as of yesterday 17:42".
  static func second(_ row: WorkingRow, now: Date = Date()) -> String {
    var parts = [MacTitle.text(deployment: row.deployment, statusName: row.macName), reading(row.reading)]
    if let asOf = row.asOf {
      parts.append(AsOfText.text(asOf, now: now, calendar: .current, locale: .current))
    }
    return parts.joined(separator: " \u{00B7} ")
  }

  private static func reading(_ reading: WorkingRow.Reading) -> String {
    switch reading {
    case .working(let doing): doing ?? "working"
    case .waitsOnYou: "waits on you"
    case .waitsSnoozed: "waits on you \u{00B7} snoozed"
    case .waitsAtMac: "waits at the Mac"
    case .waitingUnknown: "waiting"
    }
  }

  /// What VoiceOver reads: "api, Work · running the tests, 2 minutes ago".
  static func spoken(_ row: WorkingRow, now: Date) -> String {
    "\(WindowLabel.text(row.window)), \(second(row, now: now)), \(Ages.spoken(row.since, now: now))"
  }

  static func pillColors(_ reading: WorkingRow.Reading) -> (ground: Color, text: Color) {
    switch reading {
    case .working: (Palette.tealSoft, Palette.tealText)
    case .waitsOnYou: (Palette.amberSoft, Palette.amberText)
    case .waitsSnoozed, .waitsAtMac, .waitingUnknown: (Palette.fill, Palette.muted)
    }
  }
}
