// The Login Items switch of the relay's launchd job, as `status --json` reports it in `loginItem`. The relay reads
// it with ServiceManagement's `SMAppService.statusForLegacyPlist(at:)`, which the codec never imports (it builds
// for iOS too); this is the pure part: which plist the job's label names, and the word for each answer.
import Foundation

enum LoginItem {
  /// ServiceManagement's answer, without the framework.
  enum State: Equatable, Sendable {
    case enabled, requiresApproval, notRegistered, notFound
  }

  /// The word `loginItem` holds, which `bosun phone relay status` shows as it is.
  static func word(_ state: State) -> String {
    switch state {
    case .enabled: "on"
    case .requiresApproval: "off"
    case .notRegistered: "not registered"
    case .notFound: "not found"
    }
  }

  /// The job's plist, `~/Library/LaunchAgents/<label>.plist`, as bosun writes it; nil for a label that isn't one
  /// (empty, `.` or `..`, or anything but letters, digits, `.`, `_` and `-`), so it never names another path.
  static func plist(label: String, home: URL) -> URL? {
    guard isLabel(label) else { return nil }
    return home.appendingPathComponent("Library/LaunchAgents", isDirectory: true)
      .appendingPathComponent("\(label).plist")
  }

  static func isLabel(_ label: String) -> Bool {
    guard !label.isEmpty, label.count <= 255, label != ".", label != ".." else { return false }
    return label.unicodeScalars.allSatisfy { scalar in
      scalar.isASCII && (CharacterSet.alphanumerics.contains(scalar) || "._-".unicodeScalars.contains(scalar))
    }
  }
}
