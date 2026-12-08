// The chat composer's rules, pure (docs/design/phone-composer.md): when Send is on, when the count shows, and how many
// lines the field grows to. The view (`ChatComposer`) only draws what these say.
import Foundation

enum ComposerRules {
  /// The count shows from this share of the limit on, so a short message carries no number.
  static let countFrom = 0.8

  /// Send is on with words, nothing refused, and nothing already on its way.
  static func canSend(text: String, refusal: String?, busy: Bool) -> Bool {
    let blank = text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    return !busy && refusal == nil && !blank
  }

  /// "1,650 / 2,000" once the text nears the limit; nothing before.
  static func count(_ length: Int, limit: Int) -> String? {
    guard limit > 0, Double(length) >= Double(limit) * countFrom else { return nil }
    return "\(length.formatted()) / \(limit.formatted())"
  }

  /// The lines the field grows to before it scrolls: eight; four at the accessibility sizes; two from the third of
  /// them, where a line of body text is about 50 points and four filled an iPhone SE's screen with the keyboard up.
  static func lines(accessibility: Bool, largest: Bool) -> Int {
    largest ? 2 : accessibility ? 4 : 8
  }
}
