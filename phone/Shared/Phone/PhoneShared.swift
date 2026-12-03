// What the iOS app and both extensions share: the App Group log, the outbox of
// records owed to CloudKit, the locked-phone probe, the recent and latest ask caches, the
// notification categories and the communication-notification styling.
import CloudKit
import Foundation
import Intents
import UserNotifications

// MARK: - App Group files

enum GroupFiles {
    /// The App Group container, or (unsigned simulator builds, where it is nil) the
    /// process's own Application Support folder, so the code still runs.
    static var root: URL { BosunConfig.demo ? demoRoot : realRoot }

    /// Demo mode (DEBUG, `-bosunDemo`) keeps every store in a `demo/` folder beside the real
    /// ones, emptied at each launch, so no demo request ever reaches real state.
    private static let demoRoot: URL = {
        let url = realRoot.appendingPathComponent("demo", isDirectory: true)
        try? FileManager.default.removeItem(at: url)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }()

    private static var realRoot: URL {
        let fm = FileManager.default
        if !BosunConfig.appGroup.isEmpty,
           let url = fm.containerURL(forSecurityApplicationGroupIdentifier: BosunConfig.appGroup) {
            return url
        }
        let fallback = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("bosun-group-fallback", isDirectory: true)
        try? fm.createDirectory(at: fallback, withIntermediateDirectories: true)
        return fallback
    }

    static var log: URL { root.appendingPathComponent("events.jsonl") }
    static var outbox: URL { root.appendingPathComponent("outbox", isDirectory: true) }
    static var latestAsk: URL { root.appendingPathComponent("latest-ask.json") }
    static var recentAsks: URL { root.appendingPathComponent("recent-asks.json") }
    static var lockProbe: URL { root.appendingPathComponent("lock-probe.bin") }
    static var zoneToken: URL { root.appendingPathComponent("asks-zone-token.bin") }
    static var pendingAsks: URL { root.appendingPathComponent("pending-asks.json") }
    static var shownAsks: URL { root.appendingPathComponent("shown-asks.json") }
    static var conversations: URL { root.appendingPathComponent("conversations.json") }
    static var cardSwitches: URL { root.appendingPathComponent("card-switches.json") }
    static var answeredAsks: URL { root.appendingPathComponent("answered-asks.json") }
    static var history: URL { root.appendingPathComponent("history.json") }
    static var closedAsks: URL { root.appendingPathComponent("closed-asks.json") }
    static var cardSighting: URL { root.appendingPathComponent("card-sighting.json") }
    static var claims: URL { root.appendingPathComponent("claims", isDirectory: true) }
}

/// The asks this phone answered (the last 200, with the answer), from every process, so
/// the card never offers an answered ask again.
enum AnsweredAsks {
    struct Entry: Codable, Equatable, Sendable {
        var askId: String
        var text: String
    }

    private static let queue = DispatchQueue(label: "bosun.answered")

    static func load() -> [Entry] {
        (try? Data(contentsOf: GroupFiles.answeredAsks)).flatMap { try? JSONDecoder().decode([Entry].self, from: $0) } ?? []
    }

    static func ids() -> Set<String> { Set(load().map(\.askId)) }

    static func text(for askId: String) -> String? { load().last { $0.askId == askId }?.text }

    static func add(_ askId: String, text: String) {
        add([Entry(askId: askId, text: text)])
    }

    /// Several at once, in one read and one write of the file (an id's last entry wins). The ids no ask owns
    /// (empty, "none", "unknown") are skipped.
    static func add(_ entries: [Entry]) {
        let valid = entries.filter { !$0.askId.isEmpty && $0.askId != "none" && $0.askId != "unknown" }
        guard !valid.isEmpty else { return }
        queue.sync {
            var list = load()
            for e in valid {
                list.removeAll { $0.askId == e.askId }
                list.append(e)
            }
            if let data = try? JSONEncoder().encode(Array(list.suffix(200))) {
                try? data.write(to: GroupFiles.answeredAsks, options: [.atomic])
            }
        }
    }
}

/// The card's update-path switches (Status tab), read by the NSE and the app.
enum CardSwitchStore {
    static func load() -> CardSwitches {
        (try? Data(contentsOf: GroupFiles.cardSwitches)).flatMap { try? JSONDecoder().decode(CardSwitches.self, from: $0) }
            ?? CardSwitches()
    }

