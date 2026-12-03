// A notification presented by its ask's variant, as a communication notification.
import Foundation
import Intents
import UserNotifications

enum Styler {
  /// One Siri conversation per deployment and window, so a Reply goes back to the right
  /// bosun. The default deployment keeps build 4's id.
  static func conversationID(window: String, deployment: String = Deployment.fallback) -> String {
    deployment == Deployment.fallback ? "bosun-\(window)" : "bosun-\(deployment)-\(window)"
  }

  /// "Home orchestrator": the notification's title, the communication sender and the
  /// card's header (see SpokenName).
  static func senderName(window: String, deployment: String) -> String {
    SpokenName.sender(window: window, deployment: deployment)
  }

  /// Applies the variant to `content` and returns what to deliver. The title becomes the
  /// sender's name ("Home orchestrator") and the ask's own title the subtitle (also kept
  /// in userInfo `askTitle`). For `.communication` it donates an incoming
  /// INSendMessageIntent from the deployment's window and returns
  /// `content.updating(from:)`; if that fails, the plain content with the error in
  /// `failure`.
  static func apply(
    _ variant: Variant, window: String, deployment: String = Deployment.fallback,
    donation: DonationVariant = .v1, to content: UNMutableNotificationContent
  ) async -> (content: UNNotificationContent, failure: String?) {
    let name = senderName(window: window, deployment: deployment)
    var info = content.userInfo
    info["askTitle"] = content.title
    content.userInfo = info
    content.subtitle = content.title == name ? "" : content.title
    content.title = name
    switch variant {
    case .active, .unknown:
      content.interruptionLevel = .active
      return (content, nil)
    case .timeSensitive:
      content.interruptionLevel = .timeSensitive
      content.relevanceScore = 1
      return (content, nil)
    case .passive:
      content.interruptionLevel = .passive
      return (content, nil)
    case .communication:
      return await communication(window: window, deployment: deployment, donation: donation, content: content)
    }
  }

  /// The incoming message for a communication notification. Each donation variant
  /// differs from `v1` by one change; the conversation id and the sender's
  /// customIdentifier are the same in all, since the Intents extension looks the ask up
  /// by them.
  static func messageIntent(
    window: String, deployment: String, donation: DonationVariant, body: String
  ) -> INSendMessageIntent {
    let conversation = conversationID(window: window, deployment: deployment)
    let handle =
      donation == .email
      ? INPersonHandle(value: DonationVariant.emailHandle(window: window), type: .emailAddress)
      : INPersonHandle(value: conversation, type: .unknown)
    let sender = INPerson(
      personHandle: handle, nameComponents: nil,
      displayName: senderName(window: window, deployment: deployment),
      image: nil, contactIdentifier: nil, customIdentifier: conversation)
    var recipients: [INPerson]?
    if donation == .me {
      recipients = [
        INPerson(
          personHandle: INPersonHandle(value: "me", type: .unknown), nameComponents: nil,
          displayName: "Me", image: nil, contactIdentifier: nil, customIdentifier: "me",
          isMe: true)
      ]
    }
    let group = donation == .group ? INSpeakableString(spokenPhrase: "bosun") : nil
    return INSendMessageIntent(
      recipients: recipients, outgoingMessageType: .outgoingMessageText,
      content: body, speakableGroupName: group,
      conversationIdentifier: conversation, serviceName: nil,
      sender: sender, attachments: nil)
  }

  private static func communication(
    window: String, deployment: String, donation: DonationVariant,
    content: UNMutableNotificationContent
  ) async -> (content: UNNotificationContent, failure: String?) {
    let intent = messageIntent(window: window, deployment: deployment, donation: donation, body: content.body)
    let interaction = INInteraction(intent: intent, response: nil)
    interaction.direction = .incoming
    var failure: String?
    do {
      try await interaction.donate()
    } catch {
      failure = "donate: \(error)"
    }
    do {
      let updated = try content.updating(from: intent)
      return (updated, failure)
    } catch {
      return (content, [failure, "updating(from:): \(error)"].compactMap { $0 }.joined(separator: "; "))
    }
  }
}
