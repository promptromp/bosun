// bosun's colours, light and dark (docs/design/apps-look.md): warm neutrals and navy ink, with one meaning per
// colour: amber only where something waits on you, teal only for what is working, navy for actions (buttons,
// links, the selected tab). The app and the Lock Screen card both compile this folder.
import SwiftUI
import UIKit

enum Palette {
  /// The screen.
  static let ground = pair(light: 0xF6F5F1, dark: 0x0D1720)
  /// Filled controls (Deny, a text field) and grouped form sections.
  static let fill = pair(light: 0xECE9E2, dark: 0x23313D)
  /// A form's grouped rows and a list's sections: white on the warm ground, a step above it in dark mode.
  static let section = pair(light: 0xFFFFFF, dark: 0x162330)
  /// Thin dividers between rows.
  static let line = pair(light: 0xE4E0D6, dark: 0x1F2D39)
  /// Titles and headings.
  static let ink = pair(light: 0x132A3E, dark: 0xE6EDF2)
  /// Body text under a title.
  static let inkSoft = pair(light: 0x34495C, dark: 0xB9C6D1)
  /// The who line, times, quiet icons.
  static let muted = pair(light: 0x56677A, dark: 0x93A4B3)
  /// Working: the Working heading's chip, a working pill.
  static let teal = pair(light: 0x0B7A72, dark: 0x3CC2B4)
  /// Text on teal.
  static let onTeal = pair(light: 0xFFFFFF, dark: 0x052220)
  /// Teal as text: a working pill's words, the Working count.
  static let tealText = pair(light: 0x0B7A72, dark: 0x5FD1C4)
  /// A soft teal ground: a working pill, the Working count's chip.
  static let tealSoft = pair(light: 0xE1F3F1, dark: 0x0F302E)
  /// A switch that is on: teal, as something running. The navy action's dark-mode value is near white, which
  /// would hide the switch's white knob.
  static let switchOn = teal
  /// An action: a primary button's ground, a link, the selected tab. Navy, so that teal means only working.
  static let action = ink
  /// Text on an action's ground.
  static let onAction = pair(light: 0xFFFFFF, dark: 0x0D1720)
  /// Something waits on you: the rail along a request, the at-the-Mac note's icon, a badge.
  static let amber = pair(light: 0xE6A020, dark: 0xF0B54A)
  /// Amber as text.
  static let amberText = pair(light: 0x8A5300, dark: 0xF4C35E)
  /// A soft amber ground: the "waits on you" pill.
  static let amberSoft = pair(light: 0xFDF1D8, dark: 0x3A2A0E)
  /// What failed, or what deletes, forgets or stops.
  static let problem = pair(light: 0xB42318, dark: 0xF97066)
  /// The ground of a destructive swipe action, whose white words the system draws: a red they read on in both modes
  /// (the app's tint, navy in light, is near-white in dark, which left Dismiss white on white).
  static let destructiveFill = pair(light: 0xB42318, dark: 0xD92D20)

  /// The Lock Screen card is navy in light and dark alike, so its colours are fixed, never pairs.
  enum Card {
    static let ground = fixed(0x0E1B26)
    static let teal = fixed(0x3CC2B4)
    static let onTeal = fixed(0x052220)
    static let amber = fixed(0xF0B54A)
    static let amberText = fixed(0xF6C867)
    /// Text on amber (a badge).
    static let onAmber = fixed(0x3D2600)
    static let secondary = fixed(0xA9B8C4)
    /// Deny and Next: a translucent white pill.
    static let quiet = Color.white.opacity(0.16)
  }

  /// A colour that follows the appearance: `light` or `dark` as 0xRRGGBB.
  private static func pair(light: UInt32, dark: UInt32) -> Color {
    Color(
      UIColor { traits in
        UIColor(hex: traits.userInterfaceStyle == .dark ? dark : light)
      })
  }

  fileprivate static func fixed(_ hex: UInt32) -> Color { Color(UIColor(hex: hex)) }
}

extension UIColor {
  fileprivate convenience init(hex: UInt32) {
    self.init(
      red: CGFloat((hex >> 16) & 0xFF) / 255, green: CGFloat((hex >> 8) & 0xFF) / 255,
      blue: CGFloat(hex & 0xFF) / 255, alpha: 1)
  }
}
