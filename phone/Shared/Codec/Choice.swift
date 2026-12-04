// A choice ask's options and its recommendation.
import Foundation

/// A choice ask's options (build 10): 2-6 short labels, and optionally the one bosun's
/// agent recommends (1-based, as people count them: "option 2").
enum Choice {
  static let minOptions = 2
  static let maxOptions = 6
  static let labelLimit = 40

  /// A label as `meta` carries it: no separator, trimmed, at most 40 characters.
  static func clean(_ label: String) -> String {
    String(
      label.replacingOccurrences(of: "|", with: "/").trimmingCharacters(in: .whitespacesAndNewlines)
        .prefix(labelLimit))
  }

  /// The options kept: cleaned, empty ones dropped, at most six; fewer than two is no
  /// choice at all (an approval).
  static func options(_ raw: [String]) -> [String] {
    kept(raw).map(\.label)
  }

  /// The same options, each beside the raw label it was cleaned from, which is what bosun itself takes back.
  static func kept(_ raw: [String]) -> [(raw: String, label: String)] {
    let kept = Array(raw.map { (raw: $0, label: clean($0)) }.filter { !$0.label.isEmpty }.prefix(maxOptions))
    return kept.count >= minOptions ? kept : []
  }

  /// The recommendation, if it names one of `options`.
  static func recommended(_ index: Int?, options: [String]) -> Int? {
    guard let index, options.indices.contains(index - 1) else { return nil }
    return index
  }

  static func label(_ index: Int?, options: [String]) -> String? {
    recommended(index, options: options).map { options[$0 - 1] }
  }

  /// The notification category for a choice ask (nil: not a choice).
  static func category(options: [String], recommended: Int?) -> String? {
    guard !options.isEmpty else { return nil }
    return label(recommended, options: options) == nil
      ? AskCategory.choiceNoRecommendation : AskCategory.choice
  }

  /// The notification's body: the ask's, then "Recommended: <label>" when there is one.
  static func body(_ body: String, options: [String], recommended: Int?) -> String {
    guard let label = label(recommended, options: options) else { return body }
    let line = "Recommended: \(label)"
    return body.isEmpty ? line : "\(body)\n\(line)"
  }
}
