// The buttons of a Waiting row: the main answer as a teal pill, a second as a filled pill, and snooze and more
// as bare icons. When they do not fit on one line (a long option, large type, a small phone)
// snooze and more move to their own line under the answers; in a narrow iPad window the answers stack too.
import SwiftUI
import UIKit

/// What a card's buttons do; the list builds one per request.
struct CardHandlers {
  /// The text and the `via` of an answer given by a button.
  var answer: (String, String) -> Void
  var choose: () -> Void
  var voice: () -> Void
  var open: () -> Void
  /// A proposal's page with the Other… box open.
  var other: () -> Void
  var snooze: (Date) -> Void
  var dismiss: () -> Void
  /// Send now, on a request whose answer is not sent yet: the outbox tried again.
  var send: () -> Void = {}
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
  /// The icon buttons' touch target grows with the text.
  @ScaledMetric(relativeTo: .body) private var target: CGFloat = 44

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

  /// On an iPad the window can be narrower than any iPhone (320 points beside another app): there, when the answers
  /// do not fit side by side whole, each takes its own line, rather than the main one being cut ("Use recomme…").
  /// The iPhone keeps its two layouts, the last one cutting a long label.
  private var stacksAnswersWhenCut: Bool { UIDevice.current.userInterfaceIdiom == .pad }

  @ViewBuilder private var fitting: some View {
    if stacksAnswersWhenCut {
      ViewThatFits(in: .horizontal) {
        oneLine
        answersThenCircles
        answersStacked
      }
    } else {
      ViewThatFits(in: .horizontal) {
        oneLine
        answersThenCircles
      }
    }
  }

  private var oneLine: some View {
    HStack(spacing: 8) {
      answers
      Spacer(minLength: 4)
      circles
    }
  }

  private var answersThenCircles: some View {
    VStack(alignment: .leading, spacing: 0) {
      HStack(spacing: 8) { answers }
      circlesLine
    }
  }

  /// Each answer on its own line, under the other; snooze and more under them.
  private var answersStacked: some View {
    VStack(alignment: .leading, spacing: 4) {
      answers
      circlesLine
    }
  }

  private var circlesLine: some View {
    HStack(spacing: 0) {
      Spacer(minLength: 0)
      circles
    }
  }

  @ViewBuilder private var answers: some View {
    let actions = CardActions.of(ask)
    switch actions.main {
    case .approve:
      mainButton("Approve", id: "approve") { handlers.answer("approve", "in-app") }
    case .recommended(let label, let option):
      let spoken = "\(CardActions.useRecommended): \(label)"
      mainButton(CardActions.useRecommended, id: "recommended", spoken: spoken) {
        handlers.answer(label, ChoiceVia.inApp(option))
      }
    case .choose:
      mainButton("Choose…", id: "choose", action: handlers.choose)
    case .atMac:
      atMacNote
    case .notice:
      NoticeNote(askId: ask.askId)
    case .review:
      mainButton(CardActions.reviewLabel, id: "review", action: handlers.open)
    case .unsent:
      unsentNote
      // "Sending…" and waiting while a Send now runs, so a second tap starts nothing.
      secondButton(
        ask.unsentTry == .sending ? AnswerUnsent.sending : AnswerUnsent.sendNow, id: "send-now",
        action: handlers.send
      )
      .disabled(ask.unsentTry == .sending)
    }
    switch actions.second {
    case .deny: secondButton(CardActions.denyLabel(ask), id: "deny") { handlers.answer("deny", "in-app") }
    case .choose: secondButton("Choose…", id: "choose", action: handlers.choose)
    case nil: EmptyView()
    }
    if CardActions.offersOther(ask) {
      secondButton(CardActions.otherLabel, id: "other", action: handlers.other)
    }
  }

  /// In place of the answers on a request only the Mac can answer: a note, never a button.
  private var atMacNote: some View {
    // Amber, as everything that needs you: the request waits on you, only at the Mac.
    Label {
      Text(CardActions.atMacLabel).foregroundStyle(Palette.amberText)
    } icon: {
      Image(systemName: "desktopcomputer").foregroundStyle(Palette.amber)
    }
    .font(.subheadline.weight(.semibold))
    .frame(minHeight: 44, alignment: .leading)
    .accessibilityElement(children: .ignore)
    .accessibilityLabel(CardActions.atMacLabel)
    .accessibilityIdentifier("at-mac-\(ask.askId)")
  }

