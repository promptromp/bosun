// Every scrolling screen but Waiting: bosun's ground behind it in place of the system's (black in dark mode), and
// its grouped rows on `Palette.section`, so History, Macs, Settings, a request's page and the sheets have Waiting's
// tinted ground (docs/design/apps-look.md). Waiting's list draws open rows on the ground and does not use these.
import SwiftUI

/// A `Form` on bosun's ground.
struct BosunForm<Content: View>: View {
  @ViewBuilder let content: Content

  var body: some View {
    Form { Group { content }.listRowBackground(Palette.section) }.bosunGround().toggleStyle(BosunSwitch())
  }
}

/// A `List` on bosun's ground.
struct BosunList<Content: View>: View {
  @ViewBuilder let content: Content

  var body: some View {
    List { Group { content }.listRowBackground(Palette.section) }.bosunGround().toggleStyle(BosunSwitch())
  }
}

/// The system switch with its on track in `Palette.switchOn`: the screen's tint, navy, is near white in dark mode.
struct BosunSwitch: ToggleStyle {
  func makeBody(configuration: Configuration) -> some View {
    Toggle(configuration).toggleStyle(.switch).tint(Palette.switchOn)
  }
}

extension View {
  /// bosun's ground behind a scrolling container, in place of its own background.
  func bosunGround() -> some View {
    scrollContentBackground(.hidden).background(Palette.ground)
  }
}
