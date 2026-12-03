// The History file's rules, on a URL it is given (Foundation only, so the tests can use a
// temp folder): only an absent file is created; an unreadable one is never written over; one
// that does not decode is moved aside and a fresh one started.
import Foundation

enum HistoryFile {
    struct Stored: Codable, Equatable, Sendable {
        static let currentVersion = 1

        /// The file's format; a file from before the field reads as 1.
        var version = Stored.currentVersion
        var startedAt: Date
        var entries: [HistoryEntry]
    }

    enum ReadResult: Equatable, Sendable {
        case absent
        case unreadable
        case corrupt
        case ok(Stored)
    }

    static func load(at url: URL) -> ReadResult {
        guard FileManager.default.fileExists(atPath: url.path) else { return .absent }
        guard let data = try? Data(contentsOf: url) else { return .unreadable }
        guard let stored = try? JSONLines.decoder().decode(Stored.self, from: data) else { return .corrupt }
        return .ok(stored)
    }

    /// Where a file that fails to decode is kept (replacing an earlier one).
    static func corruptURL(for url: URL) -> URL {
        url.deletingLastPathComponent().appendingPathComponent("history.corrupt.json")
    }

    /// The stored History, creating the file if it is absent and starting over (the old file
    /// kept aside) if it is corrupt. nil when it is unreadable: nothing is written then.
    static func resolve(at url: URL, now: Date) -> Stored? {
        switch load(at: url) {
        case let .ok(stored): return stored
        case .unreadable: return nil
        case .absent:
            return fresh(at: url, now: now)
        case .corrupt:
            let aside = corruptURL(for: url)
            try? FileManager.default.removeItem(at: aside)
            try? FileManager.default.moveItem(at: url, to: aside)
            return fresh(at: url, now: now)
        }
    }

    /// Adds the entry unless its request already has one (the first outcome wins), then trims.
    /// An unreadable file is left alone: the answer itself is unaffected.
    static func add(_ e: HistoryEntry, at url: URL, now: Date) {
        guard var stored = resolve(at: url, now: now) else { return }
        stored.entries = HistoryRule.adding(e, to: stored.entries, now: now)
        write(stored, to: url)
    }

    private static func fresh(at url: URL, now: Date) -> Stored {
        let stored = Stored(startedAt: now, entries: [])
        write(stored, to: url)
        return stored
    }

    private static func write(_ stored: Stored, to url: URL) {
        if let data = try? JSONLines.encoder().encode(stored) {
            try? data.write(to: url, options: [.atomic])
        }
    }
}

extension HistoryFile.Stored {
    private enum CodingKeys: String, CodingKey { case version, startedAt, entries }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = try c.decodeIfPresent(Int.self, forKey: .version) ?? 1
        startedAt = try c.decode(Date.self, forKey: .startedAt)
        entries = try c.decode([HistoryEntry].self, forKey: .entries)
    }
}
