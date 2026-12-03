// The quick answer buttons of a Waiting row: small tinted capsules of one height with an icon and a
// short label, and a round mic. A label is one line, cut with "…" at a fixed width; the full text is on
// the request's page. When they do not fit on one line they wrap to a second, never shrink or overflow.
import SwiftUI

struct AnswerButtons: View {
    let ask: Ask
    /// The text and the `via` of an answer given by a capsule.
    let onAnswer: (String, String) -> Void
    let onChoose: () -> Void
    let onVoice: () -> Void
    /// The fixed maximum width grows with the text size, so "Approve" is never cut at an accessibility size.
    @ScaledMetric(relativeTo: .caption) private var maxWidth: CGFloat = 160

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) { content }
            VStack(alignment: .leading, spacing: 4) { content }
        }
    }

    @ViewBuilder private var content: some View {
        if ask.isChoice {
            if let label = ask.recommendedLabel, let n = ask.recommended {
                capsule("★ \(label)", id: "recommended", tint: .blue) { onAnswer(label, ChoiceVia.inApp(n)) }
            }
            capsule("Choose", icon: "list.bullet", id: "choose", tint: .gray, action: onChoose)
        } else {
            capsule("Approve", icon: "checkmark", id: "approve", tint: .green) { onAnswer("approve", "in-app") }
            capsule("Deny", icon: "xmark", id: "deny", tint: .gray) { onAnswer("deny", "in-app") }
        }
        Button(action: onVoice) {
            Image(systemName: "mic.fill")
                .frame(width: 24, height: 24)
        }
        .buttonStyle(.bordered)
        .buttonBorderShape(.circle)
        .controlSize(.small)
        .tint(.gray)
        .frame(minWidth: 44, minHeight: 44)
        .contentShape(Rectangle())
        .accessibilityLabel("Answer by voice")
        .accessibilityIdentifier("voice-\(ask.askId)")
    }

    private func capsule(_ title: String, icon: String? = nil, id: String, tint: Color, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 4) {
                if let icon { Image(systemName: icon) }
                Text(title).lineLimit(1).truncationMode(.tail)
            }
            .frame(maxWidth: maxWidth)
        }
        .buttonStyle(.bordered)
        .buttonBorderShape(.capsule)
        .controlSize(.small)
        .tint(tint)
        .frame(minHeight: 44)
        .fixedSize(horizontal: false, vertical: true)
        .contentShape(Rectangle())
        .accessibilityLabel(title)
        .accessibilityIdentifier("\(id)-\(ask.askId)")
    }
}
