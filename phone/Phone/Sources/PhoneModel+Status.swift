// What Diagnostics' Status page asks iOS and iCloud, each question for `StatusAnswer.limit` at most.
import Foundation
import UserNotifications

extension PhoneModel {
  /// The notification settings, one row each, or one row saying that iOS gave none in time.
  static func notificationRows() async -> [(String, String)] {
    let rows = await withTimeout(StatusAnswer.limit) { @MainActor () -> [(String, String)]? in
      let settings = await UNUserNotificationCenter.current().notificationSettings()
      return [
        ("authorization", Self.describe(settings.authorizationStatus)),
        ("alert", Self.describe(settings.alertSetting)),
        ("sound", Self.describe(settings.soundSetting)),
        ("badge", Self.describe(settings.badgeSetting)),
        ("lockScreen", Self.describe(settings.lockScreenSetting)),
        ("notificationCenter", Self.describe(settings.notificationCenterSetting)),
        ("timeSensitive", Self.describe(settings.timeSensitiveSetting)),
        ("announcement", Self.describe(settings.announcementSetting)),
        ("directMessages", Self.describe(settings.directMessagesSetting)),
        ("scheduledDelivery", Self.describe(settings.scheduledDeliverySetting)),
        ("criticalAlert", Self.describe(settings.criticalAlertSetting)),
        ("showPreviews", "\(settings.showPreviewsSetting.rawValue)"),
      ]
    }
    return rows ?? [("notifications", StatusAnswer.missing())]
  }

  /// Whether each of the app's subscriptions is saved in iCloud, in `SubscriptionKind`'s order.
  static func registeredAnswers() async -> [(SubscriptionKind, String)] {
    let kinds = SubscriptionKind.allCases.filter { $0 != .query }
    let answers = await withTaskGroup(of: (SubscriptionKind, String).self) { group in
      for kind in kinds {
        group.addTask { (kind, await StatusAnswer.within { await PhoneCloud.registered(kind) }) }
      }
      var found: [SubscriptionKind: String] = [:]
      for await (kind, answer) in group { found[kind] = answer }
      return found
    }
    return kinds.map { ($0, answers[$0] ?? StatusAnswer.missing()) }
  }
}
