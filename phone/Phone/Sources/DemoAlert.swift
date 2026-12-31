// `-bosunDemoAlert <ask id>` (demo only, for the UI tests): that request's notification, tagged as the notification
// service tags a pushed one, delivered when the app goes to the background, so that a test can tap it there. Its
// permission is provisional, which needs no prompt: it is in Notification Center, with no banner.
import UIKit
import UserNotifications

@MainActor
enum DemoAlert {
  private static var shown = false

  static func arm() {
    guard let askId = DemoLaunch.alert,
      let ask = PhoneModel.demoAsks(now: Date()).first(where: { $0.askId == askId })
    else { return }
    // An earlier run's would be tapped in its place.
    UNUserNotificationCenter.current().removeAllDeliveredNotifications()
    let permission = Task {
      _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .provisional])
    }
    NotificationCenter.default.addObserver(
      forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main
    ) { _ in MainActor.assumeIsolated { show(ask, after: permission) } }
  }

  private static func show(_ ask: Ask, after permission: Task<Void, Never>) {
    guard !shown else { return }
    shown = true
    let content = UNMutableNotificationContent()
    content.title = ask.title
    content.body = ask.body
    content.categoryIdentifier = NotificationCategory.of(askId: ask.askId, category: ask.category)
    content.userInfo = [
      "askId": ask.askId, "variant": ask.variant.rawValue, "window": ask.window, "deployment": ask.deployment,
    ]
    // The app is on its way to being suspended, which would cut the request off.
    let app = UIApplication.shared
    let time = app.beginBackgroundTask()
    Task {
      await permission.value  // one added before it is dropped
      try? await UNUserNotificationCenter.current().add(
        UNNotificationRequest(identifier: ask.askId, content: content, trigger: nil))
      app.endBackgroundTask(time)
    }
  }
}
