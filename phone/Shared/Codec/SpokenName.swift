// How a window is named on screen and aloud, and which ask a recipient Siri heard is for.
import Foundation

/// How a window is named on screen and aloud: "<Deployment> <window>", e.g. "Home
/// orchestrator" or "Work api server". No "bosun" (the app's name and icon say that) and
/// no "·" (Siri read "bosun · bosun" as "bosun dot bosun"). The unset deployment
/// (`default`) names the window alone. Conversation ids are unchanged.
enum SpokenName {
  /// A window or deployment id as words: dashes and underscores become spaces.
  static func words(_ id: String) -> String {
    id.replacingOccurrences(of: "-", with: " ").replacingOccurrences(of: "_", with: " ")
      .split(whereSeparator: \.isWhitespace).joined(separator: " ")
  }

  /// The deployment as words, the first letter capitalised: "home" -> "Home".
  static func deployment(_ deploymentName: String) -> String {
    let readable = words(deploymentName)
    return readable.prefix(1).uppercased() + readable.dropFirst()
  }

  static func sender(window: String, deployment deploymentName: String) -> String {
    let windowWords = words(window).isEmpty ? "bosun" : words(window)
    return deploymentName == Deployment.fallback
      ? windowWords : "\(deployment(deploymentName)) \(windowWords)"
  }
}

/// Which ask a Siri message is for, when Siri names a recipient it made from speech
/// ("Send a message using bosun saying option two": recipients=["bosun"], no
/// customIdentifier, no conversation). Build 8 then filed the answer as `conv:none`.
enum RecipientMatch {
  /// Lowercase letters and digits only.
  static func normalize(_ text: String) -> String {
    String(
      text.lowercased().unicodeScalars.filter { CharacterSet.alphanumerics.contains($0) }.map(Character.init))
  }

  /// A spoken name against a window's name, loosely: equal, one a prefix of the other
  /// (Siri heard "Orchestra" for "orchestrator"), or at most two edits apart, for names
  /// of four characters or more.
  static func matches(_ spoken: String, window: String) -> Bool {
    let normalizedSpoken = normalize(spoken)
    let normalizedWindow = normalize(window)
    guard !normalizedSpoken.isEmpty, !normalizedWindow.isEmpty else { return false }
    if normalizedSpoken == normalizedWindow { return true }
    guard min(normalizedSpoken.count, normalizedWindow.count) >= 4 else { return false }
    return normalizedWindow.hasPrefix(normalizedSpoken) || normalizedSpoken.hasPrefix(normalizedWindow)
      || editDistance(normalizedSpoken, normalizedWindow) <= 2
  }

  /// The ask for `names` among `asks`: a window named (the whole name or one of its
  /// words) gives that window's latest ask; "bosun", or nothing that matches, the latest
  /// ask of any window. `how` says which: window:<name>, bosun, latest or none.
  /// Latest is `NewestRequest`'s: past a notice, to the latest that takes an answer and still `waits`.
  static func pick(
    names: [String], asks: [Ask], waits: (Ask) -> Bool = { _ in true }
  ) -> (ask: Ask?, how: String) {
    let latest = NewestRequest.pick(asks, waits: waits)
    var saidBosun = false
    for name in names {
      let words = name.split { !$0.isLetter && !$0.isNumber }.map(String.init)
      for candidate in [name] + words where normalize(candidate) != "bosun" {
        let hits = asks.filter { matches(candidate, window: $0.window) }
        if let best = NewestRequest.pick(hits, waits: waits) { return (best, "window:\(best.window)") }
      }
      if normalize(name) == "bosun" || words.contains(where: { normalize($0) == "bosun" }) {
        saidBosun = true
      }
    }
    guard let latest else { return (nil, "none") }
    return (latest, saidBosun ? "bosun" : "latest")
  }

  /// The request a reply in `latest`'s conversation (its window and Mac) is for: `latest`, but past a notice to the
  /// newest there that takes an answer and still `waits` (`NewestRequest`). bosun's notices and the orchestrator's
  /// proposals share a conversation.
  static func reply(to latest: Ask, known: [Ask], waits: (Ask) -> Bool) -> Ask {
    guard latest.isNotice else { return latest }
    let there = known.filter { $0.window == latest.window && $0.deployment == latest.deployment }
    return NewestRequest.pick(there + [latest], waits: waits) ?? latest
  }

  static func editDistance(_ first: String, _ second: String) -> Int {
    let left = Array(first)
    let right = Array(second)
    var row = Array(0...right.count)
    for leftIndex in 1...max(left.count, 1) where !left.isEmpty {
      var previous = row[0]
      row[0] = leftIndex
      for rightIndex in stride(from: 1, through: right.count, by: 1) {
        let current = row[rightIndex]
        row[rightIndex] = min(
          row[rightIndex] + 1, row[rightIndex - 1] + 1,
          previous + (left[leftIndex - 1] == right[rightIndex - 1] ? 0 : 1))
        previous = current
      }
    }
    return left.isEmpty ? right.count : row[right.count]
  }
}
