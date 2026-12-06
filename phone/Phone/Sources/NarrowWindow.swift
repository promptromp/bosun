import SwiftUI

/// DEBUG builds only: `-bosunWidth <points>` lays the app out in a column that wide, at compact width, as a narrow
/// Split View or Stage Manager window on an iPad would. The UI tests' stand-in for one: the Simulator cannot resize
/// a window. In a release build it changes nothing.
enum NarrowWindow {
  static var width: CGFloat? {
    #if DEBUG
      let args = ProcessInfo.processInfo.arguments
      guard let index = args.firstIndex(of: "-bosunWidth"), index + 1 < args.count,
        let points = Double(args[index + 1]), points > 0
      else { return nil }
      return CGFloat(points)
    #else
      return nil
    #endif
  }
}

extension View {
  /// The app at `NarrowWindow.width`, centred, or as it is.
  @ViewBuilder func narrowWindowForTests() -> some View {
    if let width = NarrowWindow.width {
      frame(width: width).environment(\.horizontalSizeClass, .compact).frame(maxWidth: .infinity)
    } else {
      self
    }
  }
}
