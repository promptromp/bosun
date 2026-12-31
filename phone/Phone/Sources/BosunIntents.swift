// App Shortcuts: the phrases Siri runs with the phone locked. They run in the app's
// process, in the background (openAppWhenRun = false).
import AppIntents
import Foundation
import UIKit

/// What `IntentSupport.latestWaiting` found: the newest shown request, the running snoozes, and whether CloudKit
/// answered in time (even with no asks; false on an error or a timeout).
struct LatestWaiting {
  let ask: Ask?
  let snoozed: [SnoozeEntry]
  let fetched: Bool
}

enum IntentSupport {
  /// Logs the run with both lock proxies and returns whether the phone looked locked
  /// (protected data unavailable, read on the main actor).
  static func begin(_ name: String) async -> (locked: Bool, event: Outgoing) {
    let uiAvailable = await MainActor.run { UIApplication.shared.isProtectedDataAvailable }
    let fileAvailable = LockProbe.protectedDataAvailable()
    let event = Recorder.event(
      "intent-run",
      "\(name) isProtectedDataAvailable=\(uiAvailable) fileProbe=\(fileAvailable)",
      source: Source.app, locked: !uiAvailable)
    return (!uiAvailable, event)
  }

  /// The Face ID switch's reply (nothing recorded), or nil when the phrase may run.
  static func refusal(_ intent: SiriGate.Intent) -> String? {
    SiriGate.refusal(
      for: intent, approveNeedsFaceID: SiriSettings.approveNeedsFaceID,
      protectedDataAvailable: LockProbe.protectedDataAvailable())
  }

  /// " on work-laptop", when the ask is not the default deployment's.
  static func on(_ ask: Ask) -> String {
    ask.deployment == Deployment.fallback ? "" : " on \(ask.deployment)"
  }

  /// The newest request still Waiting and not snoozed (the set the badge and the card count), past a notice to the
  /// newest that takes an answer (`NewestRequest`): CloudKit's recent asks (the same fetch as theirs) if they answer
  /// within `timeout` seconds, with the cached ones (the query lags a save; the cache is what the last push and the
  /// last fetch showed). With the snoozes running, so an intent that finds nothing can say what is set aside.
  static func latestWaiting(timeout: Double = 4) async -> LatestWaiting {
    let fetched: [Ask]? = await withTimeout(timeout) { try? await PhoneCloud.fetchAsks(answersGrace: 0.3) }
    if let newest = fetched?.first { LatestAsk.save(newest) }
    // The last fetch's too, as the card's: a notice may have replaced a request as the latest and its window's. The
    // fullest copy of each: the fetched one, then the last fetch's (a push's has no command).
    let cached = Conversations.all() + [LatestAsk.load()].compactMap { $0 } + RecentAsksCache.load()
    let byId = Dictionary((cached + (fetched ?? [])).map { ($0.askId, $0) }, uniquingKeysWith: { $1 })
    let known = Array(byId.values)
    // The snoozes are read once, and only those of requests the phone knows count: what Siri says of the
    // snoozed matches the list's "Snoozed" row.
    let now = Date()
    let entries = Snoozes.current(now: now)
    let split = WaitingSet.shown(known, entries: entries, now: now)
    // A request whose answer waits to be sent takes no other (`Ask.takesAnswer`): Siri reads and answers the
    // next.
    return LatestWaiting(
      ask: NewestRequest.pick(split.shown.filter { $0.unsent == nil }),
      snoozed: SnoozeRule.running(for: split.snoozed, in: entries, now: now),
      fetched: fetched != nil)
  }
}

struct AnswerBosunIntent: AppIntent {
  static let title: LocalizedStringResource = "Answer in bosun"
  static let description = IntentDescription("Send a free-text answer to bosun's latest ask.")
  static let openAppWhenRun: Bool = false
  @available(iOS 26.0, *)
  static var supportedModes: IntentModes { .background }
  static let authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication

  @Parameter(title: "Answer", requestValueDialog: IntentDialog("What should I tell bosun?"))
  var text: String

