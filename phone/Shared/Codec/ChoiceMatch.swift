// Build 10's pure pieces for choice asks: matching what was said to an option, and the
// push's size budget. Compiled everywhere and tested by `make test`.
import Foundation

/// Which option a spoken answer picks: "the recommended one", "option two", words of a
/// label ("retry in the queue"), "the second one", or a bare "two".
enum OptionMatch {
    struct Result: Equatable, Sendable {
        /// 1-based.
        var index: Int
        /// recommended, number, label or ordinal.
        var how: String
    }

    static let numbers: [String: Int] = ["one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                                         "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6]
    /// What dictation writes for a spoken number; trusted only right after "option" or alone.
    static let soundAlikes: [String: Int] = ["won": 1, "to": 2, "too": 2, "for": 4, "fore": 4]
    static let ordinals: [String: Int] = ["first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6,
                                          "1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5, "6th": 6, "last": -1]
    static let pointers: Set<String> = ["option", "number", "choice"]
    /// Words that say nothing about which option.
    static let fillers: Set<String> = [
        "the", "a", "an", "one", "option", "number", "choice", "please", "pick", "choose", "go", "with", "i", "want",
        "select", "lets", "let", "s", "use", "that", "say", "take", "do", "um", "uh", "ok", "okay", "and", "it", "im",
        "in", "on", "of", "to", "for", "is", "be", "should", "we", "yes", "yeah", "this", "just",
    ]

    /// A spoken answer with any of these is sent as said: "don't retry in the queue" must
    /// not answer "Retry in the queue".
    static let negations: Set<String> = ["not", "dont", "don", "no", "never", "without", "instead", "nor", "neither",
                                         "doesnt", "isnt", "shouldnt", "wont", "except", "but"]

    static func tokens(_ s: String) -> [String] {
        s.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init)
    }

    static func match(_ transcript: String, options: [String], recommended: Int?) -> Result? {
        let t = tokens(transcript)
        guard !t.isEmpty, !options.isEmpty, !t.contains(where: negations.contains) else { return nil }
        let n = options.count
        func inRange(_ i: Int?) -> Int? { i.flatMap { (1...n).contains($0) ? $0 : nil } }

        if let r = Choice.recommended(recommended, options: options), t.contains(where: { $0.hasPrefix("recommend") }) {
            return Result(index: r, how: "recommended")
        }
        for (k, w) in t.enumerated() where pointers.contains(w) && k + 1 < t.count {
            if let i = inRange(numbers[t[k + 1]] ?? soundAlikes[t[k + 1]] ?? ordinals[t[k + 1]]) {
                return Result(index: i, how: "number")
            }
        }
        if let i = labelMatch(t, options: options) { return Result(index: i, how: "label") }
        for w in t {
            if let o = ordinals[w], let i = inRange(o == -1 ? n : o) { return Result(index: i, how: "ordinal") }
        }
        let content = t.filter { !fillers.contains($0) }
        if content.count == 1, let i = inRange(numbers[content[0]] ?? soundAlikes[content[0]]) {
            return Result(index: i, how: "number")
        }
        if t == ["one"] { return Result(index: 1, how: "number") }
        return nil
    }

    /// The option most of whose words were said (at least half, and more than any other).
    static func labelMatch(_ spoken: [String], options: [String]) -> Int? {
        let said = spoken.filter { $0.count >= 3 && !fillers.contains($0) && numbers[$0] == nil && ordinals[$0] == nil }
        guard !said.isEmpty else { return nil }
        let scores: [Double] = options.map { label in
            let words = tokens(label).filter { $0.count >= 3 && !fillers.contains($0) }
            guard !words.isEmpty else { return 0 }
            let hit = words.filter { w in said.contains { similar($0, w) } }.count
            return Double(hit) / Double(words.count)
        }
        guard let best = scores.max(), best >= 0.5 else { return nil }
        let top = scores.indices.filter { scores[$0] == best }
        return top.count == 1 ? top[0] + 1 : nil
    }

    /// Equal, or for longer words a prefix ("retrying"/"retry") or one edit apart.
    static func similar(_ a: String, _ b: String) -> Bool {
        if a == b { return true }
        guard min(a.count, b.count) >= 5 else { return false }
        return a.hasPrefix(b) || b.hasPrefix(a) || RecipientMatch.editDistance(a, b) <= 1
    }
}

/// APNs refuses a regular remote notification over 4096 bytes ("Sending notification
/// requests to APNs"). A CloudKit push carries the title and body (localization args),
/// `meta` and `sentAt` (desiredKeys) and CloudKit's own `ck` dictionary. `estimate` builds
/// a payload of that shape, and `fit` trims the body until it is under `target`, which
/// leaves room for what the estimate cannot see.
enum PushBudget {
    static let apnsLimit = 4096
    static let target = 3600

    static func estimate(_ ask: Ask, subscriptionID: String = SubscriptionIDs.query) -> Int {
        let payload: [String: Any] = [
            "aps": [
                "alert": ["title-loc-key": "BOSUN_ASK_TITLE", "title-loc-args": [ask.title],
                          "loc-key": "BOSUN_ASK_BODY", "loc-args": [ask.body]],
                "sound": "default", "category": AskCategory.choice, "mutable-content": 1,
            ] as [String: Any],
            "ck": [
                "ce": 2, "cid": "iCloud.com.example.bosun.poc", "ckuserid": "_" + String(repeating: "0", count: 32),
                "nid": "00000000-0000-0000-0000-000000000000",
                "qry": ["dbs": 2, "fo": 1, "rid": ask.askId, "sid": subscriptionID, "zid": "_defaultZone",
                        "zoid": "_defaultOwner",
                        "af": ["meta": ask.meta.packed, "sentAt": ask.sentAt.timeIntervalSinceReferenceDate]]
                    as [String: Any],
            ] as [String: Any],
        ]
        return (try? JSONSerialization.data(withJSONObject: payload).count) ?? Int.max
    }

    /// The ask with its body (then, if need be, its title) cut to fit, ending in "…".
    static func fit(_ ask: Ask) -> Ask {
        var a = ask
        while estimate(a) > target, !a.body.isEmpty {
            a.body = trimmed(a.body, by: estimate(a) - target)
        }
        while estimate(a) > target, !a.title.isEmpty {
            a.title = trimmed(a.title, by: estimate(a) - target)
        }
        return a
    }

    /// `s` shortened by at least `bytes` UTF-8 bytes (and the ellipsis's), ending in "…".
    private static func trimmed(_ s: String, by bytes: Int) -> String {
        var t = s.hasSuffix("…") ? String(s.dropLast()) : s
        var removed = 0
        while removed < bytes + 3, !t.isEmpty {
            removed += String(t.removeLast()).utf8.count
        }
        return t.isEmpty ? "" : t + "…"
    }
}

/// The `via` of an Answer to a choice: `action-recommended`, `live-recommended`,
/// `in-app-option-N`, `in-app-voice` (the label, or free text when nothing matched).
enum ChoiceVia {
    static func inApp(_ index: Int) -> String { "in-app-option-\(index)" }

    /// N from `...-option-N`, else nil.
    static func option(_ via: String) -> Int? {
        guard let r = via.range(of: "-option-", options: .backwards) else { return nil }
        return Int(via[r.upperBound...])
    }
}
