// Clears an ask's delivered notification once it is answered anywhere on the phone, or closed at its Mac.
import Foundation
import UserNotifications

enum DeliveredNotifications {
  /// Removes every delivered notification whose userInfo `askId` matches. Safe when none does.
  static func remove(askId: String) async {
    let center = UNUserNotificationCenter.current()
    let ids = NotificationMatch.ids(await delivered(center), askId: askId)
    if !ids.isEmpty { center.removeDeliveredNotifications(withIdentifiers: ids) }
  }

  /// The same for every request of `askIds` (the ones a Mac closed), with one look at what is delivered.
  static func remove(askIds: Set<String>) async {
    guard !askIds.isEmpty else { return }
    let center = UNUserNotificationCenter.current()
    let ids = NotificationMatch.ids(await delivered(center), askIds: askIds)
    if !ids.isEmpty { center.removeDeliveredNotifications(withIdentifiers: ids) }
  }

  private static func delivered(_ center: UNUserNotificationCenter) async -> [(id: String, askId: String?)] {
    await center.deliveredNotifications().map {
      (id: $0.request.identifier, askId: $0.request.content.userInfo["askId"] as? String)
    }
  }
}
