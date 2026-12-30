// `-bosunDemoAlert <ask id>` (demo only, for the UI tests): that request's notification, tagged as the notification
// service tags a pushed one, delivered when the app goes to the background, so that a test can tap it there. Its
// permission is provisional, which needs no prompt (the iOS 27.0 Simulator never showed one): it is in Notification
// Center, with no banner.
import UIKit
import UserNotifications

@MainActor
enum DemoAlert {
  private static var shown = false

  static func arm() {
    guard let askId = DemoLaunch.alert,
      let ask = PhoneModel.demoAsks(now: Date()).first(where: { $0.askId == askId })
    else { return }
    Task {
      _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .provisional])
    }
    NotificationCenter.default.addObserver(
      forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main
    ) { _ in MainActor.assumeIsolated { show(ask) } }
  }

  private static func show(_ ask: Ask) {
    guard !shown else { return }
    shown = true
    let content = UNMutableNotificationContent()
    content.title = ask.title
    content.body = ask.body
    content.categoryIdentifier = NotificationCategory.of(askId: ask.askId, category: ask.category)
    content.userInfo = [
      "askId": ask.askId, "variant": ask.variant.rawValue, "window": ask.window, "deployment": ask.deployment,
    ]
    UNUserNotificationCenter.current().add(
      UNNotificationRequest(identifier: ask.askId, content: content, trigger: nil))
  }
}
