// Clears an ask's delivered notification once it is answered anywhere on the phone.
import Foundation
import UserNotifications

enum DeliveredNotifications {
    /// Removes every delivered notification whose userInfo `askId` matches. Safe when none does.
    static func remove(askId: String) async {
        let center = UNUserNotificationCenter.current()
        let delivered = await center.deliveredNotifications().map {
            (id: $0.request.identifier, askId: $0.request.content.userInfo["askId"] as? String)
        }
        let ids = NotificationMatch.ids(delivered, askId: askId)
        if !ids.isEmpty { center.removeDeliveredNotifications(withIdentifiers: ids) }
    }
}
