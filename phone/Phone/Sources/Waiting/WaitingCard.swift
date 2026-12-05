// One request on Waiting, as a card: who asked and how long ago, the title, what answering does, and the
// buttons. Tapping the card outside its buttons opens the request's page (`handlers.open`).
import SwiftUI

struct WaitingCard: View {
  let ask: Ask
  /// The Mac records the model holds, for the Mac's display name.
  let macs: [MacRecord]
  let handlers: CardHandlers

  private var who: String {
    "\(MacName.text(ask.deployment, macs: macs)) \u{00B7} \(WindowLabel.text(ask.window))"
  }

  var body: some View {
    let now = Date()
    let happens = WhatHappens.of(ask)
    VStack(alignment: .leading, spacing: 0) {
      HStack {
        Text(who)
        Spacer(minLength: 8)
        Text(ShortDuration.text(since: ask.sentAt, now: now))
      }
      .font(.footnote).foregroundStyle(Palette.muted)
      Text(ask.title).font(.headline).foregroundStyle(Palette.ink)
        .padding(.top, 6)
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityIdentifier("title-\(ask.askId)")
      if !ask.subtitle.isEmpty {
        // A proposal's "what it is about" ("GitHub PR · merge · acme/web#9"), under its title.
        Text(ask.subtitle).font(.subheadline).foregroundStyle(.secondary).padding(.top, 2)
          .fixedSize(horizontal: false, vertical: true)
          .accessibilityIdentifier("subtitle-\(ask.askId)")
      }
      if let happens { box(happens).padding(.top, 11) }
      CardActionRow(ask: ask, handlers: handlers).padding(.top, 11)
    }
    .padding(.top, 16).padding(.bottom, 11).padding(.horizontal, 18)
    .frame(maxWidth: .infinity, alignment: .leading)
    .background(Palette.surface)
    .overlay(alignment: .leading) { Palette.needsLine.frame(width: 3) }
    .clipShape(RoundedRectangle(cornerRadius: 18, style: .continuous))
    .softShadow()
    .contentShape(RoundedRectangle(cornerRadius: 18, style: .continuous))
    .onTapGesture(perform: handlers.open)
    .accessibilityElement(children: .contain)
    .accessibilityLabel(spoken(happens, now: now))
    .accessibilityIdentifier("row-\(ask.askId)")
  }

  private func box(_ happens: WhatHappens) -> some View {
    HStack(alignment: .firstTextBaseline, spacing: 8) {
      Image(systemName: "arrow.right").font(.footnote.weight(.semibold)).foregroundStyle(Palette.accent)
        .accessibilityHidden(true)
      Text(happens.text).font(.footnote).foregroundStyle(Palette.ink)
        .lineLimit(happens.clamped ? 2 : nil)
        .frame(maxWidth: .infinity, alignment: .leading)
        .fixedSize(horizontal: false, vertical: true)
    }
    .padding(.vertical, 10).padding(.horizontal, 12)
    .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Palette.surface2))
  }

  /// "work, invoice-exporter, 4 minutes ago. Push the fix? Pushes 3 commits…": the card read as one element.
  private func spoken(_ happens: WhatHappens?, now: Date) -> String {
    let mac = MacName.text(ask.deployment, macs: macs)
    let age = Ages.spoken(ask.sentAt, now: now)
    let head = "\(mac), \(WindowLabel.text(ask.window)), \(age)."
    let subtitle = ask.subtitle.isEmpty ? nil : "\(ask.subtitle)."
    return [head, ask.title, subtitle, happens?.text].compactMap { $0 }.joined(separator: " ")
  }
}

enum WindowLabel {
  /// The window as a person says it; a request with none is bosun's own.
  static func text(_ window: String) -> String {
    let words = SpokenName.words(window)
    return words.isEmpty ? "bosun" : words
  }
}
