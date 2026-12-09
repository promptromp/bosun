// The compose button (docs/phone-app.md, "Compose"): a circle floating in the bottom trailing corner of Waiting,
// History and Macs, above the tab bar (on an iPad's wide window, whose tabs are at the top, above the home indicator),
// never one of the tabs. It shows only while some Mac takes compose. It is each tab root's bottom safe-area inset, so a
// list scrolls its last row clear of it, and a page pushed over the root (an item's page with its reply box) has none.
// It goes while the list scrolls toward its end, and comes back when the scrolling stops or turns back
// (`CircleOnScroll`).
import SwiftUI

enum ComposeButton {
  static let symbol = "pencil"
  static let label = "Compose"
  static let identifier = "compose-open"
  /// The circle's side at the default text size (Material's 56); it grows with Dynamic Type up to `maxSide`.
  static let side: CGFloat = 56
  static let maxSide: CGFloat = 72
  /// From the screen's trailing edge, and from the tab bar or the home indicator below it.
  static let margin: CGFloat = 16
}

/// The circle: a pencil on the primary action's ground (navy, near-white in dark mode: docs/design/apps-look.md).
struct ComposeFloatingButton: View {
  @EnvironmentObject var compose: ComposeModel
  @ScaledMetric(relativeTo: .title2) private var scaledSide: CGFloat = ComposeButton.side

  private var side: CGFloat { min(scaledSide, ComposeButton.maxSide) }

  var body: some View {
    Button {
      compose.draft = ComposeDraft()
    } label: {
      Image(systemName: ComposeButton.symbol)
        .font(.system(size: (side * 0.4).rounded(), weight: .semibold))
        .foregroundStyle(Palette.onAction)
        .frame(width: side, height: side)
        .contentShape(Circle())
    }
    .buttonStyle(ComposeCircleStyle())
    .accessibilityLabel(ComposeButton.label)
    .accessibilityIdentifier(ComposeButton.identifier)
  }
}

/// The circle's ground and its lift, a shadow under it: iOS 26's glass tinted with the action colour, which answers a
/// press as the system's glass buttons do; before iOS 26 a plain circle of it that shrinks a little while pressed.
private struct ComposeCircleStyle: ButtonStyle {
  func makeBody(configuration: Configuration) -> some View {
    lifted(ground(configuration))
  }

  @ViewBuilder private func ground(_ configuration: Configuration) -> some View {
    if #available(iOS 26, *) {
      configuration.label.glassEffect(.regular.tint(Palette.action).interactive(), in: .circle)
    } else {
      configuration.label
        .background(Circle().fill(Palette.action))
        .scaleEffect(configuration.isPressed ? 0.94 : 1)
        .animation(.snappy(duration: 0.15), value: configuration.isPressed)
    }
  }

  private func lifted(_ circle: some View) -> some View {
    circle
      .shadow(color: .black.opacity(0.18), radius: 3, y: 1)
      .shadow(color: .black.opacity(0.16), radius: 12, y: 6)
  }
}

private struct ComposeButtonInset: ViewModifier {
  @EnvironmentObject var model: PhoneModel
  @Environment(\.accessibilityReduceMotion) private var reduceMotion
  @State private var shown = true
  @State private var moving = false
  /// How often it went away (demo mode only, as its accessibility value): the UI tests' proof that it hid mid-scroll.
  @State private var hides = 0

  func body(content: Content) -> some View {
    content
      .onScrollPhaseChange { _, phase in
        moving = phase.isScrolling
        show(CircleOnScroll.shown(shown, moving: moving, delta: 0))
      }
      .onScrollGeometryChange(
        for: Double.self,
        of: { geometry in
          let top = -Double(geometry.contentInsets.top)
          let end = geometry.contentSize.height + geometry.contentInsets.bottom
          let bottom = Double(end - geometry.containerSize.height)
          return CircleOnScroll.offset(Double(geometry.contentOffset.y), top: top, bottom: bottom)
        },
        action: { old, new in show(CircleOnScroll.shown(shown, moving: moving, delta: new - old)) }
      )
      // The inset stays while the circle is away, so the list's end does not jump as it goes and comes back.
      .safeAreaInset(edge: .bottom, alignment: .trailing, spacing: 0) {
        if !FromYou.targets(model.macs).isEmpty {
          ComposeFloatingButton()
            .opacity(shown ? 1 : 0)
            .offset(y: shown || reduceMotion ? 0 : ComposeButton.margin * 2)
            .allowsHitTesting(shown)
            .accessibilityHidden(!shown)
            .accessibilityValue(AppMode.demo ? "hid \(hides)" : "")
            .animation(.snappy(duration: 0.2), value: shown)
            .padding(.trailing, ComposeButton.margin)
            .padding(.bottom, ComposeButton.margin)
        }
      }
  }

  private func show(_ next: Bool) {
    guard next != shown else { return }
    if !next { hides += 1 }
    shown = next
  }
}

extension View {
  /// The compose circle over a tab's root screen, while some Mac takes compose.
  func composeButton() -> some View { modifier(ComposeButtonInset()) }
}
