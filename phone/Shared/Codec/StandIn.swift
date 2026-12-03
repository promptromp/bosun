// The pure parts of the probe's stand-in Mac: reading its options and the text it prints
// and records. The probe file does only the CloudKit calls.
import Foundation

enum StandIn {
    static let dryRunOnly = "this version only does --dry-run"

    /// `--arg K=V` values: split at the first "=", so a value may hold one.
    static func parseArgs(_ pairs: [String]) -> Result<[String: String], CommandRefusal> {
        var out: [String: String] = [:]
        for pair in pairs {
            guard let eq = pair.firstIndex(of: "="), eq != pair.startIndex else {
                return .failure(CommandRefusal(reason: "--arg takes K=V, not \(pair)"))
            }
            let key = String(pair[..<eq])
            guard out[key] == nil else { return .failure(CommandRefusal(reason: "--arg \(key) given twice")) }
            out[key] = String(pair[pair.index(after: eq)...])
        }
        return .success(out)
    }

    /// `--close a,b`: the ids, trimmed, empty ones dropped.
    static func parseClosed(_ list: String) -> [String] {
        list.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
    }

    /// The argv a dry run reports it would have run.
    static func wouldRun(_ argv: [String]) -> String { "would run: " + argv.joined(separator: " ") }

    struct Outcome: Equatable, Sendable {
        var state: CommandState
        var result: String
    }

    /// What a decision ends in; nil for `.ignore`. A `.run` is claimed first by the caller.
    static func outcome(_ d: CommandRules.Decision) -> Outcome? {
        switch d {
        case .run(let argv): return Outcome(state: .done, result: wouldRun(argv))
        case .expire: return Outcome(state: .expired, result: "older than an hour")
        case .refuse(let reason): return Outcome(state: .failed, result: reason)
        case .ignore: return nil
        }
    }

    /// The line printed per command, such as `refresh: done (would run: bosun refresh)`.
    static func line(_ action: String, _ o: Outcome) -> String {
        "\(action): \(o.state.rawValue) (\(o.result))"
    }

    static func skippedLine(_ action: String) -> String { "\(action): skipped (another poller took it)" }

    /// A command the Mac claimed but could not finish: it stays `running`.
    static func stuckLine(_ action: String, id: String, _ error: String) -> String {
        "\(action): stuck running (\(id): \(error))"
    }

    static func undecodableLine(_ recordName: String) -> String { "skipped: undecodable \(recordName)" }

    static let indexHint = "check the Command indexes: deployment and state queryable, requestedAt sortable"

    /// A positive number, nil for anything else (non-numeric, zero, negative, NaN, infinite).
    static func positive(_ text: String) -> Double? {
        guard let v = Double(text), v.isFinite, v > 0 else { return nil }
        return v
    }
}