    static func save(_ s: CardSwitches) {
        if let data = try? JSONEncoder().encode(s) {
            try? data.write(to: GroupFiles.cardSwitches, options: [.atomic])
        }
    }
}

// MARK: - Locked-phone proxy

enum LockProbe {
    /// True when data protection is up, i.e. the phone is unlocked (or the file
    /// could not be judged). Works in extensions, where UIApplication is unavailable:
    /// a file written with complete protection cannot be read while the phone is locked.
    static func protectedDataAvailable() -> Bool {
        let url = GroupFiles.lockProbe
        let fm = FileManager.default
        if !fm.fileExists(atPath: url.path) {
            // Creating a complete-protection file only works while unlocked.
            do {
                try Data("probe".utf8).write(to: url, options: [.completeFileProtection])
                return true
            } catch {
                return false
            }
        }
        return (try? Data(contentsOf: url)) != nil
    }
}

// MARK: - The log

enum EventLog {
    private static let queue = DispatchQueue(label: "bosun.eventlog")

    static func append(_ line: LogLine) {
        guard let text = try? JSONLines.line(line) else { return }
        let data = Data((text + "\n").utf8)
        queue.sync {
            let url = GroupFiles.log
            if !FileManager.default.fileExists(atPath: url.path) {
                FileManager.default.createFile(atPath: url.path, contents: nil)
            }
            // One write with O_APPEND: lines from the app and the extensions interleave
            // whole, not torn (small writes to a local file are atomic).
            guard let h = try? FileHandle(forWritingTo: url) else { return }
            defer { try? h.close() }
            _ = try? h.seekToEnd()
            try? h.write(contentsOf: data)
        }
    }

    static func readAll() -> [LogLine] {
        guard let text = try? String(contentsOf: GroupFiles.log, encoding: .utf8) else { return [] }
        return JSONLines.decodeAll(LogLine.self, from: text)
    }
}

// MARK: - The outbox and the recorder

enum Outbox {
    static func file(for o: Outgoing) -> URL {
        GroupFiles.outbox.appendingPathComponent(o.recordName + ".json")
    }

    /// One file per record, written before the save and removed after a confirmed one,
    /// so an extension killed mid-upload leaves it for the app to send later.
    static func enqueue(_ o: Outgoing) {
        try? FileManager.default.createDirectory(at: GroupFiles.outbox, withIntermediateDirectories: true)
        if let data = try? JSONLines.encoder().encode(o) {
            try? data.write(to: file(for: o), options: [.atomic])
        }
    }

    static func pending() -> [Outgoing] {
        let urls = (try? FileManager.default.contentsOfDirectory(at: GroupFiles.outbox, includingPropertiesForKeys: nil)) ?? []
        let d = JSONLines.decoder()
        return urls.filter { $0.pathExtension == "json" }.compactMap { url in
            (try? Data(contentsOf: url)).flatMap { try? d.decode(Outgoing.self, from: $0) }
        }
    }

    /// Saves one record. Returns nil on success, else the error's description.
    static func send(_ o: Outgoing) async -> String? {
        guard !BosunConfig.containerID.isEmpty else { return "no BosunContainerID in Info.plist" }
        let db = CKContainer(identifier: BosunConfig.containerID).privateCloudDatabase
        do {
            _ = try await db.save(RecordCodec.record(o))
            try? FileManager.default.removeItem(at: file(for: o))
            return nil
        } catch let error as CKError where error.code == .serverRecordChanged {
            // Already saved by an earlier attempt whose reply was lost: done.
            try? FileManager.default.removeItem(at: file(for: o))
            return nil
        } catch let error as CKError where error.code == .invalidArguments {
            // Production refuses fields its schema lacks: an Answer's `deployment` until the
            // build 5 schema is deployed. Save it without, so answers still flow.
            guard case .answer(let a) = o else { return String(describing: error) }
            do {
                _ = try await db.save(RecordCodec.legacyRecord(a))
                try? FileManager.default.removeItem(at: file(for: o))
                let e = Event(id: UUID().uuidString, name: "answer-saved-legacy",
                              detail: "\(a.id) without deployment=\(a.deployment): \(error.localizedDescription)",
                              at: Date(), source: "outbox", locked: !LockProbe.protectedDataAvailable())
                EventLog.append(LogLine(event: e))
                return nil
            } catch {
                return String(describing: error)
            }
        } catch {
            return String(describing: error)
        }
    }

