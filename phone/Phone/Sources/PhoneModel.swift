import AVFAudio
import CloudKit
import Intents
import Speech
import SwiftUI
import UIKit
import UserNotifications

@MainActor
final class PhoneModel: ObservableObject {
  @Published var status: [(String, String)] = []
  @Published var asks: [Ask] = []
  /// What is waiting for an answer and not snoozed (newest first; the tab badge counts it); from
  /// `WaitingRule` and `WaitingSet.shown`.
  @Published var waiting: [Ask] = []
  /// The requests a snooze hides until its time, and the snoozes themselves.
  @Published var snoozed: [Ask] = []
  @Published var snoozes: [SnoozeEntry] = []
  /// This phone's answers not sent yet, by ask id (`Outbox.unsentAnswers`): History says so under them.
  @Published var unsentAnswers: [String: String] = [:]
  /// A Send now is under way (`flushOutbox`): the unsent requests say "Sending…", and their Send now waits.
  @Published var outboxSending = false
  /// Diagnostics' Send diagnostics: where it stands (`DiagnosticsSend`), and the text it sent or offers to share.
  @Published var diagnostics = DiagnosticsSend.Progress()
  /// The windows' activity, by Mac, with the waiting ones from `waiting` and `snoozed`.
  @Published var working = WorkingList(rows: [], idle: 0, working: 0, reported: false)
  /// The phone's own History (newest first, from `HistoryStore`, seeded in demo mode) and the Macs' reports
  /// (`DemoData` in demo mode).
  /// What History shows: its own store (`HistoryShelf`), a year and 5,000 entries. Waiting never reads it.
  @Published var history: [HistoryEntry] = []
  /// Nothing older is left for History to read (or older than a year): no "Show older".
  @Published var historyAtEnd = true
  @Published var historyLoading = false
  let historyShelf = HistoryShelf(url: GroupFiles.historyArchive)
  /// The current read of the older requests, carried on by "Show older"; a refresh starts another from the top.
  var historyRead: (pages: any HistoryPages, scan: HistoryScan)?
  @Published var macs: [MacRecord] = []
  @Published var macsError: String?
  /// When each Mac was forgotten (`MacForget`, `forgetMac`), kept in the App Group across launches.
  var forgotten = MacForget.loaded(ForgottenMacsStore.load(), now: Date())
  /// A DEBUG build launched with `-bosunDemo`: asks, History and Macs come from `DemoData`, and
  /// nothing is written to iCloud.
  let demo = BosunConfig.demo
  /// Settings' Appearance: System (the phone's), Light or Dark; RootView sets it on the app's windows.
  @Published private(set) var appearance = Appearance.system

  init() {
    // The demo folder is fresh at each launch: seed its History once.
    if demo, !DemoLaunch.empty { HistoryStore.seedIfAbsent(DemoData.history(now: Date())) }
    if demo, let seeded = DemoLaunch.appearance { AppearanceStore.save(seeded) }
    appearance = AppearanceStore.load()
  }
  @Published var asksError: String?
  /// One short line for the default UI after a refused answer ("Already answered"); WaitingView clears it.
  @Published var notice: String?
  @Published var log: [LogLine] = []
  @Published var delay: Double = 15
  @Published var authApprove = false
  @Published var window = "orchestrator"
  /// Local tests can pretend to come from another bosun (a second Mac).
  @Published var deployment = Deployment.fallback
  @Published var lastAction = ""
  /// The last registration attempt per subscription kind ("ok" or the error).
  @Published var registration: [String: String] = [:]
  /// The card's update paths (App Group, read by the NSE).
  @Published var cardSwitches = CardSwitchStore.load()
  /// Whether this app set Siri's contact vocabulary (build 9's Reply experiment).
  @Published var vocabularySet = UserDefaults.standard.bool(forKey: "contactVocabularySet")

  // MARK: Status

