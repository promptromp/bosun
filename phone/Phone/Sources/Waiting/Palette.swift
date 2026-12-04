// bosun's palette, the console's tokens (console/app.css) as one set of named colours, light and dark.
import SwiftUI
import UIKit

enum Palette {
  /// The screen.
  static let bg = pair(light: 0xF5F6F8, dark: 0x0E1014)
  /// Cards.
  static let surface = pair(light: 0xFFFFFF, dark: 0x161920)
  /// The "what happens" box and the round buttons.
  static let surface2 = pair(light: 0xF0F2F5, dark: 0x1D2129)
  /// Separators.
  static let line = pair(light: 0xE1E4E9, dark: 0x2A2F3A)
  /// Titles and headings.
  static let ink = pair(light: 0x1A1D23, dark: 0xE7E9EE)
  /// The who line.
  static let muted = pair(light: 0x565E6B, dark: 0xA0A8B6)
  /// The main button, links, the working pill.
  static let accent = pair(light: 0x2F55CC, dark: 0x85A6FF)
  /// Text on the main button.
  static let accentText = pair(light: 0xFFFFFF, dark: 0x0E1014)
  /// A count's pill ground.
  static let accentSoft = pair(light: 0xE9EEFC, dark: 0x1C2640)
  /// A card's leading edge.
  static let needsLine = pair(light: 0xF0C27E, dark: 0x6B4A17)
  /// The "waits on you" pill.
  static let needsBg = pair(light: 0xFFF2DF, dark: 0x33240D)
  static let needsFg = pair(light: 0x8A4500, dark: 0xFFC773)

  /// A colour that follows the appearance: `light` or `dark` as 0xRRGGBB.
  private static func pair(light: UInt32, dark: UInt32) -> Color {
    Color(
      UIColor { traits in
        UIColor(hex: traits.userInterfaceStyle == .dark ? dark : light)
      })
  }
}

extension UIColor {
  fileprivate convenience init(hex: UInt32) {
    self.init(
      red: CGFloat((hex >> 16) & 0xFF) / 255, green: CGFloat((hex >> 8) & 0xFF) / 255,
      blue: CGFloat(hex & 0xFF) / 255, alpha: 1)
  }
}

extension View {
  /// The console's soft shadow (`0 1px 2px rgba(16,24,40,.05), 0 1px 3px rgba(16,24,40,.06)`).
  func softShadow() -> some View {
    let tint = Color(red: 16 / 255, green: 24 / 255, blue: 40 / 255)
    return shadow(color: tint.opacity(0.05), radius: 1, y: 1)
      .shadow(color: tint.opacity(0.06), radius: 1.5, y: 1)
  }
}
