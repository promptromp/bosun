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
        ) { onSnooze(item.until) }
      }
    }
  }
}

struct CardActionRow: View {
  let ask: Ask
  let handlers: CardHandlers

  var body: some View {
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
    }
    switch actions.second {
    case .deny: secondButton("Deny", id: "deny") { handlers.answer("deny", "in-app") }
    case .choose: secondButton("Choose…", id: "choose", action: handlers.choose)
    case nil: EmptyView()
    }
  }

  /// A long label is cut with "…" on one line; the full text is on the request's page.
  private func mainButton(_ title: String, id: String, action: @escaping () -> Void) -> some View {
    Button(action: action) {
      Text(title).font(.subheadline.weight(.semibold)).lineLimit(1).truncationMode(.tail)
        .foregroundStyle(Palette.accentText)
        .padding(.horizontal, 18).padding(.vertical, 9)
        .background(Capsule().fill(Palette.accent))
        .frame(minHeight: 44)
        .contentShape(Rectangle())
    }
    .buttonStyle(.plain)
    .accessibilityLabel(title)
    .accessibilityIdentifier("\(id)-\(ask.askId)")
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
      Button("Answer by voice", action: handlers.voice)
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

  /// A 36-point round button inside the 44-point touch target.
  private func circle(_ symbol: String) -> some View {
    Image(systemName: symbol)
      .font(.footnote.weight(.semibold))
      .foregroundStyle(Palette.muted)
      .frame(width: 36, height: 36)
      .background(Circle().fill(Palette.surface2))
      .frame(width: 44, height: 44)
      .contentShape(Rectangle())
  }
}