  func perform() async throws -> some IntentResult & ProvidesDialog {
    if let reply = IntentSupport.refusal(.answer) {
      return .result(dialog: IntentDialog(stringLiteral: reply))
    }
    let (locked, event) = await IntentSupport.begin("AnswerBosunIntent")
    let waiting = await IntentSupport.latestWaiting()
    let latest = waiting.ask
    let refusal = VoiceAct.refusal(
      .answer, latest: latest, snoozed: waiting.snoozed.count, fetched: waiting.fetched)
    if let reply = refusal {
      await Recorder.upload([event], source: Source.app)
      return .result(dialog: IntentDialog(stringLiteral: reply))
    }
    let answer = Recorder.answer(
      askId: latest?.askId ?? "none", text: text, via: "shortcut-answer",
      source: Source.app, locked: locked,
      deployment: latest?.deployment ?? Deployment.fallback,
      title: latest?.title ?? "", window: latest?.window ?? "")
    if let latest { _ = await CardControl.markAnswered(askId: latest.askId, text: text, by: "siri") }
    await Recorder.upload([event, answer], source: Source.app)
    if let latest { await CardControl.markSent(askId: latest.askId, by: "siri") }
    let about = latest.map { "about \($0.title)\(IntentSupport.on($0))" } ?? "with no open ask"
    return .result(dialog: IntentDialog("Told bosun \"\(text)\", \(about)."))
  }
}

struct ReadLatestIntent: AppIntent {
  static let title: LocalizedStringResource = "What does bosun need"
  static let description = IntentDescription("Read bosun's latest ask aloud.")
  static let openAppWhenRun: Bool = false
  @available(iOS 26.0, *)
  static var supportedModes: IntentModes { .background }
  static let authenticationPolicy: IntentAuthenticationPolicy = .alwaysAllowed

  /// Speaks within about 1.5 s: the cached ask, or CloudKit's if it answers in that time
  /// with a newer one; the event's upload is not awaited (the outbox keeps it). Build 8
  /// waited up to 4 s for CloudKit plus the upload and Siri said "we had a problem"; the
  /// wait is the suspected cause, not an established one (`ms=` in `intent-read` tells).
  func perform() async throws -> some IntentResult & ProvidesDialog {
    let started = Date()
    let (_, event) = await IntentSupport.begin("ReadLatestIntent")
    let cached = LatestAsk.load()
    let waiting = await IntentSupport.latestWaiting(timeout: 1.5)
    let (latest, snoozed, fetched) = (waiting.ask, waiting.snoozed, waiting.fetched)
    let ms = Int(Date().timeIntervalSince(started) * 1000)
    let source = latest == nil ? "none" : (latest?.askId == cached?.askId ? "cache" : "cloudkit")
    let readEvent = Recorder.event(
      "intent-read", "askId=\(latest?.askId ?? "none") from=\(source) fetched=\(fetched) ms=\(ms)",
      source: Source.app)
    Task.detached { await Recorder.upload([event, readEvent], source: Source.app) }
    let reply = ReadReply.text(
      latest: latest, snoozed: snoozed, fetched: fetched, now: Date(), calendar: .current,
      locale: .current)
    return .result(dialog: IntentDialog(stringLiteral: reply))
  }
}

struct ApproveLatestIntent: AppIntent {
  static let title: LocalizedStringResource = "Approve in bosun"
  static let description = IntentDescription("Approve bosun's latest ask.")
  static let openAppWhenRun: Bool = false
  @available(iOS 26.0, *)
  static var supportedModes: IntentModes { .background }
  static let authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication

  func perform() async throws -> some IntentResult & ProvidesDialog {
    try await ApproveRun.run(name: "ApproveLatestIntent", via: "shortcut-approve", gated: true)
  }
}

struct ApproveLatestSecureIntent: AppIntent {
  static let title: LocalizedStringResource = "Securely approve in bosun"
  static let description = IntentDescription("Approve bosun's latest ask after unlocking.")
  static let openAppWhenRun: Bool = false
  @available(iOS 26.0, *)
  static var supportedModes: IntentModes { .background }
  static let authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication

  func perform() async throws -> some IntentResult & ProvidesDialog {
    try await ApproveRun.run(name: "ApproveLatestSecureIntent", via: "shortcut-approve-auth", gated: false)
  }
}

