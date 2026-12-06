// History's own store (D3): its bounds, the merge of what the phone saw with what its source found, the text kept,
// and its file, read one entry at a time; and the lifecycle file read one entry at a time too.
import XCTest

@testable import BosunCodec

final class HistoryArchiveTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_000_000)
  let day: TimeInterval = 86_400
  var dir: URL!
  var file: URL { dir.appendingPathComponent("history-archive.json") }

  override func setUpWithError() throws {
    dir = FileManager.default.temporaryDirectory.appendingPathComponent("archive-\(UUID().uuidString)")
    try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
  }

  override func tearDown() {
    try? FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: file.path)
    try? FileManager.default.removeItem(at: dir)
  }

  func entry(
    _ id: String, daysAgo: Double = 0, _ outcome: Outcome = .dismissed, body: String? = nil
  ) -> HistoryEntry {
    HistoryEntry(
      askId: id, deployment: "Home", window: "api", title: "t-\(id)",
      at: now.addingTimeInterval(-daysAgo * day),
      outcome: outcome, body: body)
  }

  func testItKeepsAYearAndFiveThousand() {
    XCTAssertEqual(HistoryKeep.maxAge, 365 * day)
    XCTAssertEqual(HistoryKeep.maxEntries, 5_000)
    let kept = HistoryKeep.merged([entry("year", daysAgo: 364), entry("older", daysAgo: 366)], [], now: now)
    XCTAssertEqual(kept.map(\.askId), ["year"], "past History's old 30 days, up to a year")
    let many = (0..<5_010).map { entry("e\($0)", daysAgo: Double($0) / 100) }
    let bounded = HistoryKeep.merged(many, [], now: now)
    XCTAssertEqual(bounded.count, 5_000)
    XCTAssertEqual(bounded.first?.askId, "e0", "newest first, the oldest trimmed")
  }

  func testAnOutcomeThePhoneSawBeatsOneFoundWithNone() {
    let found = entry("a", daysAgo: 3, .ended, body: "the text")
    let seen = entry("a", daysAgo: 2, .answered(text: "approve", via: "in-app"))
    let merged = HistoryKeep.merged([found], [seen], now: now)
    XCTAssertEqual(merged.count, 1)
    XCTAssertEqual(merged[0].outcome, .answered(text: "approve", via: "in-app"))
    XCTAssertEqual(merged[0].at, seen.at)
    XCTAssertEqual(merged[0].body, "the text", "the text found is kept")
    // The other way round: the phone's outcome stays, and the text found later is added to it.
    let other = HistoryKeep.merged(
      [entry("b", .dismissed)], [entry("b", daysAgo: 1, .ended, body: "words")], now: now)
    XCTAssertEqual(other[0].outcome, .dismissed)
    XCTAssertEqual(other[0].body, "words")
  }

  func testTheFirstOutcomeThePhoneSawStays() {
    let merged = HistoryKeep.merged([entry("a", .dismissed)], [entry("a", .expired)], now: now)
    XCTAssertEqual(merged.map(\.outcome), [.dismissed])
  }

  func testTheLifecycleEntriesTakeTheirTextWhileTheRequestIsAtHand() {
    let ask = Ask(
      askId: "a", title: "t", body: "the body", variant: .active, window: "api", category: AskCategory.decide,
      sentAt: now)
    let withText = HistoryKeep.withText([entry("a"), entry("gone")], asks: [ask])
    XCTAssertEqual(withText.map(\.body), ["the body", nil])
  }

  func testTheEntryRoundTripsItsNewFieldsAndReadsAnOldOne() throws {
    var full = entry("a", .ended, body: "b")
    full.project = "exporter"
    full.agent = "codex"
    let data = try JSONLines.encoder().encode(full)
    XCTAssertEqual(try JSONLines.decoder().decode(HistoryEntry.self, from: data), full)
    // From before D3: no body, project or agent, and none written for a nil one.
    let old =
      #"{"askId":"x","deployment":"Home","window":"api","title":"t","at":"2026-12-01T10:00:00Z","#
      + #""outcome":{"kind":"dismissed"}}"#
    let read = try JSONLines.decoder().decode(HistoryEntry.self, from: Data(old.utf8))
    XCTAssertNil(read.body)
    XCTAssertNil(read.project)
    let written = String(bytes: try JSONLines.encoder().encode(read), encoding: .utf8) ?? ""
    XCTAssertFalse(written.contains("project"))
    // No window: read as none.
    let noWindow = #"{"askId":"y","at":"2026-12-01T10:00:00Z","outcome":{"kind":"expired"}}"#
    XCTAssertEqual(try JSONLines.decoder().decode(HistoryEntry.self, from: Data(noWindow.utf8)).window, "")
  }

  /// One entry with an outcome this build does not know, or one not readable at all, among good ones.
  private let mixedEntries = #"""
    [{"askId":"good","deployment":"Home","window":"api","title":"t","at":"2026-12-01T10:00:00Z",
      "outcome":{"kind":"dismissed"}},
     {"askId":"new","deployment":"Home","window":"api","title":"t","at":"2026-12-01T10:00:00Z",
      "outcome":{"kind":"snoozedForever"}},
     42,
     {"askId":"also","deployment":"Home","window":"api","title":"t","at":"2026-12-01T11:00:00Z",
      "outcome":{"kind":"ended"}}]
    """#

  func testAnEntryThisBuildCannotReadIsLeftOutNotTheFile() throws {
    let lifecycle = #"{"version":1,"startedAt":"2026-11-01T00:00:00Z","entries":"# + mixedEntries + "}"
    let stored = try JSONLines.decoder().decode(HistoryFile.Stored.self, from: Data(lifecycle.utf8))
    XCTAssertEqual(stored.entries.map(\.askId), ["good", "also"])
    let archive = #"{"version":1,"entries":"# + mixedEntries + "}"
    try Data(archive.utf8).write(to: file)
    guard case .ok(let read) = HistoryArchive.load(at: file) else { return XCTFail("the file is read") }
    XCTAssertEqual(read.entries.map(\.askId), ["good", "also"])
    XCTAssertEqual(read.coverage, HistoryCoverage(), "no coverage yet: read from the top")
  }

  func testTheFileIsAbsentCorruptOrUnreadable() throws {
    XCTAssertEqual(HistoryArchive.load(at: file), .absent)
    XCTAssertEqual(HistoryArchive.resolve(at: file), HistoryArchive.Stored())
    XCTAssertFalse(
      FileManager.default.fileExists(atPath: file.path), "nothing written until there is something")
    try Data("not json".utf8).write(to: file)
    XCTAssertEqual(HistoryArchive.resolve(at: file), HistoryArchive.Stored())
    XCTAssertTrue(FileManager.default.fileExists(atPath: HistoryArchive.corruptURL(for: file).path))
    let stored = HistoryArchive.merging(
      HistoryArchive.Stored(), adding: [entry("a")], coverage: HistoryCoverage(newest: now, oldest: now),
      now: now)
    HistoryArchive.write(stored, to: file)
    XCTAssertEqual(HistoryArchive.load(at: file), .ok(stored))
    try FileManager.default.setAttributes([.posixPermissions: 0o000], ofItemAtPath: file.path)
    XCTAssertNil(HistoryArchive.resolve(at: file), "unreadable: never written over")
  }
}
