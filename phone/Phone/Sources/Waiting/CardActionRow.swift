// The buttons of a Waiting card: the main answer as an accent capsule, a second as plain text, and snooze
// and more as round buttons. When they do not fit on one line (a long option, large type, a small phone)
// snooze and more move to their own line under the answers.
import SwiftUI

/// What a card's buttons do; the list builds one per request.
struct CardHandlers {
  /// The text and the `via` of an answer given by a button.
  var answer: (String, String) -> Void
  var choose: () -> Void
  var voice: () -> Void
  var open: () -> Void
  var snooze: (Date) -> Void
  var dismiss: () -> Void
}

/// The snooze choices of a request as menu items, or the one disabled line that says when it expires.
struct SnoozeMenuItems: View {
  let ask: Ask
  let onSnooze: (Date) -> Void

  var body: some View {
    let now = Date()
    let offered = SnoozeRule.offered(sentAt: ask.sentAt, now: now, calendar: .current)
    if offered.isEmpty {
      Button(SnoozeText.expires(sentAt: ask.sentAt, now: now, calendar: .current, locale: .current)) {}
        .disabled(true)
    } else {
      ForEach(Array(offered.enumerated()), id: \.offset) { _, item in
        Button(
          SnoozeText.label(
            item.choice, until: item.until, now: now, calendar: .current, locale: .current)
        ) { snooze(item.choice) }
      }
    }
  }

  /// The end is worked out when the choice is tapped, not when the menu was drawn, which may be long ago;
  /// one that is no longer before the request expires is not made.
  private func snooze(_ choice: SnoozeChoice) {
    let now = Date()
    let until = SnoozeRule.until(choice, now: now, calendar: .current)
    if SnoozeRule.valid(until: until, now: now, sentAt: ask.sentAt) { onSnooze(until) }
  }
}

struct CardActionRow: View {
  let ask: Ask
  let handlers: CardHandlers
  @Environment(\.dynamicTypeSize) private var typeSize
  /// The round buttons grow with the text, so that their glyphs never spill out of them or into each other.
  @ScaledMetric(relativeTo: .footnote) private var diameter: CGFloat = 36

  /// At the accessibility sizes the actions stack, the main answer's label wrapping instead of being cut.
  private var stacked: Bool { typeSize.isAccessibilitySize }

  var body: some View {
    if stacked {
      VStack(alignment: .leading, spacing: 0) {
        answers
        HStack(spacing: 4) {
          Spacer(minLength: 0)
          circles
        }
      }
    } else {
      fitting
    }
  }

  private var fitting: some View {
    ViewThatFits(in: .horizontal) {
      HStack(spacing: 4) {
        answers
        Spacer(minLength: 4)
        circles
      }
      VStack(alignment: .leading, spacing: 0) {
        HStack(spacing: 4) { answers }
        HStack(spacing: 0) {
          Spacer(minLength: 0)
          circles
        }
      }
    }
  }

  @ViewBuilder private var answers: some View {
    let actions = CardActions.of(ask)
    switch actions.main {
    case .approve:
      mainButton("Approve", id: "approve") { handlers.answer("approve", "in-app") }
    case .recommended(let label, let option):
      mainButton("★ \(label)", id: "recommended") {
        handlers.answer(label, ChoiceVia.inApp(option))
      }
    case .choose:
      mainButton("Choose…", id: "choose", action: handlers.choose)
    case .atMac:
      atMacNote
    }
    switch actions.second {
    case .deny: secondButton(CardActions.denyLabel(ask), id: "deny") { handlers.answer("deny", "in-app") }
    case .choose: secondButton("Choose…", id: "choose", action: handlers.choose)
    case nil: EmptyView()
    }
  }

  /// In place of the answers on a request only the Mac can answer: a note, never a button.
  private var atMacNote: some View {
    Label(CardActions.atMacLabel, systemImage: "desktopcomputer")
      .font(.subheadline.weight(.semibold))
      .foregroundStyle(Palette.accent)
      .frame(minHeight: 44, alignment: .leading)
      .accessibilityElement(children: .ignore)
      .accessibilityLabel(CardActions.atMacLabel)
      .accessibilityIdentifier("at-mac-\(ask.askId)")
  }

  /// A long label is cut with "…" on one line, or wraps over the full width when stacked; the full text is
  /// also on the request's page.
  private func mainButton(_ title: String, id: String, action: @escaping () -> Void) -> some View {
    Button(action: action) {
      Text(title).font(.subheadline.weight(.semibold)).lineLimit(stacked ? nil : 1)
        .truncationMode(.tail)
        .multilineTextAlignment(.center)
        .fixedSize(horizontal: false, vertical: stacked)
        .frame(maxWidth: stacked ? .infinity : nil)
        .foregroundStyle(Palette.accentText)
        .padding(.horizontal, stacked ? 24 : 18).padding(.vertical, stacked ? 16 : 9)
        .background(mainShape.fill(Palette.accent))
        .frame(minHeight: 44)
        .contentShape(Rectangle())
    }
    .buttonStyle(.plain)
    .accessibilityLabel(title)
    .accessibilityIdentifier("\(id)-\(ask.askId)")
  }

  /// A capsule on one line; once the label wraps, a capsule's radius would cut into the words, so the
  /// stacked button is a rounded rectangle.
  private var mainShape: AnyShape {
    stacked ? AnyShape(RoundedRectangle(cornerRadius: 28, style: .continuous)) : AnyShape(Capsule())
  }

  private func secondButton(_ title: String, id: String, action: @escaping () -> Void) -> some View {
    Button(action: action) {
      Text(title).font(.subheadline.weight(.semibold)).lineLimit(1)
        .foregroundStyle(Palette.accent)
        .padding(.horizontal, 10)
        .frame(minHeight: 44)
        .contentShape(Rectangle())
    }
    .buttonStyle(.plain)
    .fixedSize()
    .accessibilityIdentifier("\(id)-\(ask.askId)")
  }

  @ViewBuilder private var circles: some View {
    Menu {
      SnoozeMenuItems(ask: ask, onSnooze: handlers.snooze)
    } label: {
      circle("clock")
    }
    .buttonStyle(.plain)
    .menuIndicator(.hidden)
    .accessibilityLabel("Snooze")
    .accessibilityIdentifier("snooze-\(ask.askId)")
    Menu {
      Button("Open", action: handlers.open)
      if !ask.needsMac { Button("Answer by voice", action: handlers.voice) }
      Menu("Snooze") { SnoozeMenuItems(ask: ask, onSnooze: handlers.snooze) }
      Button("Dismiss", role: .destructive, action: handlers.dismiss)
    } label: {
      circle("ellipsis")
    }
    .buttonStyle(.plain)
    .menuIndicator(.hidden)
    .accessibilityLabel("More")
    .accessibilityIdentifier("more-\(ask.askId)")
  }

  /// A 36-point round button inside the 44-point touch target; both grow with the text.
  private func circle(_ symbol: String) -> some View {
    Image(systemName: symbol)
      .font(.footnote.weight(.semibold))
      .foregroundStyle(Palette.muted)
      .frame(width: diameter, height: diameter)
      .background(Circle().fill(Palette.surface2))
      .frame(width: diameter + 8, height: diameter + 8)
      .contentShape(Rectangle())
  }
}
