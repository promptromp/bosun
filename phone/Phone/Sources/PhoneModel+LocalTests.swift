// PhoneModel's local test notifications: an ask scheduled on this phone, presented as the NSE
// presents a pushed one.
import SwiftUI
import UserNotifications

extension PhoneModel {
  /// A local choice ask (build 10), presented as the NSE presents a pushed one.
  func scheduleChoice(recommended: Int?) async {
    await scheduleLocal(
      .active, options: ["Retry in the client", "Retry in the queue", "Wait for the fix"],
      recommended: recommended)
  }

  func scheduleLocal(
    _ variant: Variant, donation: DonationVariant = .v1, options: [String] = [],
    recommended: Int? = nil
  ) async {
    let suffix = donation == .v1 ? "" : "-\(donation.rawValue)"
    let kind = options.isEmpty ? variant.rawValue : "choice\(recommended.map { "-rec\($0)" } ?? "")"
    let askId = "local-\(kind)\(suffix)-\(Int(Date().timeIntervalSince1970))"
    let category =
      Choice.category(options: options, recommended: recommended)
      ?? (authApprove ? AskCategory.decideAuth : AskCategory.decide)
    let content = UNMutableNotificationContent()
    content.title = options.isEmpty ? "bosun: \(variant.rawValue) test" : "The upload test is flaky"
    let askBody =
      options.isEmpty
      ? "Approve the deploy of PR 12 to staging? (local \(variant.rawValue), \(window))"
      : "How should the retry work? (local choice, \(window))"
    content.body = Choice.body(askBody, options: options, recommended: recommended)
    content.sound = .default
    content.categoryIdentifier = category
    let deployment = Deployment.clean(self.deployment)
    var info: [String: Any] = [
      "askId": askId, "variant": variant.rawValue, "window": window,
      "deployment": deployment, "donation": donation.rawValue,
    ]
    if !options.isEmpty {
      info["options"] = options
      info["recommended"] = recommended ?? 0
    }
    content.userInfo = info
    content.threadIdentifier = Styler.conversationID(window: window, deployment: deployment)
    let (styled, failure) = await Styler.apply(
      variant, window: window, deployment: deployment,
      donation: donation, to: content)
    if let failure {
      Recorder.note("style-failed", "local \(variant.rawValue): \(failure)", source: Source.app)
    }
    let ask = Ask(
      askId: askId, title: options.isEmpty ? content.title : "The upload test is flaky",
      body: askBody, variant: variant,
      window: window, category: category, sentAt: Date().addingTimeInterval(delay),
      deployment: deployment, donation: donation, options: options, recommended: recommended)
    LatestAsk.save(ask)
    Conversations.remember(ask)
    let trigger = UNTimeIntervalNotificationTrigger(timeInterval: max(1, delay), repeats: false)
    let request = UNNotificationRequest(identifier: askId, content: styled, trigger: trigger)
    do {
      try await UNUserNotificationCenter.current().add(request)
      lastAction = "scheduled \(variant.rawValue) in \(Int(delay)) s (\(category))"
      Recorder.note(
        "local-scheduled", "\(askId) category=\(category) delay=\(Int(delay)) donation=\(donation.rawValue)",
        source: Source.app)
    } catch {
      lastAction = "schedule failed: \(error.localizedDescription)"
      Recorder.note("local-failed", "\(askId): \(error)", source: Source.app)
    }
  }
}
