// The Waiting list: the headline, the "Needs you" cards with their fold, and the snoozed row.
import SwiftUI

/// The count as the list's first row, for iOS before 26.
private struct WaitingCountRow: View {
  let text: String

  var body: some View {
    if !WaitingCountSubtitle.isNative {
      Text(text).font(.footnote).foregroundStyle(Palette.muted)
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
        .listRowInsets(EdgeInsets(top: 0, leading: 24, bottom: 8, trailing: 24))
        .accessibilityIdentifier("waiting-count")
    }
  }
}

struct WaitingList: View {
  @EnvironmentObject var model: PhoneModel
  @Binding var unfolded: Bool
  let headline: String
  let onOpen: (Ask) -> Void
  let onChoose: (Ask) -> Void
  let onVoice: (Ask) -> Void
  let onShowSnoozed: () -> Void

  var body: some View {
    List {
      WaitingCountRow(text: headline)
      lines
      if model.waiting.isEmpty {
        nothing
      } else {
        heading
        let visible = WaitingFold.visible(model.waiting.count, unfolded: unfolded)
        ForEach(model.waiting.prefix(visible), id: \.askId) { ask in card(ask) }
        if model.waiting.count > WaitingFold.shown + 1 { foldButton }
      }
      if !model.snoozed.isEmpty { snoozedRow }
    }
    .listStyle(.plain)
    .scrollContentBackground(.hidden)
    .background(Palette.bg)
  }

  // MARK: Lines and headings

  @ViewBuilder private var lines: some View {
    if let notice = model.notice {
      line(Text(notice)).accessibilityIdentifier("waiting-notice")
    }
    if model.asksError != nil {
      // The list is from the last good read: some requests may be missing.
      line(Text(CommandText.cloudDown)).accessibilityIdentifier("waiting-error")
    }
  }

  private func line(_ text: Text) -> some View {
    text.font(.footnote).foregroundStyle(Palette.muted)
      .plainRow(top: 0, bottom: 8)
  }

  private var nothing: some View {
    VStack(alignment: .leading, spacing: 4) {
      Text(WaitingCount.headline(needYou: 0, working: nil, snoozed: model.snoozed.count))
        .font(.headline).foregroundStyle(Palette.ink)
        .accessibilityIdentifier("waiting-nothing")
      if let last = model.lastAnswered {
        Text("Last answered \(Ages.text(last))").font(.footnote).foregroundStyle(Palette.muted)
      }
    }
    .plainRow(top: 8, bottom: 8)
  }

  /// "Needs you" with its count in a soft pill, read as one ("Needs you, 4").
  private var heading: some View {
    HStack {
      Text("Needs you").font(.headline).foregroundStyle(Palette.ink)
      Spacer()
      Text("\(model.waiting.count)").font(.footnote.weight(.semibold)).monospacedDigit()
        .foregroundStyle(Palette.accent)
        .padding(.horizontal, 9).padding(.vertical, 3)
        .background(Capsule().fill(Palette.accentSoft))
    }
    .accessibilityElement(children: .ignore)
    .accessibilityLabel("Needs you, \(model.waiting.count)")
    .accessibilityAddTraits(.isHeader)
    .accessibilityIdentifier("waiting-heading")
    .padding(.horizontal, 4)
    .plainRow(top: 4, bottom: 6)
  }

  // MARK: Cards

  private func card(_ ask: Ask) -> some View {
    WaitingCard(
      ask: ask,
      handlers: CardHandlers(
        answer: { text, via in Task { await model.answer(ask, text: text, via: via) } },
        choose: { onChoose(ask) },
        voice: { onVoice(ask) },
        open: { onOpen(ask) },
        snooze: { until in Task { await model.snooze(ask, until: until) } },
        dismiss: { model.dismiss(ask) })
    )
    .plainRow(top: 7, bottom: 7)
    .swipeActions(edge: .trailing) {
      Button("Dismiss", role: .destructive) { model.dismiss(ask) }
    }
  }

  private var foldButton: some View {
    let hidden = WaitingFold.hidden(model.waiting.count, unfolded: false)
    let label = unfolded ? "Show fewer" : "Show \(hidden) more"
    return Button {
      withAnimation { unfolded.toggle() }
    } label: {
      HStack(spacing: 6) {
        Text(label)
        Image(systemName: unfolded ? "chevron.up" : "chevron.down").accessibilityHidden(true)
      }
      .font(.subheadline.weight(.semibold)).foregroundStyle(Palette.accent)
      .frame(maxWidth: .infinity, minHeight: 44)
      .contentShape(Rectangle())
    }
    .buttonStyle(.plain)
    .accessibilityLabel(label)
    .accessibilityIdentifier("waiting-fold")
    .plainRow(top: 0, bottom: 0)
  }

  private var snoozedRow: some View {
    let label = "Snoozed \u{00B7} \(model.snoozed.count)"
    return Button(action: onShowSnoozed) {
      HStack {
        Text(label).font(.subheadline.weight(.semibold)).foregroundStyle(Palette.ink)
        Spacer()
        Image(systemName: "chevron.right").font(.footnote.weight(.semibold))
          .foregroundStyle(Palette.muted).accessibilityHidden(true)
      }
      .padding(.horizontal, 4)
      .frame(minHeight: 44)
      .contentShape(Rectangle())
    }
    .buttonStyle(.plain)
    .accessibilityLabel(label)
    .accessibilityIdentifier("waiting-snoozed")
    .plainRow(top: 7, bottom: 7)
  }
}

extension View {
  /// A list row with no ground, no separator and the screen's 20-point margins.
  fileprivate func plainRow(top: CGFloat, bottom: CGFloat) -> some View {
    listRowBackground(Color.clear)
      .listRowSeparator(.hidden)
      .listRowInsets(EdgeInsets(top: top, leading: 20, bottom: bottom, trailing: 20))
  }
}
