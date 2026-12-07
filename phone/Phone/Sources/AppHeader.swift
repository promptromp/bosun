// The header on Waiting, History and Macs (docs/design/apps-look.md): the knot in its colours and the wordmark
// at the navigation bar's leading edge, a gear at its trailing edge that opens Settings as a sheet, and beside it the
// compose button where the tab bar has no place for it (`ComposePlacement`). Below it each
// screen keeps the system's large title, which still collapses on scroll.
import SwiftUI

struct AppHeader: ViewModifier {
  @EnvironmentObject var model: PhoneModel
  @Environment(\.horizontalSizeClass) private var sizeClass

  func body(content: Content) -> some View {
    content.toolbar {
      if #available(iOS 26, *) {
        ToolbarItem(placement: .topBarLeading) { HeaderMark() }
          .sharedBackgroundVisibility(.hidden)
      } else {
        ToolbarItem(placement: .topBarLeading) { HeaderMark() }
      }
      if ComposePlacement.inToolbar(sizeClass, macs: model.macs) {
        ToolbarItem(placement: .topBarTrailing) { ComposeToolbarButton() }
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
