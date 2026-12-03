// The notification categories and their actions.
import UserNotifications

enum ActionID {
  static let approve = "APPROVE"
  static let deny = "DENY"
  static let reply = "REPLY"
  static let voice = "ANSWER_VOICE"
  /// A choice ask's recommended option (build 10).
  static let useRecommended = "USE_RECOMMENDED"
  /// Opens the app on the ask's option list (build 10).
  static let choose = "CHOOSE"
}

enum Categories {
  static func all() -> Set<UNNotificationCategory> {
    [
      make(AskCategory.decide, authApprove: false), make(AskCategory.decideAuth, authApprove: true),
      choice(AskCategory.choice, recommended: true),
      choice(AskCategory.choiceNoRecommendation, recommended: false),
    ]
  }

  /// Two fixed categories for choice asks (build 10): no per-option buttons, since action
  /// titles are fixed when a category is registered.
  private static func choice(_ id: String, recommended: Bool) -> UNNotificationCategory {
    let use = UNNotificationAction(identifier: ActionID.useRecommended, title: "Use recommended", options: [])
    let choose = UNNotificationAction(identifier: ActionID.choose, title: "Choose…", options: [.foreground])
    let voice = UNNotificationAction(
      identifier: ActionID.voice, title: "Answer by voice", options: [.foreground])
    return UNNotificationCategory(
      identifier: id, actions: recommended ? [use, choose, voice] : [choose, voice],
      intentIdentifiers: [], options: [.customDismissAction])
  }

  private static func make(_ id: String, authApprove: Bool) -> UNNotificationCategory {
    let approve = UNNotificationAction(
      identifier: ActionID.approve, title: "Approve",
      options: authApprove ? [.authenticationRequired] : [])
    let deny = UNNotificationAction(identifier: ActionID.deny, title: "Deny", options: [.destructive])
    let reply = UNTextInputNotificationAction(
      identifier: ActionID.reply, title: "Reply", options: [],
      textInputButtonTitle: "Send", textInputPlaceholder: "Answer bosun")
    // Opens the app on the ask's answer screen, listening at once.
    let voice = UNNotificationAction(
      identifier: ActionID.voice, title: "Answer by voice", options: [.foreground])
    // `.allowAnnouncement` is deprecated and ignored since iOS 15 ("Announcement
    // option is ignored" in the SDK), so it is not set.
    return UNNotificationCategory(
      identifier: id, actions: [approve, deny, reply, voice], intentIdentifiers: [],
      options: [.customDismissAction])
  }
}
