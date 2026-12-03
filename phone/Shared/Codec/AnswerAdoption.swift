// Answers already in iCloud count as answered (build 48): every answer is also an `Answer` record in the private
// database, from any device signed in to the same Apple ID (an older build, another phone). Pure, so `swift test`
// covers it; the read is `CloudAsks.recent`, the adoption (AnsweredAsks and History) `RecentAsks.fetch`.
import Foundation

enum AnswerAdoption {
    /// askId -> the latest answer (by `at`; on a tie, the later in the list), with its text, via and time.
    static func latest(_ answers: [Answer]) -> [String: Answer] {
        var newest: [String: Answer] = [:]
        for a in answers where newest[a.askId].map({ a.at >= $0.at }) ?? true { newest[a.askId] = a }
        return newest
    }

    /// The cloud's answers to requests this fetch found (`fetched`) that this phone has not finished (`done`:
    /// AnsweredAsks' ids and History's), each with its request, sorted by askId so the result is stable. Skips the
    /// ids no request owns: empty, "none", "unknown" and "conv:..." (an answer to a conversation).
    static func toAdopt(cloud: [String: Answer], fetched: [Ask], done: Set<String>) -> [(ask: Ask, answer: Answer)] {
        var asks: [String: Ask] = [:]
        for a in fetched { asks[a.askId] = a }
        return cloud.keys.sorted().compactMap { askId in
            guard ownedByARequest(askId), !done.contains(askId), let ask = asks[askId], let answer = cloud[askId] else {
                return nil
            }
            return (ask: ask, answer: answer)
        }
    }

    /// An adopted answer's History entry: the request's Mac, window and title, and the answer's own time, text and
    /// via (so History says how it was given, as `ViaLabel` maps it).
    static func historyEntry(_ ask: Ask, _ answer: Answer) -> HistoryEntry {
        HistoryEntry(askId: ask.askId, deployment: ask.deployment, window: ask.window, title: ask.title, at: answer.at,
                     outcome: .answered(text: answer.text, via: answer.via))
    }

    static func ownedByARequest(_ askId: String) -> Bool {
        !askId.isEmpty && askId != "none" && askId != "unknown" && !askId.hasPrefix("conv:")
    }
}

/// The pages of one query of Answers, as they come (the query itself keeps only those after the cutoff): keeps
/// them up to the cap, and says when to stop (no cursor left, or the cap reached).
struct AnswerPages: Sendable {
    let cap: Int
    private(set) var answers: [Answer] = []
    /// The cap was reached with more to read (or more on the page).
    private(set) var capped = false
    private(set) var done = false

    init(cap: Int) {
        self.cap = cap
    }

    /// `more`: the query returned a cursor.
    mutating func add(_ page: [Answer], more: Bool) {
        for a in page {
            guard answers.count < cap else {
                capped = true
                done = true
                return
            }
            answers.append(a)
        }
        if answers.count >= cap, more { capped = true }
        if !more || answers.count >= cap { done = true }
    }
}
