// The Live Activity card's Lock Screen view and its buttons, compiled into the widget (which shows it
// on the Lock Screen) and the app (whose Diagnostics "Card" page draws it, because ActivityKit does not
// run in the unsigned Simulator build). Not in Shared/Activity: the NSE compiles that and has no
// CardIntents. The one-color knot (KnotGlyph, a template image) is the brand mark, never an SF Symbol.
import AppIntents
import SwiftUI

/// The knot as a small template image: it takes the surrounding foreground color.
struct KnotGlyph: View {
  var body: some View {
    Image("KnotGlyph").renderingMode(.template)
  }
}

/// A caption's label with the knot as its icon.
struct KnotLabel: View {
  let text: String
  init(_ text: String) { self.text = text }

  var body: some View {
    Label {
      Text(text)
    } icon: {
      KnotGlyph()
    }
  }
}

struct LockScreenCard: View {
  let state: CardState

  /// The card's insets on the Lock Screen and in its Diagnostics preview (one value, so the preview is exactly
  /// what the Lock Screen shows). The same above and below, clear of the strip's rounded corners (the owner found
  /// 14 tight at both edges on the device). The Lock Screen cuts a card off at 160 points tall.
  static let insets = EdgeInsets(top: 18, leading: 14, bottom: 18, trailing: 14)

  var body: some View {
    // Spacing 5, not 6: keeps the tallest card (a choice) clear of the 160-point limit.
    VStack(alignment: .leading, spacing: 5) {
      HStack {
        KnotLabel(header).font(.caption).lineLimit(1)
        Spacer()
        RequestTime(state: state)
        PhaseChip(phase: state.state, unsent: state.unsent, elsewhere: state.elsewhere)
      }
      Text(state.title).font(BosunType.cardTitle).lineLimit(1)
      if state.state == .answered {
        Text(CardHandled.answerLine(state)).font(.subheadline).lineLimit(1)
          .accessibilityIdentifier("card-answer")
        CardMoreRow(state: state)
      } else if let label = state.recommendedLabel, state.state == .waiting {
        // The option itself (option A): the button below says only "Use recommended".
        HStack(alignment: .firstTextBaseline, spacing: 5) {
          Image(systemName: "star.fill").imageScale(.small).foregroundStyle(Palette.Card.teal)
          Text(label).lineLimit(1).truncationMode(.tail)
        }
        .font(.subheadline)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Recommended: \(label)")
        .accessibilityIdentifier("card-recommendation")
        if !state.body.isEmpty { Text(state.body).font(.caption).lineLimit(1) }
      } else if !state.body.isEmpty {
        Text(state.body).font(.caption).lineLimit(2)
      }
      if state.state == .waiting { CardButtons(state: state) }
    }
    .foregroundStyle(.white)
    // The card is a fixed-width strip: at the accessibility sizes its buttons and chips collapsed to "...".
    // The largest ordinary size keeps the text large and the layout whole.
    .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
  }

  /// The same name as the notification's title: "Home orchestrator".
  private var header: String {
    guard state.state != .idle else { return "bosun" }
    return SpokenName.sender(window: state.window, deployment: state.deployment)
  }
}

struct CardButtons: View {
  let state: CardState

  var body: some View {
    if state.review {
      // A long command: no answer here; tapping the card opens its page (the widget's link).
      Text(CardActions.reviewLabel).font(.caption.weight(.semibold)).lineLimit(1)
        .accessibilityIdentifier("card-review")
    } else if Notice.isNotice(state.askId) {
      Text(Notice.label).font(.caption.weight(.semibold)).lineLimit(1)
        .accessibilityIdentifier("card-notice")
    } else if state.atMac {
      Text(CardActions.atMacLabel).font(.caption.weight(.semibold)).lineLimit(1)
        .accessibilityIdentifier("card-at-mac")
    } else if state.isChoice {
      choice
    } else {
      approval
    }
  }

  /// A choice ask: "Use recommended" (when there is one) and "Choose…" (opens the app's
  /// option list). No per-option buttons.
  private var choice: some View {
    HStack(spacing: 8) {
      if let label = state.recommendedLabel {
        Button(intent: CardRecommendIntent(askId: state.askId, deployment: state.deployment, label: label)) {
          // The option is on the line above; the button keeps to the same short words, whatever its length.
          Text(CardActions.useRecommended).lineLimit(1)
            .foregroundStyle(Palette.Card.onTeal)
        }
        .tint(Palette.Card.teal)
        .accessibilityLabel("\(CardActions.useRecommended): \(label)")
        .accessibilityIdentifier("card-recommended")
      }
      if let url = CardLink.choose(askId: state.askId) {
        Link(destination: url) { Label("Choose…", systemImage: "list.bullet").foregroundStyle(.white) }
          .font(.caption)
          .fixedSize()
          .tint(Palette.Card.quiet)
      }
    }
    .buttonStyle(.borderedProminent)
    .font(.caption)
  }

