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
    /// What is waiting for an answer (newest first) and the same by Mac; from `WaitingRule`.
    @Published var waiting: [Ask] = []
    @Published var groups: [(deployment: String, asks: [Ask])] = []
    /// The phone's own History (newest first, from `HistoryStore`, seeded in demo mode) and the Macs' reports
    /// (`DemoData` in demo mode).
    @Published var history: [HistoryEntry] = []
    @Published var macs: [MacRecord] = []
    @Published var macsError: String?
    /// A DEBUG build launched with `-bosunDemo`: asks, History and Macs come from `DemoData`, and
    /// nothing is written to iCloud.
    let demo = BosunConfig.demo

    init() {
        // The demo folder is fresh at each launch: seed its History once.
        if demo { HistoryStore.seedIfAbsent(DemoData.history(now: Date())) }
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
        let s = await UNUserNotificationCenter.current().notificationSettings()
        var rows: [(String, String)] = [
            ("authorization", Self.describe(s.authorizationStatus)),
            ("alert", Self.describe(s.alertSetting)),
            ("sound", Self.describe(s.soundSetting)),
            ("badge", Self.describe(s.badgeSetting)),
            ("lockScreen", Self.describe(s.lockScreenSetting)),
            ("notificationCenter", Self.describe(s.notificationCenterSetting)),
            ("timeSensitive", Self.describe(s.timeSensitiveSetting)),
            ("announcement", Self.describe(s.announcementSetting)),
            ("directMessages", Self.describe(s.directMessagesSetting)),
            ("scheduledDelivery", Self.describe(s.scheduledDeliverySetting)),
            ("criticalAlert", Self.describe(s.criticalAlertSetting)),
            ("showPreviews", "\(s.showPreviewsSetting.rawValue)"),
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
        rows.append(("card.switches", "nse=\(cardSwitches.nse) bg=\(cardSwitches.bg)"))
        rows.append(("vocabulary", vocabularySet ? "set" : "cleared"))
        rows.append(("protectedData", "\(UIApplication.shared.isProtectedDataAvailable)"))
        rows.append(("container", BosunConfig.containerID))
        rows.append(("appGroup", BosunConfig.appGroup))
        rows.append(("events", "\(EventLog.readAll().count)"))
        let seen = Set(asks.map(\.deployment) + [LatestAsk.load()?.deployment].compactMap { $0 })
        rows.append(("deploymentsSeen", seen.sorted().joined(separator: ", ")))
        rows.append(("outboxPending", "\(Outbox.pending().count)"))
        status = rows
    }

    func requestPermissions() async {
        do {
            let ok = try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge])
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
        await withCheckedContinuation { (c: CheckedContinuation<INSiriAuthorizationStatus, Never>) in
            INPreferences.requestSiriAuthorization { c.resume(returning: $0) }
        }
    }

    nonisolated static func requestMicrophone() async -> Bool {
        await withCheckedContinuation { (c: CheckedContinuation<Bool, Never>) in
            AVAudioApplication.requestRecordPermission { c.resume(returning: $0) }
        }
    }

    nonisolated static func requestSpeech() async -> SFSpeechRecognizerAuthorizationStatus {
        await withCheckedContinuation { (c: CheckedContinuation<SFSpeechRecognizerAuthorizationStatus, Never>) in
            SFSpeechRecognizer.requestAuthorization { c.resume(returning: $0) }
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
        let o = Recorder.event("subscription-register", "kind=\(kind.rawValue) id=\(kind.id) result=\(result)",
                               source: Source.app)
        await Recorder.upload([o], source: Source.app)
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
        let o = Recorder.event("la-start", "path=app result=\(result) enabled=\(CardControl.enabled) \(CardControl.census())",
                               source: Source.app)
        await Recorder.upload([o], source: Source.app)
        await refresh()
    }

    func endCard() async {
        let n = await CardControl.endAll(by: "app")
        lastAction = "card: ended \(n)"
        let o = Recorder.event("la-end", "ended=\(n) \(CardControl.census())", source: Source.app)
        await Recorder.upload([o], source: Source.app)
        await refresh()
    }

    func setCardSwitches(_ s: CardSwitches) {
        cardSwitches = s
        CardSwitchStore.save(s)
        Recorder.note("la-switches", "nse=\(s.nse) bg=\(s.bg)", source: Source.app)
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

    func flushOutbox() async {
        let (sent, failed) = await Outbox.flush()
        lastAction = "outbox: sent \(sent), failed \(failed)"
        await refresh()
    }

    // MARK: Local test notifications

    /// A local choice ask (build 10), presented as the NSE presents a pushed one.
    func scheduleChoice(recommended: Int?) async {
        await scheduleLocal(.active, options: ["Retry in the client", "Retry in the queue", "Wait for the fix"],
                            recommended: recommended)
    }

    func scheduleLocal(_ variant: Variant, donation: DonationVariant = .v1, options: [String] = [],
                       recommended: Int? = nil) async {
        let suffix = donation == .v1 ? "" : "-\(donation.rawValue)"
        let kind = options.isEmpty ? variant.rawValue : "choice\(recommended.map { "-rec\($0)" } ?? "")"
        let askId = "local-\(kind)\(suffix)-\(Int(Date().timeIntervalSince1970))"
        let category = Choice.category(options: options, recommended: recommended)
            ?? (authApprove ? AskCategory.decideAuth : AskCategory.decide)
        let content = UNMutableNotificationContent()
        content.title = options.isEmpty ? "bosun: \(variant.rawValue) test" : "The upload test is flaky"
        let askBody = options.isEmpty ? "Approve the deploy of PR 12 to staging? (local \(variant.rawValue), \(window))"
            : "How should the retry work? (local choice, \(window))"
        content.body = Choice.body(askBody, options: options, recommended: recommended)
        content.sound = .default
        content.categoryIdentifier = category
        let deployment = Deployment.clean(self.deployment)
        var info: [String: Any] = ["askId": askId, "variant": variant.rawValue, "window": window,
                                   "deployment": deployment, "donation": donation.rawValue]
        if !options.isEmpty {
            info["options"] = options
            info["recommended"] = recommended ?? 0
        }
        content.userInfo = info
        content.threadIdentifier = Styler.conversationID(window: window, deployment: deployment)
        let (styled, failure) = await Styler.apply(variant, window: window, deployment: deployment,
                                                   donation: donation, to: content)
        if let failure {
            Recorder.note("style-failed", "local \(variant.rawValue): \(failure)", source: Source.app)
        }
        let ask = Ask(askId: askId, title: options.isEmpty ? content.title : "The upload test is flaky",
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
            Recorder.note("local-scheduled", "\(askId) category=\(category) delay=\(Int(delay)) donation=\(donation.rawValue)",
                          source: Source.app)
        } catch {
            lastAction = "schedule failed: \(error.localizedDescription)"
            Recorder.note("local-failed", "\(askId): \(error)", source: Source.app)
        }
    }

    // MARK: Asks

    func loadAsks() async {
        if demo {
            asks = DemoData.asks(now: Date())
            asksError = nil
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

    func loadHistory() {
        history = HistoryStore.load()
    }

    /// Waiting from the asks, History and the Macs' closed lists. Requests that expired or were closed
    /// on their Mac go to History, and their notifications are removed.
    func recompute() {
        let result = WaitingRule.split(asks: asks, history: HistoryStore.load(), answered: AnsweredAsks.ids(),
                                       closed: ClosedAsksStore.load(), historyStartedAt: HistoryStore.startedAt(),
                                       now: Date())
        for entry in result.add {
            HistoryStore.add(entry)
            Task { await DeliveredNotifications.remove(askId: entry.askId) }
        }
        history = HistoryStore.load()
        waiting = result.waiting.filter { ask in !history.contains { $0.askId == ask.askId } }
        groups = WaitingRule.groups(waiting)
    }

    /// The owner swipes a request away: History says "dismissed" and its notifications go.
    func dismiss(_ ask: Ask) {
        HistoryStore.add(HistoryEntry(askId: ask.askId, deployment: ask.deployment, window: ask.window,
                                      title: ask.title, at: Date(), outcome: .dismissed))
        Task { await DeliveredNotifications.remove(askId: ask.askId) }
        recompute()
    }

    /// The Macs' reports; what they closed is saved for Waiting (the union of their lists), then Waiting
    /// is worked out again.
    func loadMacs() async {
        if demo {
            macs = DemoData.macs(now: Date())
            macsError = nil
            return
        }
        do {
            let fetched = try await PhoneCloud.fetchMacs()
            macs = fetched
            macsError = nil
            ClosedAsksStore.save(MacRows.closedMap(fetched))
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
        HistoryStore.add(HistoryEntry(askId: ask.askId, deployment: ask.deployment, window: ask.window, title: ask.title,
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
        guard !refuseSecond(ask) else { return }
        let o = Recorder.answer(askId: ask.askId, text: text, via: via, source: Source.app,
                                locked: !UIApplication.shared.isProtectedDataAvailable, deployment: ask.deployment,
                                title: ask.title, window: ask.window)
        // The row leaves Waiting now, not after the upload: the Outbox retries delivery.
        recompute()
        _ = await CardControl.markAnswered(askId: ask.askId, text: text, by: "app")
        if !demo { await Recorder.upload([o], source: Source.app) }
        lastAction = "answered \(ask.askId): \(text)"
    }

    /// A choice from the app's option list: the label, `via in-app-option-N`.
    func answerOption(_ ask: Ask, index: Int) async {
        guard ask.options.indices.contains(index - 1), !refuseSecond(ask) else { return }
        let label = ask.options[index - 1]
        let o = Recorder.answer(askId: ask.askId, text: label, via: ChoiceVia.inApp(index), source: Source.app,
                                locked: !UIApplication.shared.isProtectedDataAvailable, deployment: ask.deployment,
                                title: ask.title, window: ask.window)
        recompute()
        _ = await CardControl.markAnswered(askId: ask.askId, text: label, by: "app")
        if !demo { await Recorder.upload([o], source: Source.app) }
        lastAction = "answered \(ask.askId): \(label)"
    }

    func loadLog() {
        log = EventLog.readAll().reversed()
    }

    // MARK: Descriptions

    static func describe(_ s: UNAuthorizationStatus) -> String {
        switch s {
        case .notDetermined: return "notDetermined"
        case .denied: return "denied"
        case .authorized: return "authorized"
        case .provisional: return "provisional"
        case .ephemeral: return "ephemeral"
        @unknown default: return "unknown(\(s.rawValue))"
        }
    }

    static func describe(_ s: UNNotificationSetting) -> String {
        switch s {
        case .notSupported: return "notSupported"
        case .disabled: return "disabled"
        case .enabled: return "enabled"
        @unknown default: return "unknown(\(s.rawValue))"
        }
    }

    static func describe(_ s: AVAudioApplication.recordPermission) -> String {
        switch s {
        case .undetermined: return "undetermined"
        case .denied: return "denied"
        case .granted: return "granted"
        @unknown default: return "unknown(\(s.rawValue))"
        }
    }

    static func describe(_ s: SFSpeechRecognizerAuthorizationStatus) -> String {
        switch s {
        case .notDetermined: return "notDetermined"
        case .denied: return "denied"
        case .restricted: return "restricted"
        case .authorized: return "authorized"
        @unknown default: return "unknown(\(s.rawValue))"
        }
    }

    static func describe(_ s: INSiriAuthorizationStatus) -> String {
        switch s {
        case .notDetermined: return "notDetermined"
        case .restricted: return "restricted"
        case .denied: return "denied"
        case .authorized: return "authorized"
        @unknown default: return "unknown(\(s.rawValue))"
        }
    }
}