enum ApproveRun {
  /// `gated`: the phrase runs without Face ID, so the Face ID switch applies (the secure one asks iOS itself).
  static func run(name: String, via: String, gated: Bool) async throws -> some IntentResult & ProvidesDialog {
    if gated, let reply = IntentSupport.refusal(.approve) {
      return .result(dialog: IntentDialog(stringLiteral: reply))
    }
    let (locked, event) = await IntentSupport.begin(name)
    let waiting = await IntentSupport.latestWaiting()
    let latest = waiting.ask
    let refusal = VoiceAct.refusal(
      .approve, latest: latest, snoozed: waiting.snoozed.count, fetched: waiting.fetched)
    if let reply = refusal {
      await Recorder.upload([event], source: Source.app)
      return .result(dialog: IntentDialog(stringLiteral: reply))
    }
    let answer = Recorder.answer(
      askId: latest?.askId ?? "none", text: "approve", via: via,
      source: Source.app, locked: locked,
      deployment: latest?.deployment ?? Deployment.fallback,
      title: latest?.title ?? "", window: latest?.window ?? "")
    if let latest { _ = await CardControl.markAnswered(askId: latest.askId, text: "approve", by: "siri") }
    await Recorder.upload([event, answer], source: Source.app)
    if let latest { await CardControl.markSent(askId: latest.askId, by: "siri") }
    let what = latest.map { "\($0.title)\(IntentSupport.on($0))" } ?? "nothing open"
    return .result(dialog: IntentDialog("Approved: \(what)."))
  }
}

/// "Show bosun card": starts the Live Activity card (or reuses the live one). A
/// LiveActivityIntent, so Siri can start it with the app in the background, locked too.
struct ShowCardIntent: LiveActivityIntent {
  static let title: LocalizedStringResource = "Show bosun card"
  static let description = IntentDescription("Put bosun's card on the Lock Screen.")
  static let openAppWhenRun: Bool = false
  @available(iOS 26.0, *)
  static var supportedModes: IntentModes { .background }
  static let authenticationPolicy: IntentAuthenticationPolicy = .alwaysAllowed

  func perform() async throws -> some IntentResult & ProvidesDialog {
    let (locked, event) = await IntentSupport.begin("ShowCardIntent")
    let result = await CardControl.start(by: "siri")
    let startEvent = Recorder.event(
      "la-start", "path=siri result=\(result) enabled=\(CardControl.enabled) \(CardControl.census())",
      source: Source.app, locked: locked)
    _ = await withTimeout(3) { () -> Bool? in
      await Recorder.upload([event, startEvent], source: Source.app)
      return true
    }
    if result.hasPrefix("started") || result.hasPrefix("reused") {
      return .result(dialog: "bosun's card is on your Lock Screen.")
    }
    // Settings' "Show the card" off means never, a morning automation's start too.
    if result == "off" {
      return .result(dialog: "bosun's card is off. Turn on Show the card in bosun's Settings.")
    }
    return .result(dialog: IntentDialog("I couldn't show bosun's card: \(result)."))
  }
}

struct BosunShortcuts: AppShortcutsProvider {
  static var appShortcuts: [AppShortcut] {
    // Not "Answer bosun" (build 8: Siri asked "bosun or Messages?") and no "Tell X ..." for answers,
    // which Messages also claims; "Reply to bosun" is gone with it. Compose by voice has "Tell bosun"
    // because the owner asked for it, with "New task for bosun" beside it in case Messages takes it.
    AppShortcut(
      intent: AnswerBosunIntent(),
      phrases: [
        "Answer in \(.applicationName)", "Respond in \(.applicationName)",
        "Give \(.applicationName) an answer",
      ],
      shortTitle: "Answer in bosun", systemImageName: "text.bubble")
    // A spoken free text can't ride in a phrase (only entities and enums can): Siri asks for the words.
    AppShortcut(
      intent: ComposeBosunIntent(),
      phrases: [
        "Tell \(.applicationName)", "New task for \(.applicationName)",
        "Send \(.applicationName) a task",
      ],
      shortTitle: "New for bosun", systemImageName: "square.and.pencil")
    AppShortcut(
      intent: ReadLatestIntent(),
      phrases: ["What does \(.applicationName) need"],
      shortTitle: "What bosun needs", systemImageName: "questionmark.bubble")
    AppShortcut(
      intent: ApproveLatestIntent(),
      phrases: ["Approve in \(.applicationName)"],
      shortTitle: "Approve", systemImageName: "checkmark.circle")
    AppShortcut(
      intent: ApproveLatestSecureIntent(),
      phrases: ["Securely approve in \(.applicationName)"],
      shortTitle: "Securely approve", systemImageName: "lock.circle")
    AppShortcut(
      intent: ShowCardIntent(),
      phrases: ["Show \(.applicationName) card"],
      shortTitle: "Show bosun card", systemImageName: "rectangle.on.rectangle")
  }
}
