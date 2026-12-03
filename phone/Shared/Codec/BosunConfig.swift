// The identifiers the bundle's Info.plist carries.
import Foundation

/// Identifiers from the bundle's Info.plist, which reads them from Config/Base.xcconfig.
enum BosunConfig {
  /// True only in a DEBUG build launched with `-bosunDemo` (see `AppMode`): no container, so no CloudKit call.
  static let demo: Bool = {
    #if DEBUG
      return ProcessInfo.processInfo.arguments.contains("-bosunDemo")
    #else
      return false
    #endif
  }()

  static var containerID: String {
    if demo { return "" }
    return (Bundle.main.object(forInfoDictionaryKey: "BosunContainerID") as? String) ?? ""
  }

  static var appGroup: String {
    (Bundle.main.object(forInfoDictionaryKey: "BosunAppGroup") as? String) ?? ""
  }

  static let subscriptionID = SubscriptionIDs.query
}
