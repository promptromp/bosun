// One request on Waiting, as an open row on the screen's ground (no box): who asked and how long ago, the
// title, what answering does in plain words, and the buttons. Tapping the row outside its buttons opens the
// request's page (`handlers.open`). Rows are parted by thin lines (WaitingList).
import SwiftUI

struct WaitingCard: View {
  let ask: Ask
  /// The Mac records the model holds, for the Mac's display name.
  let macs: [MacRecord]
  /// What I last wrote about this proposal (Other…), if anything.
  var note: String?
  let handlers: CardHandlers
  /// More, on a choice with a recommendation: the row open to the rest.
  @State private var expanded = false

  private var who: String {
    "\(MacName.text(ask.deployment, macs: macs)) \u{00B7} \(WindowLabel.text(ask.window))"
  }

  var body: some View {
    let now = Date()
    let happens = WhatHappens.of(ask)
    let recommendation = Recommendation.of(ask)
    let recap = CardRecap.line(ask)
    VStack(alignment: .leading, spacing: 0) {
      HStack {
        Text(who)
        Spacer(minLength: 8)
        Text(ShortDuration.text(since: ask.sentAt, now: now))
      }
      .font(.subheadline).foregroundStyle(Palette.muted)
      Text(ask.title).font(BosunType.rowTitle).foregroundStyle(Palette.ink)
        .padding(.top, 6)
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityIdentifier("title-\(ask.askId)")
      if !ask.subtitle.isEmpty {
        // A proposal's "what it is about" ("GitHub PR · merge · acme/web#9"), under its title.
        Text(ask.subtitle).font(.subheadline).foregroundStyle(Palette.muted).padding(.top, 2)
          .fixedSize(horizontal: false, vertical: true)
          .accessibilityIdentifier("subtitle-\(ask.askId)")
      }
      if let note {
        Text(ProposalNote.wroteLine(note)).font(.subheadline).italic().foregroundStyle(Palette.inkSoft)
          .padding(.top, 4)
          .fixedSize(horizontal: false, vertical: true)
          .accessibilityIdentifier("note-\(ask.askId)")
      }
      if let recap {
        // What it is and why it came up (the recap's first line); the page shows the rest.
        Text(recap).font(.subheadline).foregroundStyle(Palette.inkSoft).lineLimit(2)
          .padding(.top, 4)
          .fixedSize(horizontal: false, vertical: true)
          .accessibilityIdentifier("recap-\(ask.askId)")
      }
      if let recommendation {
        RecommendationBlock(recommendation: recommendation, askId: ask.askId, expanded: $expanded)
          .padding(.top, 6)
      }
      if let happens { explanation(happens).padding(.top, 6) }
      CardActionRow(ask: ask, handlers: handlers).padding(.top, recommendation == nil ? 8 : 0)
    }
    .padding(.top, 14).padding(.bottom, 6)
    .frame(maxWidth: .infinity, alignment: .leading)
    .contentShape(Rectangle())
    .onTapGesture(perform: handlers.open)
    .accessibilityElement(children: .contain)
    .accessibilityLabel(spoken(happens, recommendation, recap, now: now))
    .accessibilityIdentifier("row-\(ask.askId)")
  }

  private func explanation(_ happens: WhatHappens) -> some View {
    Text(happens.text).font(.body).foregroundStyle(Palette.inkSoft)
      .lineLimit(happens.clamped ? 2 : nil)
      .frame(maxWidth: .infinity, alignment: .leading)
      .fixedSize(horizontal: false, vertical: true)
  }

  /// "work, invoice-exporter, 4 minutes ago. Push the fix? Pushes 3 commits…": the card read as one element.
  private func spoken(
    _ happens: WhatHappens?, _ recommendation: Recommendation?, _ recap: String?, now: Date
  ) -> String {
    let mac = MacName.text(ask.deployment, macs: macs)
    let age = Ages.spoken(ask.sentAt, now: now)
    let head = "\(mac), \(WindowLabel.text(ask.window)), \(age)."
    let subtitle = ask.subtitle.isEmpty ? nil : "\(ask.subtitle)."
    let recommended = recommendation.map { "\($0.spoken)." }
    let wrote = note.map { "\(ProposalNote.wroteLine($0))." }
    return [head, ask.title, subtitle, wrote, recap, recommended, happens?.text].compactMap { $0 }.joined(
      separator: " ")
  }
}

enum WindowLabel {
  /// The window as a person says it; a request with none is bosun's own.
  static func text(_ window: String) -> String {
    let words = SpokenName.words(window)
    return words.isEmpty ? "bosun" : words
  }
}