  func refresh() async {
    let settings = await UNUserNotificationCenter.current().notificationSettings()
    var rows: [(String, String)] = [
      ("authorization", Self.describe(settings.authorizationStatus)),
      ("alert", Self.describe(settings.alertSetting)),
      ("sound", Self.describe(settings.soundSetting)),
      ("badge", Self.describe(settings.badgeSetting)),
      ("lockScreen", Self.describe(settings.lockScreenSetting)),
      ("notificationCenter", Self.describe(settings.notificationCenterSetting)),
      ("timeSensitive", Self.describe(settings.timeSensitiveSetting)),
      ("announcement", Self.describe(settings.announcementSetting)),
      ("directMessages", Self.describe(settings.directMessagesSetting)),
      ("scheduledDelivery", Self.describe(settings.scheduledDeliverySetting)),
      ("criticalAlert", Self.describe(settings.criticalAlertSetting)),
      ("showPreviews", "\(settings.showPreviewsSetting.rawValue)"),
      // An unsigned (demo) build has no Siri entitlement, and asking traps.
      ("siri", BosunConfig.demo ? "demo" : Self.describe(INPreferences.siriAuthorizationStatus())),
    ]
    rows.append(("cloudKitAccount", await PhoneCloud.accountStatus()))
    rows.append(("microphone", Self.describe(AVAudioApplication.shared.recordPermission)))
    rows.append(("speech", Self.describe(SFSpeechRecognizer.authorizationStatus())))
    for kind in SubscriptionKind.allCases where kind != .query {
      rows.append(("sub.\(kind.rawValue)", await PhoneCloud.registered(kind)))
      if let last = registration[kind.rawValue] { rows.append(("sub.\(kind.rawValue).last", last)) }
    }
    rows.append(("card.enabled", "\(CardControl.enabled)"))
    rows.append(("card", CardControl.seen()))
    rows.append(
      ("card.switches", "nse=\(cardSwitches.nse) bg=\(cardSwitches.bg) card=\(cardSwitches.card)"))
    rows.append(("vocabulary", vocabularySet ? "set" : "cleared"))
    rows.append(("protectedData", "\(UIApplication.shared.isProtectedDataAvailable)"))
    rows.append(("container", BosunConfig.containerID))
    rows.append(("appGroup", BosunConfig.appGroup))
    rows.append(("events", "\(EventLog.readAll().count)"))
    let seen = Set(asks.map(\.deployment) + [LatestAsk.load()?.deployment].compactMap { $0 })
    rows.append(("deploymentsSeen", seen.sorted().joined(separator: ", ")))
    rows.append(("outboxPending", "\(Outbox.pending().count)"))
    rows.append(("outboxInFlight", "\(Outbox.busy().count)"))
    rows.append(("outboxLastError", Self.describe(LastSendFailureStore.load())))
    status = rows
  }

  func requestPermissions() async {
    do {
      let ok = try await UNUserNotificationCenter.current().requestAuthorization(options: [
        .alert, .sound, .badge,
      ])
      Recorder.note("notif-auth", "granted=\(ok)", source: Source.app)
    } catch {
      Recorder.note("notif-auth", "error=\(error)", source: Source.app)
    }
    let siri = await Self.requestSiri()
    Recorder.note("siri-auth", Self.describe(siri), source: Source.app)
    let mic = await Self.requestMicrophone()
    Recorder.note("mic-auth", "granted=\(mic)", source: Source.app)
    let speech = await Self.requestSpeech()
    Recorder.note("speech-auth", Self.describe(speech), source: Source.app)
    await refresh()
  }

  /// Nonisolated on purpose: a callback closure formed inside this @MainActor class
  /// would inherit main-actor isolation, and Swift 6 traps if Intents calls it back
  /// on another thread.
  nonisolated static func requestSiri() async -> INSiriAuthorizationStatus {
    await withCheckedContinuation { (continuation: CheckedContinuation<INSiriAuthorizationStatus, Never>) in
      INPreferences.requestSiriAuthorization { continuation.resume(returning: $0) }
    }
  }

  nonisolated static func requestMicrophone() async -> Bool {
    await withCheckedContinuation { (continuation: CheckedContinuation<Bool, Never>) in
      AVAudioApplication.requestRecordPermission { continuation.resume(returning: $0) }
    }
  }

  nonisolated static func requestSpeech() async -> SFSpeechRecognizerAuthorizationStatus {
    await withCheckedContinuation { continuation in
      SFSpeechRecognizer.requestAuthorization { continuation.resume(returning: $0) }
    }
  }

  /// The default path (build 11): a database subscription on the Asks zone, or if that
  /// is refused, a record-zone subscription on it. Their alert is plain text, which the
  /// NSE may rewrite; the query subscription's localization-key alert it may not (iOS
  /// discards every NSE change to such a push), so it is gone from the app.
  func registerSubscription() async {
    if await register(.database) != nil {
      _ = await register(.zone)
    }
    await refresh()
  }

  /// One attempt, one Event. Returns nil on success, else the error.
  private func register(_ kind: SubscriptionKind) async -> String? {
    let error = await PhoneCloud.register(kind)
    let result = error ?? "ok"
    registration[kind.rawValue] = result
    lastAction = "\(kind.rawValue) subscription: \(result)"
    let outgoing = Recorder.event(
      "subscription-register", "kind=\(kind.rawValue) id=\(kind.id) result=\(result)",
      source: Source.app)
    await Recorder.upload([outgoing], source: Source.app)
    return error
  }

  /// Build 9: the background (content-available) subscription that updates the card.
  func registerSilent() async {
    _ = await register(.silent)
    await refresh()
  }

