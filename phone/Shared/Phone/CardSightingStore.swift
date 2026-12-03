// The last sighting of the Live Activity card (App Group card-sighting.json): written by the
// app whenever it sees a live card, cleared whenever it sees none, read by the NSE to decide
// whether card mode may quieten a notification. The rule itself is `CardSighting.after`.
import Foundation

enum CardSightingStore {
    private static let queue = DispatchQueue(label: "bosun.cardsighting")

    /// nil when there is none or the file cannot be read: card mode then acts as off.
    static func load() -> CardSighting? {
        queue.sync {
            (try? Data(contentsOf: GroupFiles.cardSighting)).flatMap { try? JSONDecoder().decode(CardSighting.self, from: $0) }
        }
    }

    static func saw(activityId: String, now: Date) {
        queue.sync {
            let previous = (try? Data(contentsOf: GroupFiles.cardSighting))
                .flatMap { try? JSONDecoder().decode(CardSighting.self, from: $0) }
            let next = CardSighting.after(saw: activityId, now: now, previous: previous)
            if let data = try? JSONEncoder().encode(next) {
                try? data.write(to: GroupFiles.cardSighting, options: [.atomic])
            }
        }
    }

    /// The app observed that no card is running (`activityId`: only if the sighting is of that card,
    /// when one card ended and a newer one may already be sighted).
    static func clear(activityId: String? = nil) {
        queue.sync {
            if let id = activityId {
                let current = (try? Data(contentsOf: GroupFiles.cardSighting))
                    .flatMap { try? JSONDecoder().decode(CardSighting.self, from: $0) }
                if let current, current.activityId != id { return }
            }
            try? FileManager.default.removeItem(at: GroupFiles.cardSighting)
        }
    }
}

/// Who alerts for a request in card mode: the first to claim (`ClaimDirectory`, in the App Group).
enum CardClaims {
    private static var directory: ClaimDirectory { ClaimDirectory(url: GroupFiles.claims) }

    static func claim(askId: String, by who: Claimant) -> ClaimResult {
        directory.claim(askId: askId, by: who, now: Date())
    }

    static func claimant(askId: String) -> Claimant? { directory.claimant(askId: askId) }

    @discardableResult
    static func mark(askId: String, as stage: Claimant) -> Bool { directory.mark(askId: askId, as: stage) }
}

/// The Waiting set, the one the badge, the card and Siri count (spec, Waiting).
enum WaitingSet {
    static func of(_ asks: [Ask], now: Date = Date()) -> [Ask] {
        WaitingRule.split(asks: asks, history: HistoryStore.load(), answered: AnsweredAsks.ids(),
                          closed: ClosedAsksStore.load(), historyStartedAt: HistoryStore.startedAt(), now: now).waiting
    }

    /// True when the request has left Waiting: answered (in History or AnsweredAsks) or dismissed, closed by
    /// its Mac, or too old.
    static func isGone(askId: String, deployment: String, sentAt: Date, now: Date = Date()) -> Bool {
        WaitingRule.isGone(askId: askId, deployment: deployment, sentAt: sentAt, history: HistoryStore.load(),
                           answered: AnsweredAsks.ids(), closed: ClosedAsksStore.load(), now: now)
    }
}
