import CloudKit
import SwiftUI
import UIKit
import UserNotifications

@main
struct BosunPhoneApp: App {
  @UIApplicationDelegateAdaptor(AppDelegate.self) var appDelegate
  @Environment(\.scenePhase) private var scenePhase

  init() {
    #if DEBUG
      // `-bosunResetDiagnostics`: the tests' start from a known state. Not `-diagnosticsShown NO`, which
      // would sit in the argument domain and override what the taps write.
      if ProcessInfo.processInfo.arguments.contains("-bosunResetDiagnostics") {
        UserDefaults.standard.removeObject(forKey: "diagnosticsShown")
      }
    #endif
  }

  var body: some Scene {
    WindowGroup {
      RootView()
        .narrowWindowForTests()
        .layoutAuditReporter()
        .onOpenURL { url in AppRouter.shared.openCardLink(url) }
    }
    .onChange(of: scenePhase) { _, phase in
      // What the card shows when I next look, so the Mac sees it through `watch`.
      if phase == .active, !AppMode.demo {
        Recorder.note("la-seen", CardControl.seen(), source: Source.app)
        CardRefresh.run(path: "foreground", fetch: 3, resume: true)
        // An answer an earlier upload left behind goes now, not at the next launch.
        OutboxRetry.run(path: "foreground")
      }
    }
  }
}

/// Set up in didFinishLaunching, not in a view: notification actions and App Intents
/// launch the app in the background with no UI.
final class AppDelegate: NSObject, UIApplicationDelegate {
  let notificationDelegate = NotificationDelegate()

  func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
  ) -> Bool {
    let center = UNUserNotificationCenter.current()
    center.delegate = notificationDelegate
    center.setNotificationCategories(Categories.all())
    application.registerForRemoteNotifications()
    let locked = !application.isProtectedDataAvailable
    Recorder.note(
      "app-launch", "background=\(application.applicationState == .background)",
      source: Source.app, locked: locked)
    // Background launches too (a notification action, a card button, a silent push).
    guard !AppMode.demo else {
      DemoAlert.arm()
      return true
    }
    Task.detached { await PhoneCloud.registerAtLaunch() }
    CardRefresh.run(path: "launch", fetch: 3)
    OutboxRetry.run(path: "launch")
    return true
  }

  func application(
    _ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data
  ) {
    // The token itself is not logged; its length shows registration worked.
    Recorder.note("apns-registered", "tokenBytes=\(deviceToken.count)", source: Source.app)
  }

  func application(
    _ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error
  ) {
    Recorder.note("apns-failed", String(describing: error), source: Source.app)
  }

  /// Background pushes. Only the silent subscriptions' (content-available, no alert) move the card: a new request's
  /// shows it, a Mac's Closes record's takes closed requests off it (`CardBackground.closes`); anything else is
  /// logged. bosun-db-v1 and the query subscription send alerts with mutable content, which go to the NSE, not here.
  func application(
    _ application: UIApplication, didReceiveRemoteNotification userInfo: [AnyHashable: Any],
    fetchCompletionHandler completionHandler: @escaping (UIBackgroundFetchResult) -> Void
  ) {
    let received = Date()
    NotificationCenter.default.post(name: .bosunAsksChanged, object: nil)
    let note = CKNotification(fromRemoteNotificationDictionary: userInfo)
    let queryNotification = note as? CKQueryNotification
    let route = SilentRoute.of(queryNotification?.subscriptionID)
    guard let queryNotification, let sub = queryNotification.subscriptionID, route != .other else {
      Recorder.note(
        "remote-notification",
        "keys=\(userInfo.keys.map { "\($0)" }.sorted()) subscription=\(note?.subscriptionID ?? "nil") "
          + "state=\(application.applicationState.rawValue)",
        source: Source.app)
      completionHandler(.noData)
      return
    }
    guard route == .asks else {
      CardBackground.closesPush(
        queryNotification.recordID, appState: application.applicationState.rawValue, done: completionHandler)
      return
    }
    let pushed = PushCodec.parse(
      fields: queryNotification.recordFields, recordName: queryNotification.recordID?.recordName)
    let title = queryNotification.recordFields?["title"] as? String
    let recordID = queryNotification.recordID
    let state = application.applicationState.rawValue
    let done = UncheckedBox(completionHandler)
    let push = SilentPush(pushed: pushed, title: title, recordID: recordID, received: received)
    Task.detached {
      await CardBackground.update(push, appState: state, subscription: sub)
      DispatchQueue.main.async { done.value(.newData) }
    }
  }
}

