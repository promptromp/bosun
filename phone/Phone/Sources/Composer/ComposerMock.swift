// The composer's mocks while the owner chooses its look (task:2026-12-08/kpgg7q): DEBUG launch settings that put
// `ChatComposer` into the item thread and the compose sheet in place of today's reply box and editor. Without
// `-bosunComposer` nothing changes. Values with spaces come in the environment: the UI tests' launch escapes them in
// an argument.
import SwiftUI

enum ComposerMock {
  /// `-bosunComposer <card|row>`: the look both hosts use.
  static var look: ComposerLook? {
    guard AppMode.demo, let index = arguments.firstIndex(of: "-bosunComposer"), index + 1 < arguments.count
    else {
      return nil
    }
    return ComposerLook(rawValue: arguments[index + 1])
  }

  /// `BOSUN_COMPOSER_TEXT`: the text the composer starts with (several lines, the line cap).
  static var text: String { ProcessInfo.processInfo.environment["BOSUN_COMPOSER_TEXT"] ?? "" }

  /// `BOSUN_COMPOSER_PHOTOS`: how many demo photos wait in it.
  static var photos: [ComposerAttachment] {
    let count = Int(ProcessInfo.processInfo.environment["BOSUN_COMPOSER_PHOTOS"] ?? "") ?? 0
    return (0..<count).map(demoPhoto)
  }

  /// `-bosunComposerListening`: the mic shows as listening.
  static var listening: Bool { arguments.contains("-bosunComposerListening") }

  /// A made-up photo: a gradient with a symbol, never a real picture.
  static func demoPhoto(_ index: Int) -> ComposerAttachment {
    let hues: [(UIColor, UIColor)] = [
      (
        UIColor(red: 0.04, green: 0.48, blue: 0.45, alpha: 1),
        UIColor(red: 0.08, green: 0.16, blue: 0.24, alpha: 1)
      ),
      (
        UIColor(red: 0.90, green: 0.63, blue: 0.13, alpha: 1),
        UIColor(red: 0.54, green: 0.33, blue: 0.0, alpha: 1)
      ),
      (
        UIColor(red: 0.35, green: 0.45, blue: 0.60, alpha: 1),
        UIColor(red: 0.07, green: 0.16, blue: 0.24, alpha: 1)
      ),
    ]
    let (top, bottom) = hues[index % hues.count]
    let image = UIGraphicsImageRenderer(size: CGSize(width: 160, height: 160)).image { context in
      let colors = [top.cgColor, bottom.cgColor] as CFArray
      if let gradient = CGGradient(colorsSpace: nil, colors: colors, locations: nil) {
        context.cgContext.drawLinearGradient(
          gradient, start: .zero, end: CGPoint(x: 160, y: 160), options: [])
      }
      let symbol = UIImage(systemName: index % 2 == 0 ? "photo" : "doc.text.image")?
        .withTintColor(.white.withAlphaComponent(0.85), renderingMode: .alwaysOriginal)
      symbol?.draw(in: CGRect(x: 52, y: 56, width: 56, height: 48))
    }
    return ComposerAttachment(id: "demo-photo-\(index)", image: image)
  }

  private static var arguments: [String] { ProcessInfo.processInfo.arguments }
}
