// The Waiting list: the headline, the "Needs you" cards with their fold, the snoozed row, From you and Working.
import SwiftUI

struct WaitingList: View {
  @EnvironmentObject var model: PhoneModel
  @EnvironmentObject var compose: ComposeModel
  @Binding var unfolded: Bool
  let onOpen: (Ask) -> Void
  /// A proposal's page with the Other… box open.
  let onOther: (Ask) -> Void
  let onChoose: (Ask) -> Void
  let onVoice: (Ask) -> Void
  let onShowSnoozed: () -> Void
  let onOpenMac: (String) -> Void
  /// A From you row's page.
  let onOpenFromYou: (FromYouRow) -> Void
  /// The card a Working row asked to scroll to, once the fold is open.
  @State private var scrollTarget: String?
  /// The window a Working row's menu is telling something.
  @State private var tell: TellTarget?

  var body: some View {
    ScrollViewReader { proxy in
      list.onChange(of: scrollTarget) { _, target in
        guard let target else { return }
        scrollTarget = nil
        withAnimation { proxy.scrollTo(target, anchor: .top) }
      }
    }
    .sheet(item: $tell) { target in
      NavigationStack { MessageSheet(target: target) }
        .environmentObject(model)
        .presentationDetents([.large])
    }
  }

  private var list: some View {
    List {
      lines
      if model.waiting.isEmpty {
        nothing
      } else {
        heading
        let visible = WaitingFold.visible(model.waiting.count, unfolded: unfolded)
        ForEach(model.waiting.prefix(visible), id: \.askId) { ask in
          card(ask, last: ask.askId == model.waiting.prefix(visible).last?.askId)
        }
        if model.waiting.count > WaitingFold.shown + 1 { foldButton }
      }
      if !model.snoozed.isEmpty { snoozedRow }
      FromYouSection(hasAbove: !model.waiting.isEmpty || !model.snoozed.isEmpty, onOpen: onOpenFromYou)
      WorkingSection(
        list: model.working, hasAbove: !model.waiting.isEmpty || !model.snoozed.isEmpty || hasFromYou,
        onTap: openWorking, canTell: { tellTarget($0) != nil }, onTell: { tell = tellTarget($0) })
    }
    .listStyle(.plain)
    .bosunGround()
  }

  private var hasFromYou: Bool {
    !FromYou.rows(pending: compose.pending, macs: model.macs, now: Date()).isEmpty
  }

  // MARK: Lines and headings

  @ViewBuilder private var lines: some View {
    if let notice = model.notice {
      line(Text(notice)).accessibilityIdentifier("waiting-notice")
    }
    if model.asksError != nil, !model.waiting.isEmpty {
      // The list is from the last good read: some requests may be missing. (With none waiting, the
      // Needs-you line says so itself.)
      line(Text(CommandText.cloudDown)).accessibilityIdentifier("waiting-error")
    }
  }

  private func line(_ text: Text) -> some View {
    text.font(.footnote).foregroundStyle(Palette.muted)
      .plainRow(top: 0, bottom: 8)
  }

  /// The Needs-you line when no request waits: "Nothing needs you" (with how many are snoozed), or, when the
  /// requests could not be read, the cloud-down sentence, since "nothing" would be a false all-clear.
  private var nothing: some View {
    let failed = model.asksError != nil
    let words =
      failed
      ? CommandText.cloudDown
      : WaitingCount.headline(needYou: 0, working: nil, snoozed: model.snoozed.count)
    return VStack(alignment: .leading, spacing: 4) {
      Text(words)
        .font(.headline).foregroundStyle(Palette.ink)
        .accessibilityIdentifier(failed ? "waiting-error" : "waiting-nothing")
      if let last = model.lastAnswered {
        Text("Last answered \(Ages.text(last))").font(.footnote).foregroundStyle(Palette.muted)
      }
    }
    .plainRow(top: 8, bottom: 8)
  }

  private var heading: some View {
    CountHeading(
      title: "Needs you", count: model.waiting.count, ground: Palette.amberSoft, text: Palette.amberText,
      identifier: "waiting-heading", font: BosunType.captionHeading, color: Palette.inkSoft
    )
    .plainRow(top: 14, bottom: 0)
  }

  /// The sheet's target for a working row: its Mac, known by name, and that Mac's report naming the window.
  private func tellTarget(_ row: WorkingRow) -> TellTarget? {
    let name = Deployment.clean(row.deployment)
    return TellTarget(
      record: model.macs.first { Deployment.clean($0.deployment) == name }, window: row.window)
  }

  /// A Working row's tap: to its newest card (unfolding first), to Snoozed, or to its Mac's page.
  private func openWorking(_ row: WorkingRow) {
    switch row.reading {
    case .waitsOnYou(let askId):
      unfolded = true
      scrollTarget = askId
    case .waitsSnoozed: onShowSnoozed()
    case .working, .waitsAtMac, .waitingUnknown, .exited: onOpenMac(row.deployment)
    }
  }

  // MARK: Cards

  private func card(_ ask: Ask, last: Bool) -> some View {
    WaitingCard(
      ask: ask, macs: model.macs, note: model.proposalNotes[ask.askId],
      handlers: CardHandlers(
        answer: { text, via in Task { await model.answer(ask, text: text, via: via) } },
        choose: { onChoose(ask) },
        voice: { onVoice(ask) },
        open: { onOpen(ask) },
        other: { onOther(ask) },
        snooze: { until in Task { await model.snooze(ask, until: until) } },
        dismiss: { model.dismiss(ask) },
        send: { Task { await model.flushOutbox() } })
    )
    .overlay(alignment: .bottom) { if !last { Palette.line.frame(height: 1) } }
    // The amber rail at the screen's edge, beside the row's 20-point inset: this request needs you. A notice, which
    // asks nothing, has a quiet one.
    .background(alignment: .leading) {
      (ask.isNotice ? Palette.line : Palette.amber)
        .frame(width: 3).padding(.vertical, 8).padding(.leading, -20)
    }
    .plainRow(top: 0, bottom: 0)
    .swipeActions(edge: .trailing) {
      // Its own red: the app's tint (navy, near-white in dark mode) left the white word unreadable.
      Button("Dismiss", role: .destructive) { model.dismiss(ask) }
        .tint(Palette.destructiveFill)
        .accessibilityIdentifier("dismiss-\(ask.askId)")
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
      .font(.subheadline.weight(.semibold)).foregroundStyle(Palette.action)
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
  func plainRow(top: CGFloat, bottom: CGFloat) -> some View {
    listRowBackground(Color.clear)
      .listRowSeparator(.hidden)
      .listRowInsets(EdgeInsets(top: top, leading: 20, bottom: bottom, trailing: 20))
  }
}