/// A card refresh in the background, logged as `la-update path=<path>`. `resume`: only with the app in the
/// foreground, where a card may start (`CardControl.refresh`).
enum CardRefresh {
  static func run(path: String, fetch: Double, resume: Bool = false) {
    Task.detached {
      let detail = await CardControl.refresh(path: path, fetch: fetch, resume: resume)
      await Recorder.upload([Recorder.event("la-update", detail, source: Source.app)], source: Source.app)
    }
  }
}

/// What a silent push said of its ask, and when it came.
struct SilentPush: Sendable {
  var pushed: PushedAsk
  var title: String?
  var recordID: CKRecord.ID?
  var received: Date
}

/// The silent push's path to the card (`la-update path=bg`).
enum CardBackground {
  static func update(_ push: SilentPush, appState: Int, subscription: String) async {
    // A silent wake is a moment to drop snoozes that ended or whose request left Waiting, and withdraw their notices.
    _ = Snoozes.current()
    let (pushed, title, recordID, received) = (push.pushed, push.title, push.recordID, push.received)
    guard let askId = pushed.askId else {
      await Recorder.upload(
        [Recorder.event("la-update", "path=bg result=no-record", source: Source.app)],
        source: Source.app)
      return
    }
    let meta = pushed.meta ?? AskMeta(variant: .unknown, window: "bosun", category: AskCategory.decide)
    var ask = Ask(
      askId: askId, title: title ?? "", body: "", variant: meta.variant, window: meta.window,
      category: meta.category, sentAt: pushed.sentAt ?? received, deployment: meta.deployment,
      donation: meta.donation, options: meta.options, recommended: meta.recommended)
    // What the Macs closed since, read beside the record, so the card catches up on closes it missed.
    async let closes = ClosesCatchUp.run(timeout: 4)
    // The body is not among the three desiredKeys: fetch the record, briefly.
    if let recordID, !BosunConfig.containerID.isEmpty {
      let fetched: Ask? = await withTimeout(4) {
        (try? await PhoneCloud.db?.record(for: recordID)).flatMap(RecordCodec.ask)
      }
      if let fetched { ask = fetched }
    }
    let caught = await closes
    LatestAsk.save(ask)
    Conversations.remember(ask)
    let latency = pushed.sentAt.map { "\(PushCodec.latencyMs(sentAt: $0, now: received))" } ?? "unknown"
    let detail = await CardControl.pathUpdate(ask, path: "bg", timeout: 5)
    let event = Recorder.event(
      "la-update",
      "\(detail) subscription=\(subscription) latencyMs=\(latency) appState=\(appState) "
        + "body=\(ask.body.isEmpty ? "missing" : "fetched") \(caught.detail)",
      source: Source.app)
    await Recorder.upload([event], source: Source.app)
    // A request that comes while the app is in front starts the card if none is live (a swiped one too).
    if appState == UIApplication.State.active.rawValue {
      let resumed = await CardControl.refresh(path: "bg-active", fetch: 0, resume: true)
      await Recorder.upload([Recorder.event("la-update", resumed, source: Source.app)], source: Source.app)
    }
  }
}

/// Handles notification buttons and the text reply, for local and CloudKit notifications.
final class NotificationDelegate: NSObject, UNUserNotificationCenterDelegate, Sendable {
  // The completion-handler forms, not the async ones: the async forms' implicit handler
  // is reported to assert when it runs off the main thread, and Swift 6 rejects
  // @MainActor on them (non-Sendable parameters). The handler is called on main.
  func userNotificationCenter(
    _ center: UNUserNotificationCenter, willPresent notification: UNNotification,
    withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
  ) {
    NotificationCenter.default.post(name: .bosunAsksChanged, object: nil)
    // A quiet one (late, snoozed, nothing new) stays quiet in front too: only in Notification Center.
    let quiet = notification.request.content.interruptionLevel == .passive
    completionHandler(quiet ? [.list] : [.banner, .list, .sound])
  }

  func userNotificationCenter(
    _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
    withCompletionHandler completionHandler: @escaping () -> Void
  ) {
    let content = response.notification.request.content
    let askId = Self.askId(from: content.userInfo)
    let about = RespondedAsk(
      askId: askId, deployment: Deployment.clean(content.userInfo["deployment"] as? String),
      // The NSE keeps the ask's own title in `askTitle` (the notification's title is the sender).
      title: (content.userInfo["askTitle"] as? String) ?? "",
      window: (content.userInfo["window"] as? String) ?? "")
    let action = response.actionIdentifier
    let locked = !LockProbe.protectedDataAvailable()
    if Notice.opensWaiting(askId: askId, opened: action == UNNotificationDefaultActionIdentifier) {
      Task { @MainActor in AppRouter.shared.waitingListAsked = true }
    }
    // The category has no actions; a response that names one anyway answers nothing.
    let atMac = content.categoryIdentifier == AskCategory.atMac
    var items = atMac ? [] : Self.items(for: response, about: about, locked: locked)
    items.append(
      Recorder.event(
        "notification-response",
        "action=\(action) askId=\(askId) deployment=\(about.deployment) category=\(content.categoryIdentifier)",
        source: Source.app, locked: locked))
    let done = UncheckedBox(completionHandler)
    let batch = items
    let answered = atMac ? nil : Self.answeredText(for: response, askId: askId)
    Task.detached {
      if let answered { _ = await CardControl.markAnswered(askId: askId, text: answered, by: "notification") }
      await Recorder.upload(batch, source: Source.app)
      let refresh = await CardControl.refresh(path: "response", fetch: 2)
      await Recorder.upload([Recorder.event("la-update", refresh, source: Source.app)], source: Source.app)
      DispatchQueue.main.async { done.value() }
    }
  }