    /// Retries everything pending. Returns (sent, failed).
    static func flush() async -> (Int, Int) {
        var sent = 0, failed = 0
        for o in pending() {
            if await send(o) == nil { sent += 1 } else { failed += 1 }
        }
        return (sent, failed)
    }
}

enum Source {
    static let app = "app"
    static let intents = "intents"
    static let notify = "notify"
    static let widget = "widget"
}

enum Recorder {
    /// Writes the Event to the App Group log and the outbox, and returns it; call
    /// `upload` to try CloudKit now.
    @discardableResult
    static func event(_ name: String, _ detail: String = "", source: String, locked: Bool? = nil) -> Outgoing {
        let e = Event(id: UUID().uuidString, name: name, detail: detail, at: Date(), source: source,
                      locked: locked ?? !LockProbe.protectedDataAvailable())
        EventLog.append(LogLine(event: e))
        let o = Outgoing.event(e)
        Outbox.enqueue(o)
        return o
    }

    /// An Event that is not part of a batch the caller uploads: logged, queued, and sent
    /// to CloudKit in the background right away (best effort; the outbox keeps it).
    static func note(_ name: String, _ detail: String = "", source: String, locked: Bool? = nil) {
        let o = event(name, detail, source: source, locked: locked)
        Task.detached { await upload([o], source: source) }
    }

    @discardableResult
    static func answer(askId: String, text: String, via: String, source: String, locked: Bool? = nil,
                       deployment: String = Deployment.fallback, title: String = "", window: String = "")
        -> Outgoing
    {
        let a = Answer(id: UUID().uuidString, askId: askId, text: text, via: via, at: Date(),
                       locked: locked ?? !LockProbe.protectedDataAvailable(), source: source,
                       deployment: Deployment.clean(deployment))
        // Queued first: a process killed after this still sends the answer (the app flushes the outbox).
        // Only then is it recorded as answered (which takes the request out of Waiting and refuses a
        // second answer) and its notification cleared, so nothing says "answered" for an answer never queued.
        let o = Outgoing.answer(a)
        Outbox.enqueue(o)
        EventLog.append(LogLine(answer: a))
        AnsweredAsks.add(askId, text: text)
        // The ids AnsweredAsks ignores (no ask at hand) have nothing to record or clear.
        if !askId.isEmpty, askId != "none", askId != "unknown" {
            HistoryStore.add(HistoryEntry(askId: askId, deployment: a.deployment, window: window, title: title,
                                          at: Date(), outcome: .answered(text: text, via: via)))
            Task { await DeliveredNotifications.remove(askId: askId) }
        }
        return o
    }

    /// Best effort: logs a failure as an Event (which stays local; the app retries
    /// both from the outbox when it next runs).
    static func upload(_ items: [Outgoing], source: String) async {
        for o in items {
            if let err = await Outbox.send(o) {
                let e = Event(id: UUID().uuidString, name: "upload-failed", detail: "\(o.recordName): \(err)",
                              at: Date(), source: source, locked: !LockProbe.protectedDataAvailable())
                EventLog.append(LogLine(event: e))
            }
        }
    }
}

// MARK: - Recent requests

/// The one fetch of recent requests that Waiting, the card and Siri all read (`CloudAsks.recent`), so the
/// badge, the card and "what does bosun need" count the same set. Logs a fetch that hit its cap or fell
/// back to the unfiltered query, or whose read of the Answers failed, came late or hit its cap. The caller checks
/// there is a container (the widget and demo mode have none).
enum RecentAsks {
    /// `answersGrace`: nil for the app's own Waiting load (the Answers awaited in full), a short wait (0.3 s) for
    /// every time-limited caller (the card, Siri), so the Answers never cost them the asks (`CloudAsks.recent`).
    static func fetch(_ db: CKDatabase, source: String, answersGrace: TimeInterval?) async throws -> [Ask] {
        let r = try await CloudAsks.recent(db, now: Date(), answersGrace: answersGrace)
        if r.capped || r.fallback != nil || r.answersNote != nil {
            let detail = ["kept=\(r.asks.count)", "capped=\(r.capped)", "cap=\(CloudAsks.recentCap)",
                          "path=\(r.fallback == nil ? "filtered" : "fallback")", r.fallback, r.answersNote]
            Recorder.note("asks-fetch", detail.compactMap { $0 }.joined(separator: " "), source: source)
        }
        adopt(r.answers, fetched: r.asks, source: source)
        RecentAsksCache.save(r.asks)
        return r.asks
    }

