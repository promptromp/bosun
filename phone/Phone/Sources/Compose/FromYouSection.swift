// From you, on Waiting between Needs you and Working (docs/phone-app.md, "Compose"): the composes still on their way,
// then the items the Macs list for them (open, or closed in the last day). Each row's pill: grey while filing or
// queued, teal while a window works on it, navy for a reply not read yet, amber when something in it waits on you.
import SwiftUI

/// A compose's page or an item's page, opened from From you.
struct PendingComposeRoute: Hashable {
  let id: String
}

struct ComposedItemRoute: Hashable {
  let deployment: String
  let itemId: String
}

/// The heading and the rows, as list rows of `WaitingList`.
struct FromYouSection: View {
  @EnvironmentObject var model: PhoneModel
  @EnvironmentObject var compose: ComposeModel
  let hasAbove: Bool
  let onOpen: (FromYouRow) -> Void
  @State private var refusal: String?

  var body: some View {
    let now = Date()
    let rows = FromYou.rows(pending: compose.pending, macs: model.macs, now: now)
    if !rows.isEmpty {
      CountHeading(
        title: "From you", count: rows.count, ground: Palette.fill, text: Palette.inkSoft,
        identifier: "from-you-heading", font: BosunType.captionHeading, color: Palette.inkSoft
      )
      .plainRow(top: hasAbove ? 18 : 4, bottom: 2)
      ForEach(rows) { row in
        Button {
          onOpen(row)
        } label: {
          FromYouRowView(row: row, macs: model.macs, seen: compose.seen, now: now)
        }
        .buttonStyle(.plain)
        .overlay(alignment: .bottom) { if row.id != rows.last?.id { Palette.line.frame(height: 1) } }
        .plainRow(top: 0, bottom: 0)
        .swipeActions(edge: .trailing) { cancelAction(row) }
        .accessibilityIdentifier("from-you-\(row.id)")
      }
      if let refusal {
        Text(refusal).font(.footnote).foregroundStyle(Palette.problem).plainRow(top: 4, bottom: 4)
          .accessibilityIdentifier("from-you-refusal")
      }
    }
  }

  /// Cancel, on a compose not taken yet: a save that loses to the Mac's claim, which then shows.
  @ViewBuilder private func cancelAction(_ row: FromYouRow) -> some View {
    if case .pending(let pending) = row, pending.canCancel || !pending.saved {
      Button("Cancel", role: .destructive) {
        Task { refusal = await compose.cancel(pending.id) }
      }
      .tint(Palette.destructiveFill)
      .accessibilityIdentifier("cancel-\(pending.id)")
    }
  }
}

/// One row: the title, the Mac and where it stands under it, and the pill.
struct FromYouRowView: View {
  let row: FromYouRow
  let macs: [MacRecord]
  let seen: [String: Date]
  let now: Date
  @Environment(\.dynamicTypeSize) private var typeSize

  /// Two lines each; six at the accessibility sizes, where a line holds a word or two (as the Working row's).
  private var lines: Int { typeSize.isAccessibilitySize ? 6 : 2 }

  var body: some View {
    PillBeside {
      VStack(alignment: .leading, spacing: 2) {
        // Its column's whole width before the measuring: a title wrapped at a long word is narrower than its column,
        // which would read as a pill taking its room.
        Text(title).font(.body.weight(.semibold)).foregroundStyle(Palette.ink).lineLimit(lines)
          .frame(maxWidth: .infinity, alignment: .leading)
          .layoutAudit("from-you-title-\(row.id)", .besidePill, text: title, font: .body.weight(.semibold))
        Text(second).font(.body).foregroundStyle(Palette.inkSoft).lineLimit(lines)
      }
      .frame(maxWidth: .infinity, alignment: .leading)
      .fixedSize(horizontal: false, vertical: true)
    } pill: {
      let pill = FromYouPill.of(row, macs: macs, seen: seen, now: now)
      Pill(words: pill.words, text: pill.text, ground: pill.ground, auditId: "from-you-pill-\(row.id)")
    }
    .layoutAuditRow()
    .padding(.vertical, 12)
    .contentShape(Rectangle())
    .accessibilityElement(children: .combine)
  }

  private var title: String {
    switch row {
    case .pending(let pending): pending.text.split(whereSeparator: \.isNewline).first.map(String.init) ?? ""
    case .item(_, let item): item.shownTitle
    }
  }

  private var second: String {
    switch row {
    case .pending(let pending):
      let mac = FromYou.mac(pending.deployment, in: macs)
      return pending.words(mac: mac, macName: MacName.text(pending.deployment, macs: macs), now: now)
    case .item(let deployment, let item):
      // The window an item is with goes here, beside the Mac: the pill says only "working".
      let name = MacName.text(deployment, macs: macs)
      let window = item.open ? item.workingIn.map { "with \(WindowLabel.text($0))" } : nil
      let state = item.summary ?? (item.state.isEmpty ? "filed" : item.state)
      return ([name] + (window.map { [$0] } ?? []) + [state]).joined(separator: " \u{00B7} ")
    }
  }
}

/// A row's pill: its words and colours.
struct FromYouPill {
  let words: String
  let ground: Color
  let text: Color

  static func of(_ row: FromYouRow, macs: [MacRecord], seen: [String: Date], now: Date) -> FromYouPill {
    switch row {
    case .pending(let pending):
      return pendingPill(pending.stage(mac: FromYou.mac(pending.deployment, in: macs), now: now))
    case .item(_, let item):
      return itemPill(ItemReading.of(item, seen: seen[item.id]))
    }
  }

  static func pendingPill(_ stage: PendingCompose.Stage) -> FromYouPill {
    let grey = { (words: String) in FromYouPill(words: words, ground: Palette.fill, text: Palette.muted) }
    switch stage {
    case .waitingForNetwork: return grey("offline")
    case .filing: return grey("filing")
    case .queued: return grey("queued")
    case .filed: return grey("filed")
    case .cancelled: return grey("cancelled")
    case .notFiled: return FromYouPill(words: "not filed", ground: Palette.amberSoft, text: Palette.amberText)
    case .notSent: return FromYouPill(words: "not sent", ground: Palette.amberSoft, text: Palette.amberText)
    }
  }

  static func itemPill(_ reading: ItemReading) -> FromYouPill {
    switch reading {
    case .needsYou: FromYouPill(words: reading.words, ground: Palette.amberSoft, text: Palette.amberText)
    case .unread: FromYouPill(words: reading.words, ground: Palette.action, text: Palette.onAction)
    case .working: FromYouPill(words: reading.words, ground: Palette.tealSoft, text: Palette.tealText)
    case .closed, .open: FromYouPill(words: reading.words, ground: Palette.fill, text: Palette.muted)
    }
  }
}
