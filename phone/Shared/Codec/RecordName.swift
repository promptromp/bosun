// Which strings can name an iCloud record. `CKRecord.ID(recordName:)` raises an uncaught exception for an empty
// name or one over 255 characters, and CloudKit's header says a name is ASCII and never starts with "_". The relay
// checks every name it builds from bosun's ids with this before it makes an id, and fails closed.
import Foundation

enum RecordName {
  static let maxBytes = 255

  /// Non-empty, printable ASCII with no spaces, at most 255 bytes, not starting with "_".
  static func valid(_ name: String) -> Bool {
    guard !name.isEmpty, name.utf8.count <= maxBytes, !name.hasPrefix("_") else { return false }
    return name.unicodeScalars.allSatisfy { (0x21...0x7e).contains($0.value) }
  }

  /// A Mac's id: valid itself, and as its Mac record's name (`mac-<id>`).
  static func validMac(_ deployment: String) -> Bool {
    valid(deployment) && valid(MacRecord.recordName(deployment))
  }
}
