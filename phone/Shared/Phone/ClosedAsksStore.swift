// The union of the Macs' `closed` lists, keyed "<Mac>|<askId>" (`ClosedKey`) with the Mac as the
// value, cached in the App Group for the card and Siri paths, which cannot ask CloudKit in time.
import Foundation

enum ClosedAsksStore {
    private static let queue = DispatchQueue(label: "bosun.closed")

    static func load() -> [String: String] {
        queue.sync {
            (try? Data(contentsOf: GroupFiles.closedAsks)).flatMap { try? JSONDecoder().decode([String: String].self, from: $0) }
                ?? [:]
        }
    }

    static func save(_ m: [String: String]) {
        queue.sync {
            if let data = try? JSONEncoder().encode(m) {
                try? data.write(to: GroupFiles.closedAsks, options: [.atomic])
            }
        }
    }
}
