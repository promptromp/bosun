// What a Mac reports about bosun: one `Mac` record per Mac name, in the default zone of
// the private database. The status is a JSON string the phone reads leniently, field by field
// and element by element, so a newer or older Mac, or one bad value, never blanks the rest.
import Foundation

/// The schedule's four values. An empty string, or nil, is a value the Mac did not report (or reported
/// in a form this build cannot read): shown as "—", its control disabled.
struct Schedule: Codable, Equatable, Sendable {
    var days: String
    var start: String
    var awakeUntil: String
    var startAtLogin: Bool?

    private enum CodingKeys: String, CodingKey { case days, start, awakeUntil, startAtLogin }

    init(days: String, start: String, awakeUntil: String, startAtLogin: Bool?) {
        self.days = days
        self.start = start
        self.awakeUntil = awakeUntil
        self.startAtLogin = startAtLogin
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        days = c.lenient(String.self, .days) ?? ""
        start = c.lenient(String.self, .start) ?? ""
        awakeUntil = c.lenient(String.self, .awakeUntil) ?? ""
        startAtLogin = c.lenient(Bool.self, .startAtLogin)
    }
}

struct AgentStatus: Codable, Equatable, Sendable {
    var agent: String
    var version: String
    var windows: Int
    var outdated: Int

    private enum CodingKeys: String, CodingKey { case agent, version, windows, outdated }

    init(agent: String, version: String, windows: Int, outdated: Int) {
        self.agent = agent
        self.version = version
        self.windows = windows
        self.outdated = outdated
    }

    /// Without a readable name the entry is dropped (the list keeps the others); any other bad field
    /// reads as unreported: an empty version, no windows.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        agent = try c.decode(String.self, forKey: .agent)
        version = c.lenient(String.self, .version) ?? ""
        windows = c.lenient(Int.self, .windows) ?? 0
        outdated = c.lenient(Int.self, .outdated) ?? 0
    }
}

struct MacStatus: Codable, Equatable, Sendable {
    static let currentVersion = 1

    var version: Int = MacStatus.currentVersion
    var bosunVersion: String?
    var updateAvailable: String?
    var running: Bool?
    var since: Date?
    var schedule: Schedule?
    var wakeNeedsPassword: Bool?
    var windows: [String] = []
    var agents: [AgentStatus] = []
    /// Request ids this Mac closed in the last 24 hours.
    var closed: [String] = []

    /// Never throws: unknown keys are ignored, and a missing or malformed field (at any depth) reads as
    /// unreported while the rest is kept; only JSON that is not an object gives an empty status. Dates are
    /// ISO 8601 with an offset, with or without fractional seconds (Python's `isoformat()` writes six digits).
    static func decode(_ json: String) -> MacStatus {
        let d = JSONDecoder()
        d.dateDecodingStrategy = .custom { dec in
            let c = try dec.singleValueContainer()
            let s = try c.decode(String.self)
            guard let date = ISO.parse(s) else {
                throw DecodingError.dataCorruptedError(in: c, debugDescription: "not ISO 8601 with an offset: \(s)")
            }
            return date
        }
        return (try? d.decode(MacStatus.self, from: Data(json.utf8))) ?? MacStatus()
    }

    /// The JSON the record carries: ISO 8601 dates, sorted keys.
    var json: String {
        let e = JSONEncoder()
        e.dateEncodingStrategy = .iso8601
        e.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
        return (try? e.encode(self)).map { String(decoding: $0, as: UTF8.self) } ?? "{}"
    }

    private enum CodingKeys: String, CodingKey {
        case version, bosunVersion, updateAvailable, running, since, schedule, wakeNeedsPassword, windows, agents,
            closed
    }

    init() {}

    init(
        version: Int = MacStatus.currentVersion, bosunVersion: String? = nil, updateAvailable: String? = nil,
        running: Bool? = nil, since: Date? = nil, schedule: Schedule? = nil, wakeNeedsPassword: Bool? = nil,
        windows: [String] = [], agents: [AgentStatus] = [], closed: [String] = []
    ) {
        self.version = version
        self.bosunVersion = bosunVersion
        self.updateAvailable = updateAvailable
        self.running = running
        self.since = since
        self.schedule = schedule
        self.wakeNeedsPassword = wakeNeedsPassword
        self.windows = windows
        self.agents = agents
        self.closed = closed
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = c.lenient(Int.self, .version) ?? MacStatus.currentVersion
        bosunVersion = c.lenient(String.self, .bosunVersion)
        updateAvailable = c.lenient(String.self, .updateAvailable)
        running = c.lenient(Bool.self, .running)
        since = c.lenient(Date.self, .since)
        schedule = c.lenient(Schedule.self, .schedule)
        wakeNeedsPassword = c.lenient(Bool.self, .wakeNeedsPassword)
        windows = c.lenientArray(String.self, .windows)
        agents = c.lenientArray(AgentStatus.self, .agents)
        closed = c.lenientArray(String.self, .closed)
    }
}

extension KeyedDecodingContainer {
    /// The field, or nil when it is missing or does not decode as `T`.
    func lenient<T: Decodable>(_ type: T.Type, _ key: Key) -> T? {
        (try? decodeIfPresent(T.self, forKey: key)) ?? nil
    }

    /// The array's elements that decode as `T`, in order; a malformed element is skipped, and a field that
    /// is missing or not an array reads as empty.
    func lenientArray<T: Decodable>(_ type: T.Type, _ key: Key) -> [T] {
        guard var u = try? nestedUnkeyedContainer(forKey: key) else { return [] }
        var out: [T] = []
        while !u.isAtEnd {
            let before = u.currentIndex
            if let value = try? u.decode(T.self) {
                out.append(value)
            } else if (try? u.decodeNil()) != true {
                _ = try? u.decode(SkippedElement.self)
            }
            // Never loop on an element that cannot be passed over.
            if u.currentIndex == before { break }
        }
        return out
    }
}

/// Decodes from anything, to step over an element that did not decode.
private struct SkippedElement: Decodable {
    init(from decoder: Decoder) throws {}
}

struct MacRecord: Equatable, Sendable {
    var deployment: String
    var reportedAt: Date
    var status: MacStatus

    static func recordName(_ deployment: String) -> String { "mac-\(deployment)" }
}
