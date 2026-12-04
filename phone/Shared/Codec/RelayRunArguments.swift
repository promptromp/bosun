// `BosunRelay run`'s command line, read so that the copy launchd keeps running never exits on it: launchd would
// only start it again every 10 s. An unknown flag is ignored (a newer bosun's plist may pass one this build doesn't
// know), and a known flag without a usable value is a problem the relay reports as `misconfigured`. `status
// --json`, a short command a person or bosun runs, still refuses what it doesn't know.
import Foundation

struct RelayRunArguments: Equatable, Sendable {
  static let known: Set<String> = ["bosun", "state", "deployment", "label"]

  /// The known flags' values; the last of a repeated flag wins.
  var values: [String: String] = [:]
  /// What was ignored, as given ("--future", "stray"), each once and in order.
  var ignored: [String] = []
  /// A known flag without a usable value, by its name: "state" -> "--state needs a value".
  var problems: [String: String] = [:]

  /// `--name value` pairs. A value is the next argument unless it starts with "--"; an unknown flag takes its
  /// value with it, so that the value isn't read as something else.
  static func parse(_ args: [String]) -> RelayRunArguments {
    var parsed = RelayRunArguments()
    var rest = args[...]
    while let token = rest.popFirst() {
      guard token.hasPrefix("--"), token.count > 2 else {
        parsed.ignore(token)
        continue
      }
      let name = String(token.dropFirst(2))
      let value = rest.first.flatMap { $0.hasPrefix("--") ? nil : $0 }
      if value != nil { rest.removeFirst() }
      guard known.contains(name) else {
        parsed.ignore(token)
        continue
      }
      if let value, !value.isEmpty {
        parsed.values[name] = value
        parsed.problems[name] = nil
      } else {
        parsed.problems[name] = "\(token) needs a value"
      }
    }
    return parsed
  }

  /// The first problem by flag name, so that the reason the relay gives is always the same one.
  var firstProblem: String? { problems.keys.min().flatMap { problems[$0] } }

  private mutating func ignore(_ token: String) {
    if !ignored.contains(token) { ignored.append(token) }
  }
}
