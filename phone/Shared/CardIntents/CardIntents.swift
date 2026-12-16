// The card's Approve, Deny and Next buttons: LiveActivityIntents, compiled into both the app
// and the widget extension (the widget's Button(intent:) needs the type). The system runs
// a LiveActivityIntent in the app's process ("the system launches your app process
// without opening the app, performs the intent": LiveActivityIntent's documentation);
// `process=` in the log shows where it really ran. The widget has no App Group and no
// iCloud container, so if it ever runs there it sends nothing and says so on the card.
import ActivityKit
import AppIntents
import Foundation

enum CardButton {
  static var process: String { Bundle.main.bundleIdentifier ?? "unknown" }
  static var inApp: Bool { !Bundle.main.bundlePath.hasSuffix(".appex") }

  static func press(text: String, via: String, askId: String, deployment: String) async {
    let protectedData = LockProbe.protectedDataAvailable()
    // Whether iOS asked for an unlock is not observable from here: perform() runs after
    // any unlock. protectedData at perform time says whether it ran while locked.
    let detail =
      "action=\(text) askId=\(askId) deployment=\(deployment) locked=\(!protectedData) "
      + "protectedData=\(protectedData) process=\(process) unlockAsked=unobservable"
    guard inApp else {
      let card = await CardControl.markAnswered(
        askId: askId, text: "\(text) (not sent: ran in \(process))",
        by: "button@\(process)")
      let event = Event(
        id: UUID().uuidString, name: "la-button", detail: detail + " card=\(card) sent=no",
        at: Date(), source: Source.widget, locked: !protectedData)
      EventLog.append(LogLine(event: event))
      return
    }
    // The stale guard: the card may show an ask that was answered or overtaken (build
    // 11 on device: Approve answered an old local ask). Check it against the newest
    // asks known (the cache, and CloudKit for about 1 s) before answering.
    let known = await CardControl.knownAsks(fetch: 1)
    if let stale = await CardControl.staleness(askId: askId, deployment: deployment, known: known) {
      let event = Recorder.event(
        "la-button", detail + " result=stale \(stale)", source: Source.app,
        locked: !protectedData)
      _ = await withTimeout(5) { () -> Bool? in
        await Recorder.upload([event], source: Source.app)
        return true
      }
      return
    }
    let shown = known.first { $0.askId == askId }
    if shown?.needsMac == true {
      let event = Recorder.event(
        "la-button", detail + " result=at-mac", source: Source.app, locked: !protectedData)
      _ = await withTimeout(5) { () -> Bool? in
        await Recorder.upload([event], source: Source.app)
        return true
      }
      return
    }
    // The answer is recorded first, so any card change after it shows it answered.
    let answer = Recorder.answer(
      askId: askId, text: text, via: via, source: Source.app, locked: !protectedData,
      deployment: deployment, title: shown?.title ?? "", window: shown?.window ?? "")
    let card = await CardControl.markAnswered(askId: askId, text: text, by: "button")
    let event = Recorder.event(
      "la-button", detail + " result=ok card=\(card)", source: Source.app,
      locked: !protectedData)
    // The answer first: the event only tells how the phone got there (`OutboxRule.order` sends a retry the same way).
    _ = await withTimeout(8) { () -> Bool? in
      await Recorder.upload([answer, event], source: Source.app)
      await CardControl.markSent(askId: askId, by: "button")
      return true
    }
  }

  /// The answered card's Next (build 48): the card shows the next request still waiting, quietly
  /// (`CardControl.showNext`). Outside the app (no App Group, so no waiting list) it changes nothing and says so.
  static func next(askId: String) async {
    let protectedData = LockProbe.protectedDataAvailable()
    let detail =
      "action=next askId=\(askId) locked=\(!protectedData) protectedData=\(protectedData) process=\(process)"
    guard inApp else {
      let event = Event(
        id: UUID().uuidString, name: "la-button", detail: detail + " result=skipped reason=not-in-app",
        at: Date(), source: Source.widget, locked: !protectedData)
      EventLog.append(LogLine(event: event))
      return
    }
    let result = await CardControl.showNext(after: askId, by: "button-next")
    let event = Recorder.event(
      "la-button", detail + " result=\(result)", source: Source.app, locked: !protectedData)
    _ = await withTimeout(5) { () -> Bool? in
      await Recorder.upload([event], source: Source.app)
      return true
    }
  }
}

struct CardApproveIntent: LiveActivityIntent {
  static let title: LocalizedStringResource = "Approve from the bosun card"
  static let isDiscoverable = false
  static let authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication

  @Parameter(title: "Ask") var askId: String
  @Parameter(title: "Deployment") var deployment: String

  init() {}

  init(askId: String, deployment: String) {
    self.askId = askId
    self.deployment = deployment
  }

  func perform() async throws -> some IntentResult {
    await CardButton.press(text: "approve", via: "live-approve", askId: askId, deployment: deployment)
    return .result()
  }
}

struct CardDenyIntent: LiveActivityIntent {
  static let title: LocalizedStringResource = "Deny from the bosun card"
  static let isDiscoverable = false
  static let authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication

  @Parameter(title: "Ask") var askId: String
  @Parameter(title: "Deployment") var deployment: String

  init() {}

  init(askId: String, deployment: String) {
    self.askId = askId
    self.deployment = deployment
  }

  func perform() async throws -> some IntentResult {
    await CardButton.press(text: "deny", via: "live-deny", askId: askId, deployment: deployment)
    return .result()
  }
}

/// A choice ask's "Use recommended" on the card (build 10): the label, `via live-recommended`.
struct CardRecommendIntent: LiveActivityIntent {
  static let title: LocalizedStringResource = "Use bosun's recommended option"
  static let isDiscoverable = false
  static let authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication

  @Parameter(title: "Ask") var askId: String
  @Parameter(title: "Deployment") var deployment: String
  @Parameter(title: "Option") var label: String

  init() {}

  init(askId: String, deployment: String, label: String) {
    self.askId = askId
    self.deployment = deployment
    self.label = label
  }

  func perform() async throws -> some IntentResult {
    await CardButton.press(text: label, via: "live-recommended", askId: askId, deployment: deployment)
    return .result()
  }
}

/// The answered card's Next (build 48): shows the next request still waiting. `askId`: the answered request the
/// card showed, so a press on a card that has moved on since it was drawn changes nothing.
struct CardNextIntent: LiveActivityIntent {
  static let title: LocalizedStringResource = "Show the next bosun request on the card"
  static let isDiscoverable = false
  static let authenticationPolicy: IntentAuthenticationPolicy = .alwaysAllowed

  @Parameter(title: "Ask") var askId: String

  init() {}

  init(askId: String) {
    self.askId = askId
  }

  func perform() async throws -> some IntentResult {
    await CardButton.next(askId: askId)
    return .result()
  }
}
