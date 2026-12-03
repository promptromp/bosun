// The phone's own History of requests (App Group history.json), bounded by HistoryRule.
// The app and both extensions may write, so every read-modify-write runs in the queue; the
// file rules are `HistoryFile`'s.
import Foundation

enum HistoryStore {
    private static let queue = DispatchQueue(label: "bosun.history")

    static func load() -> [HistoryEntry] {
        queue.sync { HistoryFile.resolve(at: GroupFiles.history, now: Date())?.entries ?? [] }
    }

    /// When History began on this phone: written once, on first use, and never changed.
    /// (Now, unwritten, while the file cannot be read.)
    static func startedAt() -> Date {
        queue.sync { HistoryFile.resolve(at: GroupFiles.history, now: Date())?.startedAt ?? Date() }
    }

    /// Adds the entry unless its request already has one (the first outcome wins), then trims.
    static func add(_ e: HistoryEntry) {
        queue.sync { HistoryFile.add(e, at: GroupFiles.history, now: Date()) }
    }

    /// Demo launch: seeds the demo History when the demo folder is fresh (no file yet).
    static func seedIfAbsent(_ entries: [HistoryEntry]) {
        queue.sync {
            guard HistoryFile.load(at: GroupFiles.history) == .absent else { return }
            let now = Date()
            for e in entries { HistoryFile.add(e, at: GroupFiles.history, now: now) }
        }
    }
}
