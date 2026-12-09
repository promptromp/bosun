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

  /// Why photos in the composer can't go to the Mac picked: its bosun or relay doesn't take them yet. nil without
  /// photos, or when it does.
  static func photosRefusal(count: Int, takesPhotos: Bool) -> String? {
    count > 0 && !takesPhotos ? "This Mac doesn't take photos yet: remove them, or send to another Mac." : nil
  }

  /// The side of a photo's remove button: a third of the thumbnail at most, so that at the largest text size it still
  /// leaves the photo in sight (task:2026-12-08/1amcsr: the scaled glyph covered it), and 22 points at least.
  static func removeSide(thumbnail: Double, scaled: Double) -> Double {
    max(22, min(scaled, thumbnail / 3))
  }

  /// The thumbnails' side: 64 points, growing with the text up to 88.
  static func thumbnailSide(scaled: Double) -> Double { min(max(scaled, 64), 88) }

  /// The args' `photos` for `count` photos: none for none.
  static func photosArg(_ count: Int) -> String? { count > 0 ? String(count) : nil }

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