    /// Answers given on any device signed in to this Apple ID (an older build, another phone) count as answered
    /// here too, for the requests this fetch found that this phone has not finished (neither in AnsweredAsks nor
    /// in History). Each goes into AnsweredAsks (one write), so every reader of the waiting set (the app's list,
    /// the card, Siri) drops its request with no change to `WaitingRule`; into History, with the answer's own time
    /// and via, so it leaves Waiting with a trace; and its delivered notifications are removed, as
    /// `Recorder.answer` does. One `answers-adopted` note when any were adopted.
    private static func adopt(_ cloud: [String: Answer], fetched: [Ask], source: String) {
        let done = AnsweredAsks.ids().union(HistoryStore.load().map(\.askId))
        let adopted = AnswerAdoption.toAdopt(cloud: cloud, fetched: fetched, done: done)
        guard !adopted.isEmpty else { return }
        AnsweredAsks.add(adopted.map { AnsweredAsks.Entry(askId: $0.ask.askId, text: $0.answer.text) })
        for a in adopted {
            HistoryStore.add(AnswerAdoption.historyEntry(a.ask, a.answer))
            let askId = a.ask.askId
            Task { await DeliveredNotifications.remove(askId: askId) }
        }
        Recorder.note("answers-adopted", "count=\(adopted.count)", source: source)
    }
}

// MARK: - Recent and latest ask caches

/// The last successful `RecentAsks.fetch` (every request in the window, before the Waiting rule), so the card's
/// Next and its count have the waiting list at hand without the network (`CardControl.knownAsks`): a card
/// button runs with seconds to spare. Written whole on every success, an empty one too.
enum RecentAsksCache {
    static func save(_ asks: [Ask]) {
        if let data = try? JSONLines.encoder().encode(asks) {
            try? data.write(to: GroupFiles.recentAsks, options: [.atomic])
        }
    }

    static func load() -> [Ask] {
        (try? Data(contentsOf: GroupFiles.recentAsks)).flatMap { try? JSONLines.decoder().decode([Ask].self, from: $0) }
            ?? []
    }
}

enum LatestAsk {
    /// Keeps whichever ask is newer: a lagging CKQuery must not replace the one the
    /// extension just cached from a push.
    static func save(_ ask: Ask) {
        guard PendingPick.newer(load(), ask) == ask else { return }
        if let data = try? JSONLines.encoder().encode(ask) {
            try? data.write(to: GroupFiles.latestAsk, options: [.atomic])
        }
    }

    static func load() -> Ask? {
        (try? Data(contentsOf: GroupFiles.latestAsk)).flatMap { try? JSONLines.decoder().decode(Ask.self, from: $0) }
    }
}

// MARK: - Notification categories and actions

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
        [make(AskCategory.decide, authApprove: false), make(AskCategory.decideAuth, authApprove: true),
         choice(AskCategory.choice, recommended: true), choice(AskCategory.choiceNoRecommendation, recommended: false)]
    }

    /// Two fixed categories for choice asks (build 10): no per-option buttons, since action
    /// titles are fixed when a category is registered.
    private static func choice(_ id: String, recommended: Bool) -> UNNotificationCategory {
        let use = UNNotificationAction(identifier: ActionID.useRecommended, title: "Use recommended", options: [])
        let choose = UNNotificationAction(identifier: ActionID.choose, title: "Choose…", options: [.foreground])
        let voice = UNNotificationAction(identifier: ActionID.voice, title: "Answer by voice", options: [.foreground])
        return UNNotificationCategory(identifier: id, actions: recommended ? [use, choose, voice] : [choose, voice],
                                      intentIdentifiers: [], options: [.customDismissAction])
    }

    private static func make(_ id: String, authApprove: Bool) -> UNNotificationCategory {
        let approve = UNNotificationAction(identifier: ActionID.approve, title: "Approve",
                                           options: authApprove ? [.authenticationRequired] : [])
        let deny = UNNotificationAction(identifier: ActionID.deny, title: "Deny", options: [.destructive])
        let reply = UNTextInputNotificationAction(identifier: ActionID.reply, title: "Reply", options: [],
                                                  textInputButtonTitle: "Send", textInputPlaceholder: "Answer bosun")
        // Opens the app on the ask's answer screen, listening at once.
        let voice = UNNotificationAction(identifier: ActionID.voice, title: "Answer by voice", options: [.foreground])
        // `.allowAnnouncement` is deprecated and ignored since iOS 15 ("Announcement
        // option is ignored" in the SDK), so it is not set.
        return UNNotificationCategory(identifier: id, actions: [approve, deny, reply, voice], intentIdentifiers: [],
                                      options: [.customDismissAction])
    }
}

