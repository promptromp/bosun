import Foundation

/// Who alerts for a request in card mode: whoever claims it first, across processes.
enum Claimant: String, Codable, Sendable {
    /// The card's app won the claim and is about to alert (its update has not returned yet).
    case cardPending
    /// The card's alerting update returned: the only stage after which the notification stays quiet.
    case cardAlerted
    case notification
}

enum ClaimResult: Equatable, Sendable {
    case won
    /// Someone claimed it first.
    case lost
    /// The claim could not be made or judged (never a loss: callers alert).
    case error
}

/// One file per request in a folder (the App Group's `claims/`), made so that exactly one creator
/// wins: the claim is written whole to a temporary file and then hard-linked to the request's name,
/// which fails when that name exists. The folder is pruned of claims older than a day at claim time.
struct ClaimDirectory: Sendable {
    static let maxAge: TimeInterval = 86_400
    let url: URL

    private func file(_ askId: String) -> URL {
        let name = askId.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? "_"
        return url.appendingPathComponent(name.isEmpty ? "_" : name)
    }

    func claimant(askId: String) -> Claimant? {
        (try? Data(contentsOf: file(askId))).flatMap { String(data: $0, encoding: .utf8) }.flatMap(Claimant.init(rawValue:))
    }

    func claim(askId: String, by who: Claimant, now: Date) -> ClaimResult {
        let fm = FileManager.default
        do { try fm.createDirectory(at: url, withIntermediateDirectories: true) } catch { return .error }
        prune(now: now)
        let temp = url.appendingPathComponent(".tmp-\(UUID().uuidString)")
        do { try Data(who.rawValue.utf8).write(to: temp) } catch { return .error }
        defer { try? fm.removeItem(at: temp) }
        if link(temp.path, file(askId).path) == 0 { return .won }
        return errno == EEXIST ? .lost : .error
    }

    /// Moves a claim to another stage: the new content is written to a temporary file and renamed over
    /// the claim, so a reader sees the old or the new stage, never a mix. Only an existing claim changes
    /// (existence still decides the winner); false when there is none or it could not be written.
    func mark(askId: String, as stage: Claimant) -> Bool {
        let target = file(askId)
        guard FileManager.default.fileExists(atPath: target.path) else { return false }
        let temp = url.appendingPathComponent(".tmp-\(UUID().uuidString)")
        do { try Data(stage.rawValue.utf8).write(to: temp) } catch { return false }
        if rename(temp.path, target.path) == 0 { return true }
        try? FileManager.default.removeItem(at: temp)
        return false
    }

    private func prune(now: Date) {
        let fm = FileManager.default
        let files = (try? fm.contentsOfDirectory(at: url, includingPropertiesForKeys: [.contentModificationDateKey])) ?? []
        for f in files {
            let modified = (try? f.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate
            if let modified, now.timeIntervalSince(modified) > Self.maxAge { try? fm.removeItem(at: f) }
        }
    }
}