  private var approval: some View {
    HStack(spacing: 8) {
      Button(intent: CardApproveIntent(askId: state.askId, deployment: state.deployment)) {
        Label("Approve", systemImage: "checkmark").foregroundStyle(Palette.Card.onTeal)
      }
      .tint(Palette.Card.teal)
      Button(intent: CardDenyIntent(askId: state.askId, deployment: state.deployment)) {
        Label(CardActions.denyLabel(askId: state.askId), systemImage: "xmark").foregroundStyle(.white)
      }
      .tint(Palette.Card.quiet)
      // A proposal takes no spoken answer (bosun records none for it): in Voice's place, Other…, its page in the app
      // with the box open for my own words. A fourth button would not fit: Approve wrapped onto two lines.
      if CardActions.offersOther(askId: state.askId) {
        if let url = CardLink.other(askId: state.askId) {
          Link(destination: url) { Text(CardActions.otherLabel).lineLimit(1).foregroundStyle(.white) }
            .font(.caption)
            .fixedSize()
            .tint(Palette.Card.quiet)
            .accessibilityIdentifier("card-other")
        }
      } else if let url = CardLink.voice(askId: state.askId) {
        // Reject's quiet pill and white words: untinted, the link drew pale words on a pale pill.
        Link(destination: url) { Label("Voice", systemImage: "mic").foregroundStyle(.white) }
          .font(.caption)
          .tint(Palette.Card.quiet)
      }
    }
    .buttonStyle(.borderedProminent)
    .font(.caption)
  }
}

/// The answered card's "3 more waiting" and its Next button (build 48); nothing when no other request waits.
/// Next is trailing on purpose: the waiting card's Approve is the leading button, so a second tap where Approve
/// was lands on no button. Next shows the next request quietly (`CardNextIntent`).
struct CardMoreRow: View {
  let state: CardState

  var body: some View {
    if state.state == .answered, let text = CardText.more(state.more) {
      HStack(spacing: 8) {
        Text(text).font(.caption).lineLimit(1)
        Spacer(minLength: 8)
        Button(intent: CardNextIntent(askId: state.askId)) {
          Label("Next", systemImage: "arrow.right")
        }
        .buttonStyle(.borderedProminent)
        .tint(Palette.Card.quiet)
        .font(.caption)
        .fixedSize()
        .accessibilityLabel("Next")
        .accessibilityIdentifier("card-next")
      }
    }
  }
}

struct PhaseChip: View {
  let phase: CardState.Phase
  /// Answered, the answer not sent yet (`CardState.unsent`): amber, "not sent", since it still needs the phone to
  /// get through.
  var unsent = false
  /// Handled somewhere else (`CardState.elsewhere`): "handled", in the answered colors.
  var elsewhere = false

  var body: some View {
    Text(label)
      .font(.caption2.bold())
      .lineLimit(1)
      .fixedSize()
      .padding(.horizontal, 6).padding(.vertical, 2)
      .foregroundStyle(text)
      .background(ground.opacity(0.22), in: Capsule())
  }

  private var label: String {
    guard phase == .answered else { return phase.rawValue }
    if elsewhere { return "handled" }
    return unsent ? "not sent" : phase.rawValue
  }

  /// Amber while it waits on you, teal once answered, quiet when idle (the card is navy in both appearances).
  private var ground: Color {
    if phase == .answered, unsent { return Palette.Card.amber }
    switch phase {
    case .waiting: return Palette.Card.amber
    case .answered: return Palette.Card.teal
    case .idle: return .white
    }
  }

  private var text: Color {
    if phase == .answered, unsent { return Palette.Card.amberText }
    switch phase {
    case .waiting: return Palette.Card.amberText
    case .answered: return Palette.Card.teal
    case .idle: return Palette.Card.secondary
    }
  }
}

/// Who changed the card last, and when: the witness of which update path landed. Debugging only (Diagnostics).
struct Stamp: View {
  let state: CardState

  var body: some View {
    HStack(spacing: 4) {
      Text("by \(state.updatedBy)")
      Text(state.updatedAt, style: .time)
    }
    .font(.system(size: 9).monospaced())
    .foregroundStyle(.secondary)
  }
}

/// When the request was sent, in the normal font: all the real card says of time. An idle card has none.
struct RequestTime: View {
  let state: CardState

  var body: some View {
    if state.state != .idle {
      Text(state.sentAt, style: .time)
        .font(.caption2)
        .foregroundStyle(.secondary)
        .lineLimit(1)
    }
  }
}
