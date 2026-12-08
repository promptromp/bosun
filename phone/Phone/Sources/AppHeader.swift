// The header on Waiting, History and Macs (docs/design/apps-look.md): the knot in its colours and the wordmark
// at the navigation bar's leading edge, and a gear at its trailing edge that opens Settings as a sheet. Below it each
// screen keeps the system's large title, which still collapses on scroll. (Compose is a circle at the bottom,
// `ComposeFloatingButton`, never in the header.)
import SwiftUI

struct AppHeader: ViewModifier {
  func body(content: Content) -> some View {
    content.toolbar {
      if #available(iOS 26, *) {
        ToolbarItem(placement: .topBarLeading) { HeaderMark() }
          .sharedBackgroundVisibility(.hidden)
      } else {
        ToolbarItem(placement: .topBarLeading) { HeaderMark() }
      }
      ToolbarItem(placement: .topBarTrailing) {
        Button {
          AppRouter.shared.settingsShown = true
        } label: {
          Image(systemName: "gearshape").foregroundStyle(Palette.ink)
        }
        .accessibilityLabel("Settings")
        .accessibilityIdentifier("open-settings")
      }
    }
  }
}

/// The knot and "bosun", read as one: "bosun".
struct HeaderMark: View {
  @ScaledMetric(relativeTo: .title2) private var side: CGFloat = 30

  var body: some View {
    HStack(spacing: 8) {
      Image("KnotMark").resizable().frame(width: side, height: side)
      Text(verbatim: "bosun").font(BosunType.wordmark).foregroundStyle(Palette.ink)
    }
    .fixedSize()
    .accessibilityElement(children: .ignore)
    .accessibilityLabel(Text(verbatim: "bosun"))
    .accessibilityAddTraits(.isHeader)
  }
}

extension View {
  /// The app's header: the knot and wordmark, and the Settings gear.
  func appHeader() -> some View { modifier(AppHeader()) }
}
