// How the phone names a Mac on screen and aloud: the display name the owner gave it, which the Mac reports in
// its status, and otherwise a guess from its id (the deployment). Records stay keyed by the id.
import Foundation

enum MacTitle {
  static let maxLength = 40

  /// A name as shown: trimmed and at most 40 characters; nil when it is missing or blank.
  static func named(_ raw: String?) -> String? {
    let text = (raw ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    return text.isEmpty ? nil : String(text.prefix(maxLength))
  }

  /// The status's name when it has one, else "This Mac" for the unset deployment, else the id as words.
  static func text(deployment: String, statusName: String?) -> String {
    if let name = named(statusName) { return name }
    return deployment == Deployment.fallback ? "This Mac" : SpokenName.deployment(deployment)
  }

  /// The same, with the status looked up by the cleaned id in the Mac records the phone holds; of several
  /// records for one Mac, the newest report speaks.
  static func text(deployment: String, macs: [MacRecord]) -> String {
    let id = Deployment.clean(deployment)
    let mine = macs.filter { Deployment.clean($0.deployment) == id }
    let newest = mine.max { $0.reportedAt < $1.reportedAt }
    return text(deployment: deployment, statusName: newest?.status.name)
  }
}
