// Waiting's tab icon with its count drawn in, for the iPad's full-width bar at the top: iPadOS draws that bar's badge
// in the system's red whatever the tab bar appearance, or the item's own `badgeColor`, says, and amber means something
// waits on you. The tray in ink with an amber disc and the count in its top trailing corner, as an original-colour
// image (the bar would otherwise tint it all one colour).
import SwiftUI
import UIKit

enum WaitingTabIcon {
  /// The symbol the tests find the tab by, as the system's own image carries it (`UITests/TabItems.swift`).
  static let identifier = "tray"

  /// The tray (filled when `selected`, as the bar draws a selected tab) with `count` on an amber disc, for `traits`
  /// (light or dark); nil for no count.
  static func image(count: Int, selected: Bool, traits: UITraitCollection) -> UIImage? {
    guard count > 0 else { return nil }
    let ink = UIColor(Palette.ink).resolvedColor(with: traits)
    let symbolConfig = UIImage.SymbolConfiguration(pointSize: 17, weight: .regular)
    guard
      let tray = UIImage(systemName: selected ? "tray.fill" : "tray", withConfiguration: symbolConfig)?
        .withTintColor(ink, renderingMode: .alwaysOriginal)
    else { return nil }
    let attributes: [NSAttributedString.Key: Any] = [
      .font: UIFont.systemFont(ofSize: 9.5, weight: .bold), .foregroundColor: UIColor(Palette.Card.onAmber),
    ]
    let label = NSAttributedString(string: count > 99 ? "99+" : "\(count)", attributes: attributes)
    let image = draw(tray: tray, label: label, traits: traits)
    image.accessibilityIdentifier = identifier
    return image
  }

  /// The bar fits a tab's image into a square of its icon size, so the canvas is a square the tray's size (wider only
  /// for a count that would not fit), the tray along its bottom, and the disc in the top trailing corner over the
  /// tray's corner, with a clear gap around it.
  private static func draw(tray: UIImage, label: NSAttributedString, traits: UITraitCollection) -> UIImage {
    let amber = UIColor(Palette.amber).resolvedColor(with: traits)
    let textSize = label.size()
    let disc = CGSize(width: max(13, textSize.width + 5), height: 13)
    let side = max(tray.size.width, tray.size.height)
    let size = CGSize(width: max(side, disc.width * 2), height: side)
    let format = UIGraphicsImageRendererFormat(for: traits)
    let image = UIGraphicsImageRenderer(size: size, format: format).image { context in
      tray.draw(at: CGPoint(x: (size.width - tray.size.width) / 2, y: side - tray.size.height))
      let discRect = CGRect(origin: CGPoint(x: size.width - disc.width, y: 0), size: disc)
      context.cgContext.setBlendMode(.clear)
      let gap = discRect.insetBy(dx: -1.5, dy: -1.5)
      UIBezierPath(roundedRect: gap, cornerRadius: gap.height / 2).fill()
      context.cgContext.setBlendMode(.normal)
      amber.setFill()
      UIBezierPath(roundedRect: discRect, cornerRadius: disc.height / 2).fill()
      label.draw(at: CGPoint(x: discRect.midX - textSize.width / 2, y: discRect.midY - textSize.height / 2))
    }
    return image.withRenderingMode(.alwaysOriginal)
  }
}
