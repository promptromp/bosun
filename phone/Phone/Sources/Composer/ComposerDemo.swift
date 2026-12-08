// The composer in the demo (docs/design/phone-composer.md), for the UI tests and the screenshots: a text it starts
// with and the mic shown as listening. Demo mode only; a real launch starts empty. Values with spaces come in the
// environment: the UI tests' launch escapes them in an argument.
import Foundation

enum ComposerDemo {
  /// `BOSUN_COMPOSER_TEXT`: the text the composer starts with (several lines, the line cap, the count).
  static var text: String {
    guard AppMode.demo else { return "" }
    return ProcessInfo.processInfo.environment["BOSUN_COMPOSER_TEXT"] ?? ""
  }

  /// `-bosunComposerListening`: the mic shows as listening, as dictation cannot run in the Simulator's tests.
  static var listening: Bool {
    AppMode.demo && ProcessInfo.processInfo.arguments.contains("-bosunComposerListening")
  }
}