  /// In place of the answers on a request this phone answered whose answer is not sent yet: a note, and Send now
  /// beside it. Amber, as the at-the-Mac note: the request still needs something of you, the phone getting through.
  private var unsentNote: some View {
    Label {
      // One line beside Send now: where both and the circles do not fit, the circles go under them (the row's
      // ViewThatFits), rather than "Not sent yet" breaking in two. At the accessibility sizes the row stacks, and
      // it may wrap.
      Text(AnswerUnsent.label).foregroundStyle(Palette.amberText)
        .fixedSize(horizontal: !stacked, vertical: false)
    } icon: {
      Image(systemName: "icloud.slash").foregroundStyle(Palette.amber)
    }
    .font(.subheadline.weight(.semibold))
    .frame(minHeight: 44, alignment: .leading)
    .accessibilityElement(children: .ignore)
    .accessibilityLabel(AnswerUnsent.label)
    .accessibilityIdentifier("unsent-\(ask.askId)")
  }

  /// A long label is cut with "…" on one line, or wraps over the full width when stacked; the full text is
  /// also on the request's page.
  private func mainButton(
    _ title: String, id: String, spoken: String? = nil, action: @escaping () -> Void
  ) -> some View {
    Button(action: action) {
      Text(title).font(BosunType.button).lineLimit(stacked ? nil : 1)
        .truncationMode(.tail)
        .layoutAudit("\(id)-\(ask.askId)", stacked ? .title : .control, text: title, font: BosunType.button)
        .multilineTextAlignment(.center)
        .fixedSize(horizontal: false, vertical: stacked)
        .frame(maxWidth: stacked ? .infinity : nil)
        .foregroundStyle(Palette.onAction)
        .padding(.horizontal, stacked ? 24 : 20).padding(.vertical, stacked ? 16 : 0)
        // On one line the pill is 40 points tall. Stacked, its height is the wrapped words' own: a minimum frame
        // there left the background at one line's height while the words ran out of it (seen at AX5).
        .frame(minHeight: stacked ? nil : 40)
        .background(mainShape.fill(Palette.action))
        .frame(minHeight: 44)
        .contentShape(Rectangle())
    }
    .buttonStyle(.plain)
    // Stacked, the button keeps the wrapped words' height whatever the list proposes: squeezed, a frame centres
    // its taller content and spills it over the rows above and below.
    .fixedSize(horizontal: false, vertical: stacked)
    .accessibilityLabel(spoken ?? title)
    .accessibilityIdentifier("\(id)-\(ask.askId)")
  }

  /// A capsule on one line; once the label wraps, a capsule's radius would cut into the words, so the
  /// stacked button is a rounded rectangle.
  private var mainShape: AnyShape {
    stacked ? AnyShape(RoundedRectangle(cornerRadius: 28, style: .continuous)) : AnyShape(Capsule())
  }

  private func secondButton(_ title: String, id: String, action: @escaping () -> Void) -> some View {
    Button(action: action) {
      Text(title).font(BosunType.button)
        .oneLineControl("\(id)-\(ask.askId)", text: title, font: BosunType.button)
        .foregroundStyle(Palette.ink)
        .padding(.horizontal, 16)
        .frame(minHeight: 40)
        .background(Capsule().fill(Palette.fill))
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
      icon("clock")
    }
    .buttonStyle(.plain)
    .menuIndicator(.hidden)
    .accessibilityLabel("Snooze")
    .accessibilityIdentifier("snooze-\(ask.askId)")
    Menu {
      Button("Open", action: handlers.open)
      if ask.takesAnswer { Button("Answer by voice", action: handlers.voice) }
      Menu("Snooze") { SnoozeMenuItems(ask: ask, onSnooze: handlers.snooze) }
      Button("Dismiss", role: .destructive, action: handlers.dismiss)
    } label: {
      icon("ellipsis")
    }
    .buttonStyle(.plain)
    .menuIndicator(.hidden)
    .accessibilityLabel("More")
    .accessibilityIdentifier("more-\(ask.askId)")
  }

  /// A bare icon in the 44-point touch target; it grows with the text.
  private func icon(_ symbol: String) -> some View {
    Image(systemName: symbol)
      .font(.body.weight(.medium))
      .foregroundStyle(Palette.muted)
      .frame(width: target, height: target)
      .contentShape(Rectangle())
  }
}