// MARK: - Presentation by variant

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
    static func apply(_ variant: Variant, window: String, deployment: String = Deployment.fallback,
                      donation: DonationVariant = .v1, to content: UNMutableNotificationContent)
        async -> (content: UNNotificationContent, failure: String?)
    {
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
    static func messageIntent(window: String, deployment: String, donation: DonationVariant, body: String)
        -> INSendMessageIntent
    {
        let conversation = conversationID(window: window, deployment: deployment)
        let handle = donation == .email
            ? INPersonHandle(value: DonationVariant.emailHandle(window: window), type: .emailAddress)
            : INPersonHandle(value: conversation, type: .unknown)
        let sender = INPerson(personHandle: handle, nameComponents: nil,
                              displayName: senderName(window: window, deployment: deployment),
                              image: nil, contactIdentifier: nil, customIdentifier: conversation)
        var recipients: [INPerson]?
        if donation == .me {
            recipients = [INPerson(personHandle: INPersonHandle(value: "me", type: .unknown), nameComponents: nil,
                                   displayName: "Me", image: nil, contactIdentifier: nil, customIdentifier: "me",
                                   isMe: true)]
        }
        let group = donation == .group ? INSpeakableString(spokenPhrase: "bosun") : nil
        return INSendMessageIntent(recipients: recipients, outgoingMessageType: .outgoingMessageText,
                                   content: body, speakableGroupName: group,
                                   conversationIdentifier: conversation, serviceName: nil,
                                   sender: sender, attachments: nil)
    }

    private static func communication(window: String, deployment: String, donation: DonationVariant,
                                      content: UNMutableNotificationContent)
        async -> (content: UNNotificationContent, failure: String?)
    {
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

// MARK: - Asks zone changes (the database/zone subscription path)

enum ZoneFetchError: Error, CustomStringConvertible {
    case timeout
    case zoneNotFound
    case other(String)

    var description: String {
        switch self {
        case .timeout: return "timeout"
        case .zoneNotFound: return "zoneNotFound"
        case .other(let s): return s
        }
    }
}

/// Fetches the Asks zone's changes since the token kept in the App Group, and picks the
/// Ask to show. Fetches run one at a time per process (a FIFO lock: an actor alone is
/// re-entrant at every await), so two pushes never read the same token or overwrite each
/// other's pending asks. A fetch that outlives its caller's timeout keeps the lock until
/// it finishes.
actor AsksZoneChanges {
    static let shared = AsksZoneChanges()
    private var busy = false
    private var waiters: [CheckedContinuation<Void, Never>] = []

    private func acquire() async {
        if busy {
            await withCheckedContinuation { waiters.append($0) }
        } else {
            busy = true
        }
    }

    private func release() {
        if waiters.isEmpty {
            busy = false
        } else {
            waiters.removeFirst().resume()
        }
    }

    private func serializedFetch() async -> Result<[Ask], ZoneFetchError> {
        await acquire()
        defer { release() }
        return await Self.fetchNew()
    }

    /// The newest unshown Ask (nil: nothing new, a coalesced or duplicate push), and how
    /// many stay pending.
    func next(timeout: Double) async -> Result<(Ask?, Int), ZoneFetchError> {
        let fetched: Result<[Ask], ZoneFetchError>? = await withTimeout(timeout) {
            await AsksZoneChanges.shared.serializedFetch()
        }
        guard let fetched else { return .failure(.timeout) }
        switch fetched {
        case .failure(let e):
            return .failure(e)
        case .success:
            let (next, left) = PendingPick.take(pending: PendingStore.load(), new: [], now: Date(),
                                                shown: ShownAsks.load())
            PendingStore.save(left)
            if let next { ShownAsks.add(next.askId) }
            return .success((next, left.count))
        }
    }

    /// Adds every new Ask to the pending store before saving the token, so a fetch that
    /// finishes after the caller's timeout still counts.
    private static func fetchNew() async -> Result<[Ask], ZoneFetchError> {
        guard !BosunConfig.containerID.isEmpty else { return .failure(.other("no BosunContainerID")) }
        let db = CKContainer(identifier: BosunConfig.containerID).privateCloudDatabase
        var token = ZoneToken.load()
        var asks: [Ask] = []
        var retriedExpired = false
        while true {
            do {
                let changes = try await db.recordZoneChanges(inZoneWith: AsksZone.id, since: token)
                for (_, result) in changes.modificationResultsByID {
                    if let mod = try? result.get(), let ask = RecordCodec.ask(mod.record) { asks.append(ask) }
                }
                PendingStore.save(PendingStore.load() + asks)
                asks = []
                ZoneToken.save(changes.changeToken)
                token = changes.changeToken
                if !changes.moreComing { return .success([]) }
            } catch let e as CKError where e.code == .changeTokenExpired && !retriedExpired {
                retriedExpired = true
                token = nil
                ZoneToken.save(nil)
            } catch let e as CKError where e.code == .zoneNotFound {
                return .failure(.zoneNotFound)
            } catch {
                return .failure(.other(String(describing: error)))
            }
        }
    }
}

enum ZoneToken {
    static func load() -> CKServerChangeToken? {
        guard let data = try? Data(contentsOf: GroupFiles.zoneToken) else { return nil }
        return try? NSKeyedUnarchiver.unarchivedObject(ofClass: CKServerChangeToken.self, from: data)
    }

    static func save(_ token: CKServerChangeToken?) {
        guard let token else {
            try? FileManager.default.removeItem(at: GroupFiles.zoneToken)
            return
        }
        if let data = try? NSKeyedArchiver.archivedData(withRootObject: token, requiringSecureCoding: true) {
            try? data.write(to: GroupFiles.zoneToken, options: [.atomic])
        }
    }
}

enum PendingStore {
    static func load() -> [Ask] {
        (try? Data(contentsOf: GroupFiles.pendingAsks)).flatMap { try? JSONLines.decoder().decode([Ask].self, from: $0) } ?? []
    }

    static func save(_ asks: [Ask]) {
        var byId: [String: Ask] = [:]
        for a in asks { byId[a.askId] = a }
        if let data = try? JSONLines.encoder().encode(Array(byId.values)) {
            try? data.write(to: GroupFiles.pendingAsks, options: [.atomic])
        }
    }
}

// MARK: - Which asks were shown, and which conversation is which deployment's

/// Ask ids a notification already showed (the last 100), so the database/zone path does
/// not show again what the query path showed.
enum ShownAsks {
    static func load() -> Set<String> {
        Set((try? Data(contentsOf: GroupFiles.shownAsks)).flatMap { try? JSONDecoder().decode([String].self, from: $0) } ?? [])
    }

    static func add(_ askId: String) {
        guard askId != "unknown" else { return }
        var list = (try? Data(contentsOf: GroupFiles.shownAsks)).flatMap { try? JSONDecoder().decode([String].self, from: $0) } ?? []
        list.removeAll { $0 == askId }
        list.append(askId)
        if let data = try? JSONEncoder().encode(Array(list.suffix(100))) {
            try? data.write(to: GroupFiles.shownAsks, options: [.atomic])
        }
    }
}

/// The latest Ask per Siri conversation, so a Reply (which names only the conversation)
/// is filed against the right ask and deployment.
enum Conversations {
    static func remember(_ ask: Ask) {
        var all = load()
        all[Styler.conversationID(window: ask.window, deployment: ask.deployment)] = ask
        if let data = try? JSONLines.encoder().encode(all) {
            try? data.write(to: GroupFiles.conversations, options: [.atomic])
        }
    }

    static func ask(for conversation: String) -> Ask? {
        load()[conversation]
    }

    /// The latest ask of the conversation whose window's email handle (the `email`
    /// donation's sender) is among `handles`.
    static func ask(emailHandle handles: [String]) -> Ask? {
        let wanted = Set(handles.map { $0.lowercased() })
        return load().values.filter { wanted.contains(DonationVariant.emailHandle(window: $0.window)) }
            .max { $0.sentAt < $1.sentAt }
    }

    /// The latest ask of every conversation.
    static func all() -> [Ask] {
        Array(load().values)
    }

    /// The windows seen in any conversation (for Siri's vocabulary).
    static func windows() -> [String] {
        Set(load().values.map(\.window)).sorted()
    }

    private static func load() -> [String: Ask] {
        (try? Data(contentsOf: GroupFiles.conversations))
            .flatMap { try? JSONLines.decoder().decode([String: Ask].self, from: $0) } ?? [:]
    }
}