  /// What the response's action records: an answer, a note that a choice had no recommendation, or nothing
  /// (choose and voice open the app on the ask instead).
  static func items(for response: UNNotificationResponse, about: RespondedAsk, locked: Bool) -> [Outgoing] {
    let content = response.notification.request.content
    switch response.actionIdentifier {
    case ActionID.approve:
      return [about.answer("approve", via: "action-approve", locked: locked)]
    case ActionID.deny:
      return [about.answer("deny", via: "action-deny", locked: locked)]
    case ActionID.reply:
      let text = (response as? UNTextInputNotificationResponse)?.userText ?? ""
      return [about.answer(text, via: "action-text", locked: locked)]
    case ActionID.useRecommended:
      let ask = Self.ask(from: content, askId: about.askId)
      if let label = ask.recommendedLabel {
        return [about.answer(label, via: "action-recommended", locked: locked)]
      }
      return [
        Recorder.event("choice-no-recommendation", "askId=\(about.askId)", source: Source.app, locked: locked)
      ]
    case ActionID.choose:
      // A .foreground action: the app is opening on the ask's option list.
      let ask = Self.ask(from: content, askId: about.askId)
      Task { @MainActor in AppRouter.shared.chooseAsk = ask }
    case ActionID.voice:
      // A .foreground action: the app is opening; show the ask's voice answer screen,
      // built from the notification itself (not the lagging CloudKit list).
      let ask = Self.ask(from: content, askId: about.askId)
      Task { @MainActor in AppRouter.shared.voiceAsk = ask }
    default:
      break
    }
    return []
  }

  /// The answer the card is marked with, for the actions that answer.
  static func answeredText(for response: UNNotificationResponse, askId: String) -> String? {
    switch response.actionIdentifier {
    case ActionID.approve: "approve"
    case ActionID.deny: "deny"
    case ActionID.reply: (response as? UNTextInputNotificationResponse)?.userText ?? ""
    case ActionID.useRecommended:
      Self.ask(from: response.notification.request.content, askId: askId).recommendedLabel
    default: nil
    }
  }

  static func ask(from content: UNNotificationContent, askId: String) -> Ask {
    let info = content.userInfo
    let title = (info["askTitle"] as? String) ?? (content.subtitle.isEmpty ? content.title : content.subtitle)
    let options = Choice.options((info["options"] as? [String]) ?? [])
    let recommended = Choice.recommended(info["recommended"] as? Int, options: options)
    // The body without the "Recommended: ..." line the NSE added.
    let added = Choice.body("", options: options, recommended: recommended)
    var body = content.body
    if !added.isEmpty, body.hasSuffix(added) {
      body = String(body.dropLast(added.count)).trimmingCharacters(in: .whitespacesAndNewlines)
    }
    return Ask(
      askId: askId, title: title, body: body,
      variant: Variant(lenient: info["variant"] as? String),
      window: (info["window"] as? String) ?? "bosun",
      category: AskCategory.lenient(content.categoryIdentifier), sentAt: Date(),
      deployment: Deployment.clean(info["deployment"] as? String), options: options,
      recommended: recommended)
  }

  static func askId(from userInfo: [AnyHashable: Any]) -> String {
    if let id = userInfo["askId"] as? String { return id }
    if let recordName = CKNotificationBridge.queryRecordName(userInfo) { return recordName }
    return "unknown"
  }
}

/// The ask a notification response is about, as the notification carries it.
struct RespondedAsk {
  var askId: String
  var deployment: String
  var title: String
  var window: String

  func answer(_ text: String, via: String, locked: Bool) -> Outgoing {
    Recorder.answer(
      askId: askId, text: text, via: via, source: Source.app, locked: locked, deployment: deployment,
      title: title, window: window)
  }
}

/// Carries a system completion handler across a Task boundary; it is only called once, on main.
struct UncheckedBox<T>: @unchecked Sendable {
  let value: T
  init(_ value: T) { self.value = value }
}