  /// Build 11: the silent subscription scoped to the Asks zone (in case `silent` covers
  /// only the default zone).
  func registerSilentAsks() async {
    _ = await register(.silentAsks)
    await refresh()
  }

  // MARK: The card

  func startCard() async {
    let result = await CardControl.start(by: "app")
    lastAction = "card: \(result)"
    let outgoing = Recorder.event(
      "la-start", "path=app result=\(result) enabled=\(CardControl.enabled) \(CardControl.census())",
      source: Source.app)
    await Recorder.upload([outgoing], source: Source.app)
    await refresh()
  }

  func endCard() async {
    let ended = await CardControl.endAll(by: "app")
    lastAction = "card: ended \(ended)"
    let outgoing = Recorder.event("la-end", "ended=\(ended) \(CardControl.census())", source: Source.app)
    await Recorder.upload([outgoing], source: Source.app)
    await refresh()
  }

  func setCardSwitches(_ switches: CardSwitches) {
    cardSwitches = switches
    CardSwitchStore.save(switches)
    Recorder.note(
      "la-switches", "nse=\(switches.nse) bg=\(switches.bg) card=\(switches.card)", source: Source.app)
  }

  // MARK: Siri vocabulary

  func setVocabulary(_ on: Bool) {
    let names = DonationVariant.vocabulary(windows: Conversations.windows() + [window])
    if on {
      INVocabulary.shared().setVocabularyStrings(NSOrderedSet(array: names), of: .contactName)
    } else {
      INVocabulary.shared().removeAllVocabularyStrings()
    }
    vocabularySet = on
    UserDefaults.standard.set(on, forKey: "contactVocabularySet")
    lastAction = on ? "vocabulary set: \(names.joined(separator: ", "))" : "vocabulary cleared"
    Recorder.note(on ? "vocab-set" : "vocab-cleared", on ? "names=\(names)" : "", source: Source.app)
  }

  // MARK: Asks

  func loadAsks() async {
    if demo {
      let now = Date()
      asks =
        DemoLaunch.empty
        ? []
        : DemoData.asks(now: now) + (DemoLaunch.proposal ? [DemoData.proposal(now: now)] : [])
          + (DemoLaunch.command ? [DemoData.command(now: now)] : [])
          + (DemoLaunch.compose ? [DemoData.composeProposal(now: now)] : [])
      if DemoLaunch.stress { asks = DemoData.stressed(asks) }
      asksError = nil
      answerDemoUnsent()
      recompute()
      return
    }
    do {
      asks = try await PhoneCloud.fetchAsks(answersGrace: nil)
      asksError = nil
      if let newest = asks.first { LatestAsk.save(newest) }
    } catch {
      asksError = String(describing: error)
    }
    recompute()
  }

  /// Waiting from the asks, History and the Macs' closed lists. Requests that expired or were closed
  /// on their Mac go to History, and their notifications are removed.
  func recompute() {
    var records = WaitingSet.records()
    if outboxSending { records.unsentTry = .sending }
    let result = WaitingRule.split(
      asks: asks, records: records, historyStartedAt: HistoryStore.startedAt(), now: Date())
    for entry in result.add {
      HistoryStore.add(entry)
      Task { await DeliveredNotifications.remove(askId: entry.askId) }
    }
    let lifecycle = HistoryStore.load()
    loadHistory()
    let now = Date()
    // The snoozes are read once: the split and `snoozes` can never disagree.
    let entries = Snoozes.current(now: now)
    let split = WaitingSet.shown(asks, entries: entries, now: now)
    // A request whose phone answer missed, or is not sent yet, is back, its answer in History notwithstanding.
    // From the lifecycle file, as the split's: History's own store never takes a request off Waiting.
    let filed = { (ask: Ask) in
      ask.missed == nil && ask.unsent == nil && lifecycle.contains { $0.askId == ask.askId }
    }
    waiting = split.shown.filter { !filed($0) }
    snoozed = split.snoozed.filter { !filed($0) }
    snoozes = entries
    unsentAnswers = Outbox.unsentAnswers()
    working = WorkingRule.list(
      macs: macs, shown: waiting, snoozed: snoozed, now: now, asksRead: asksError == nil)
  }

