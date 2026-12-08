// The chat composer's rules, pure (docs/design/phone-composer.md): when Send is on, when the count shows, and the look
// a mock asks for. The view (`ChatComposer`) only draws what these say.
import Foundation

enum ComposerLook: String, CaseIterable, Sendable {
  /// A card: the field across the width, its tools on a row under the text (+ on the left, mic and Send on the right).
  case card
  /// One row: + outside the field on the left, the mic inside the field's trailing end, Send outside on the right.
  case row
}

enum ComposerRules {
  /// The count shows from this share of the limit on, so a short message carries no number.
  static let countFrom = 0.8

  /// Send is on with words or a photo, nothing refused, and nothing already on its way.
  static func canSend(text: String, attachments: Int, refusal: String?, busy: Bool) -> Bool {
    let blank = text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    return !busy && refusal == nil && (!blank || attachments > 0)
  }

  /// "1,650 / 2,000" once the text nears the limit; nothing before.
  static func count(_ length: Int, limit: Int) -> String? {
    guard limit > 0, Double(length) >= Double(limit) * countFrom else { return nil }
    return "\(length.formatted()) / \(limit.formatted())"
  }
}
