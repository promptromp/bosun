// The composer in the demo (docs/design/phone-composer.md), for the UI tests and the screenshots: a text it starts
// with and the mic shown as listening. Demo mode only; a real launch starts empty. Values with spaces come in the
// environment: the UI tests' launch escapes them in an argument.
import UIKit

enum ComposerDemo {
  /// `BOSUN_COMPOSER_TEXT`: the text the composer starts with (several lines, the line cap, the count).
  static var text: String {
    guard AppMode.demo else { return "" }
    return ProcessInfo.processInfo.environment["BOSUN_COMPOSER_TEXT"] ?? ""
  }

  /// `-bosunComposerPhotos <n>`: the composer starts with n made-up photos (the Simulator's tests can't pick one).
  static var photos: [Data] {
    guard AppMode.demo, let flag = ProcessInfo.processInfo.arguments.firstIndex(of: "-bosunComposerPhotos"),
      flag + 1 < ProcessInfo.processInfo.arguments.count,
      let count = Int(ProcessInfo.processInfo.arguments[flag + 1])
    else { return [] }
    let colours: [UIColor] = [.systemTeal, .systemOrange, .systemIndigo, .systemGreen]
    return (0..<min(count, PhotoRules.limit)).compactMap { index in
      let size = CGSize(width: 1200, height: 900)
      let image = UIGraphicsImageRenderer(size: size).image { context in
        colours[index % colours.count].setFill()
        context.fill(CGRect(origin: .zero, size: size))
        UIColor.white.withAlphaComponent(0.85).setFill()
        context.fill(CGRect(x: 150, y: 200, width: 900, height: 80))
        context.fill(CGRect(x: 150, y: 360, width: 600, height: 80))
      }
      return image.jpegData(compressionQuality: 0.8)
    }
  }

  /// `-bosunComposerListening`: the mic shows as listening, as dictation cannot run in the Simulator's tests.
  static var listening: Bool {
    AppMode.demo && ProcessInfo.processInfo.arguments.contains("-bosunComposerListening")
  }
}
