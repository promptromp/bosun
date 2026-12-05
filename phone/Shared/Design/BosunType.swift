// bosun's type (docs/design/apps-look.md): Atkinson Hyperlegible Next for titles, Fredoka Bold for the wordmark,
// the system's SF for the rest. Both are variable fonts bundled under Shared/Fonts (SIL Open Font License, its
// text beside each) and registered through UIAppFonts; the weight is set on the font's weight axis, so a face
// never falls back to its regular weight. Every face follows Dynamic Type through its text style.
import CoreText
import SwiftUI
import UIKit

enum BosunType {
  static let titleFamily = "Atkinson Hyperlegible Next"
  static let wordmarkFamily = "Fredoka"

  /// A request's title on Waiting.
  static var rowTitle: Font { font(titleFamily, size: 20, weight: 600, style: .title3) }
  /// "Working", the same size as the screens' large titles ("Waiting"), so the two read as one level.
  static var sectionHeading: Font { font(titleFamily, size: 28, weight: 700, style: .title2) }
  /// "Needs you": a caption over the cards, smaller and lighter than the headings.
  static var captionHeading: Font { font(titleFamily, size: 18, weight: 600, style: .title3) }
  /// The header's "bosun" beside the knot.
  static var wordmark: Font { font(wordmarkFamily, size: 23, weight: 700, style: .title2) }
  /// The answer buttons' labels.
  static let button = Font.callout.weight(.semibold)
  /// The Lock Screen card's title, which stops growing at the size the card's 160 points allow.
  static var cardTitle: Font { font(titleFamily, size: 17, weight: 600, style: .headline, largest: 23) }

  /// The navigation bars' large and inline titles.
  static func applyToNavigationBars() {
    let bar = UINavigationBar.appearance()
    bar.largeTitleTextAttributes = [
      .font: uiFont(titleFamily, size: 28, weight: 700, style: .largeTitle),
      .foregroundColor: UIColor(Palette.ink),
    ]
    bar.titleTextAttributes = [
      .font: uiFont(titleFamily, size: 17, weight: 700, style: .headline),
      .foregroundColor: UIColor(Palette.ink),
    ]
  }

  private static func font(
    _ family: String, size: CGFloat, weight: CGFloat, style: UIFont.TextStyle, largest: CGFloat? = nil
  ) -> Font {
    Font(uiFont(family, size: size, weight: weight, style: style, largest: largest))
  }

  /// The family at `weight` on its 'wght' axis, scaled for the person's text size like `style`.
  private static func uiFont(
    _ family: String, size: CGFloat, weight: CGFloat, style: UIFont.TextStyle, largest: CGFloat? = nil
  ) -> UIFont {
    let wght = 0x7767_6874  // 'wght'
    let descriptor = UIFontDescriptor(fontAttributes: [
      .family: family,
      UIFontDescriptor.AttributeName(rawValue: kCTFontVariationAttribute as String): [wght: weight],
    ])
    let base = UIFont(descriptor: descriptor, size: size)
    let metrics = UIFontMetrics(forTextStyle: style)
    guard let largest else { return metrics.scaledFont(for: base) }
    return metrics.scaledFont(for: base, maximumPointSize: largest)
  }
}
