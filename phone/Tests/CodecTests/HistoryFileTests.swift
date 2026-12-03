import XCTest

@testable import BosunCodec

final class HistoryFileTests: XCTestCase {
    let now = Date(timeIntervalSince1970: 1_790_000_000)
    var dir: URL!
    var file: URL { dir.appendingPathComponent("history.json") }

    override func setUpWithError() throws {
        dir = FileManager.default.temporaryDirectory.appendingPathComponent("history-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    }

    override func tearDown() {
        try? FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: file.path)
        try? FileManager.default.removeItem(at: dir)
    }

    func entry(_ id: String, at: Date? = nil, _ outcome: Outcome) -> HistoryEntry {
        HistoryEntry(askId: id, deployment: "Home", window: "api", title: "t", at: at ?? now.addingTimeInterval(-60),
                     outcome: outcome)
    }

    func stored() -> HistoryFile.Stored? {
        if case let .ok(s) = HistoryFile.load(at: file) { return s }
        return nil
    }

    func testAbsentFileIsCreated() {
        XCTAssertEqual(HistoryFile.load(at: file), .absent)
        HistoryFile.add(entry("a", .dismissed), at: file, now: now)
        XCTAssertEqual(stored()?.startedAt, now)
        XCTAssertEqual(stored()?.entries.count, 1)
    }

    func testTheFileCarriesAVersion() throws {
        // Item 11: written as version 1; a file from before the field still loads, as version 1.
        HistoryFile.add(entry("a", .dismissed), at: file, now: now)
        let json = try XCTUnwrap(String(data: Data(contentsOf: file), encoding: .utf8))
        XCTAssertTrue(json.contains(#""version":1"#), json)
        XCTAssertEqual(stored()?.version, 1)

        let old = #"{"startedAt":"2026-09-21T12:00:00.000Z","entries":[]}"#
        try Data(old.utf8).write(to: file)
        guard case let .ok(s) = HistoryFile.load(at: file) else { return XCTFail("a version-less file must load") }
        XCTAssertEqual(s.version, 1)
        XCTAssertEqual(s.startedAt, ISO.parse("2026-09-21T12:00:00Z"))
    }

    func testSameRequestTwiceKeepsTheFirstOutcome() {
        HistoryFile.add(entry("a", .answered(text: "approve", via: "in-app")), at: file, now: now)
        HistoryFile.add(entry("a", .dismissed), at: file, now: now)
        XCTAssertEqual(stored()?.entries.map(\.outcome), [.answered(text: "approve", via: "in-app")])
    }

    func testStartedAtSurvivesAdds() {
        HistoryFile.add(entry("a", .dismissed), at: file, now: now)
        for i in 1...3 { HistoryFile.add(entry("b\(i)", .expired), at: file, now: now.addingTimeInterval(Double(i) * 100)) }
        XCTAssertEqual(stored()?.startedAt, now)
        XCTAssertEqual(stored()?.entries.count, 4)
    }

    func testBoundsApplyThroughTheFile() {
        HistoryFile.add(entry("old", at: now.addingTimeInterval(-31 * 86_400), .dismissed), at: file, now: now)
        XCTAssertEqual(stored()?.entries.count, 0)
        let full = (0..<HistoryRule.maxEntries).map {
            entry("e\($0)", at: now.addingTimeInterval(-Double($0 + 1)), .dismissed)
        }
        try? JSONLines.encoder().encode(HistoryFile.Stored(startedAt: now, entries: full)).write(to: file)
        HistoryFile.add(entry("newest", at: now, .dismissed), at: file, now: now)
        XCTAssertEqual(stored()?.entries.first?.askId, "newest")
        XCTAssertEqual(stored()?.entries.count, HistoryRule.maxEntries)
    }

    func testCorruptFileIsMovedAsideAndStartedFresh() throws {
        try Data("not json".utf8).write(to: file)
        XCTAssertEqual(HistoryFile.load(at: file), .corrupt)
        HistoryFile.add(entry("a", .dismissed), at: file, now: now)
        XCTAssertEqual(stored()?.entries.count, 1)
        XCTAssertEqual(stored()?.startedAt, now)
        XCTAssertEqual(try String(contentsOf: HistoryFile.corruptURL(for: file), encoding: .utf8), "not json")
        // A second corrupt file replaces the first one aside.
        try Data("again".utf8).write(to: file)
        HistoryFile.add(entry("b", .dismissed), at: file, now: now)
        XCTAssertEqual(try String(contentsOf: HistoryFile.corruptURL(for: file), encoding: .utf8), "again")
    }

    func testUnreadablePathIsNeverOverwritten() throws {
        try FileManager.default.createDirectory(at: file, withIntermediateDirectories: true)  // a folder in its place
        XCTAssertEqual(HistoryFile.load(at: file), .unreadable)
        HistoryFile.add(entry("a", .dismissed), at: file, now: now)
        var isDir: ObjCBool = false
        XCTAssertTrue(FileManager.default.fileExists(atPath: file.path, isDirectory: &isDir) && isDir.boolValue)
        XCTAssertNil(HistoryFile.resolve(at: file, now: now))
    }

    func testFileWithoutReadPermissionIsNeverOverwritten() throws {
        HistoryFile.add(entry("a", .dismissed), at: file, now: now)
        let before = try Data(contentsOf: file)
        try FileManager.default.setAttributes([.posixPermissions: 0o000], ofItemAtPath: file.path)
        if (try? Data(contentsOf: file)) != nil { return }  // running as a user that can still read it
        XCTAssertEqual(HistoryFile.load(at: file), .unreadable)
        HistoryFile.add(entry("b", .dismissed), at: file, now: now)
        try FileManager.default.setAttributes([.posixPermissions: 0o644], ofItemAtPath: file.path)
        XCTAssertEqual(try Data(contentsOf: file), before)
    }
}