  /// The Macs' reports; what they closed is saved for Waiting (per Mac, from the newer of its Mac and Closes
  /// records, `ClosedSources`, as the closes push writes it), then Waiting is worked out again.
  func loadMacs() async {
    if demo {
      let demoMacs = Self.demoMacs(now: Date())
      macs = MacForget.visible(demoMacs, forgotten: forgotten)
      macsError = nil
      MissedAsksStore.save(MacRows.missedMap(demoMacs))
      SettledAsksStore.save(MacRows.settledMap(demoMacs))
      recompute()
      return
    }
    // Without the Closes records (none yet, or the type not deployed), the Mac records' lists, as before.
    async let closes = try? PhoneCloud.fetchCloses()
    do {
      let fetched = try await PhoneCloud.fetchMacs()
      macs = MacForget.visible(fetched, forgotten: forgotten)
      macsError = nil
      ClosedAsksStore.save(ClosedSources.store(macs: fetched, closes: await closes ?? []))
      MissedAsksStore.save(MacRows.missedMap(fetched))
      SettledAsksStore.save(MacRows.settledMap(fetched))
      recompute()
    } catch {
      macsError = CommandText.cloudDown
      Recorder.note("macs-load-failed", PhoneCloud.short(error), source: Source.app)
    }
  }

  /// One answer per ask in the app: a second is refused (and logged). The request leaves Waiting at once:
  /// History gets the earlier answer if it has none (an answer from before History), and the screen says so.
  func refuseSecond(_ ask: Ask) -> Bool {
    guard let earlier = AnsweredAsks.text(for: ask.askId) else { return false }
    HistoryStore.add(
      HistoryEntry(
        askId: ask.askId, deployment: ask.deployment, window: ask.window, title: ask.title,
        at: Date(), outcome: .answered(text: earlier, via: Self.earlierVia(ask.askId))))
    lastAction = "already answered \(ask.askId): \(earlier)"
    notice = Self.alreadyAnswered
    Recorder.note("answer-refused", "askId=\(ask.askId) earlier=\"\(earlier)\"", source: Source.app)
    recompute()
    return true
  }

  static let alreadyAnswered = "Already answered"

  /// How the earlier answer was given, from the log's answer line ("" when the log no longer has it).
  private static func earlierVia(_ askId: String) -> String {
    EventLog.readAll().last { $0.kind == "answer" && $0.askId == askId }?.via ?? ""
  }

  func answer(_ ask: Ask, text: String, via: String = "in-app") async {
    guard !ask.needsMac, !refuseSecond(ask) else { return }
    let outgoing = Recorder.answer(
      askId: ask.askId, text: text, via: via, source: Source.app,
      locked: !UIApplication.shared.isProtectedDataAvailable, deployment: ask.deployment,
      title: ask.title, window: ask.window)
    // The row stays in Waiting, "Not sent yet", until the upload has gone (`Ask.unsent`); the Outbox retries it.
    recompute()
    _ = await CardControl.markAnswered(askId: ask.askId, text: text, by: "app")
    if !demo { await uploadAnswer(outgoing, askId: ask.askId) }
    lastAction = "answered \(ask.askId): \(text)"
    watchAnswer(ask)
  }

  /// What I last wrote about each proposal from the phone (Other…), by ask id (PhoneModel+ProposalNotes.swift).
  @Published var proposalNotes = UserDefaults.standard.dictionary(forKey: noteKey) as? [String: String] ?? [:]

  /// A choice from the app's option list: the label, `via in-app-option-N`.
  func answerOption(_ ask: Ask, index: Int) async {
    // An ask at the Mac takes no answer from the phone, as `answer` refuses it too.
    guard !ask.needsMac, ask.options.indices.contains(index - 1), !refuseSecond(ask) else { return }
    let label = ask.options[index - 1]
    let outgoing = Recorder.answer(
      askId: ask.askId, text: label, via: ChoiceVia.inApp(index), source: Source.app,
      locked: !UIApplication.shared.isProtectedDataAvailable, deployment: ask.deployment,
      title: ask.title, window: ask.window)
    recompute()
    _ = await CardControl.markAnswered(askId: ask.askId, text: label, by: "app")
    if !demo { await uploadAnswer(outgoing, askId: ask.askId) }
    lastAction = "answered \(ask.askId): \(label)"
    watchAnswer(ask)
  }

  /// Reads the Macs again a few times after an answer (`AnswerWatch`), so a request whose answer missed comes back
  /// within seconds: the Mac record has no push. In demo mode once, at once: its Macs change only for
  /// `-bosunDemoMiss`.
  func watchAnswer(_ ask: Ask) {
    guard !demo else {
      Task { await loadMacs() }
      return
    }
    Task {
      for delay in AnswerWatch.delays {
        try? await Task.sleep(for: .seconds(delay))
        await loadMacs()
        if AnswerWatch.settled(askId: ask.askId, deployment: ask.deployment, macs: macs) { return }
      }
    }
  }

  /// A new Appearance from Settings: kept for the next launch, and shown at once (RootView applies it).
  func setAppearance(_ choice: Appearance) {
    AppearanceStore.save(choice)
    appearance = choice
  }

  func loadLog() {
    log = EventLog.readAll().reversed()
  }
}
