import XCTest

@testable import BosunCodec

/// The status's compose fields, read leniently: an older bosun or relay sends none, a bad field reads as unreported.
final class ComposedItemTests: XCTestCase {
  private let full = """
    {"version":1,"compose":1,"projects":["acme-exporter","acme-web"],"actions":["message","compose"],
     "windows":["orchestrator","api"],
     "items":[{"id":"task:2026-12-07/kyg4gd","command":"cmd-1790000000-a1b2c3","title":"Add a total row",
       "text":"Add a grand-total row to the CSV export","state":"accepted","open":true,"hint":"task",
       "project":"acme-exporter","window":"api","workingIn":"api","summary":"running the tests","needsYou":false,
       "since":"2026-12-07T09:41:00.123456+00:00","updated":"2026-12-07T09:58:00+00:00",
       "children":[{"id":"mypr:acme/exporter#108","kind":"mypr","title":"CSV export: total row","state":"open",
         "needsYou":false,"url":"https://github.com/acme/exporter/pull/108"}],
       "thread":[{"at":"2026-12-07T09:43:00+00:00","from":"bosun","text":"Handed to api."},
         {"at":"2026-12-07T09:50:00+00:00","from":"you","text":"Keep the column order."}]}]}
    """

  func testTheFullStatus() throws {
    let status = MacStatus.decode(full)
    XCTAssertEqual(status.compose, 1)
    XCTAssertEqual(status.projects, ["acme-exporter", "acme-web"])
    XCTAssertEqual(status.actions, ["message", "compose"])
    XCTAssertTrue(status.takesCompose)
    let item = try XCTUnwrap(status.items.first)
    XCTAssertEqual(item.id, "task:2026-12-07/kyg4gd")
    XCTAssertTrue(item.came(fromCommand: "1790000000-a1b2c3"))
    XCTAssertFalse(item.came(fromCommand: "1790000000-ffffff"))
    XCTAssertEqual(item.title, "Add a total row")
    XCTAssertEqual(item.state, "accepted")
    XCTAssertTrue(item.open)
    XCTAssertEqual(item.hint, "task")
    XCTAssertEqual(item.project, "acme-exporter")
    XCTAssertEqual(item.window, "api")
    XCTAssertEqual(item.workingIn, "api")
    XCTAssertEqual(item.summary, "running the tests")
    XCTAssertNotNil(item.since)
    XCTAssertNotNil(item.updated)
    XCTAssertEqual(item.children.first?.url?.absoluteString, "https://github.com/acme/exporter/pull/108")
    XCTAssertEqual(item.thread.map(\.from), [.bosun, .you])
    XCTAssertEqual(item.thread.last?.text, "Keep the column order.")
  }

  func testAnOlderBosunSendsNone() {
    let status = MacStatus.decode(#"{"version":1,"windows":["api"]}"#)
    XCTAssertNil(status.compose)
    XCTAssertEqual(status.projects, [])
    XCTAssertEqual(status.items, [])
    XCTAssertEqual(status.actions, [])
    XCTAssertFalse(status.takesCompose)
    XCTAssertEqual(status.windows, ["api"])
  }

  func testComposeNeedsBothBosunAndTheRelay() {
    XCTAssertFalse(MacStatus.decode(#"{"compose":1}"#).takesCompose, "an older relay names no actions")
    XCTAssertFalse(MacStatus.decode(#"{"compose":1,"actions":["message"]}"#).takesCompose)
    XCTAssertFalse(
      MacStatus.decode(#"{"actions":["compose"]}"#).takesCompose, "an older bosun says no compose")
    XCTAssertFalse(MacStatus.decode(#"{"compose":0,"actions":["compose"]}"#).takesCompose)
    XCTAssertTrue(MacStatus.decode(#"{"compose":2,"actions":["compose"]}"#).takesCompose)
  }

  func testMalformedFieldsReadAsUnreported() {
    let status = MacStatus.decode(
      #"{"compose":"yes","projects":"acme","actions":{"a":1},"items":7,"windows":["api"]}"#)
    XCTAssertNil(status.compose)
    XCTAssertEqual(status.projects, [])
    XCTAssertEqual(status.actions, [])
    XCTAssertEqual(status.items, [])
    XCTAssertEqual(status.windows, ["api"], "the rest is kept")
  }

  func testABadItemIsDroppedAndTheOthersKept() {
    let status = MacStatus.decode(
      """
      {"items":[{"title":"no id"},{"id":"not-a-task"},{"id":7},"text",
        {"id":"task:2026-12-07/abcdef","open":"no","needsYou":"yes","since":"yesterday","children":{"x":1},
         "thread":[{"at":"2026-12-07T09:43:00Z","from":"orchestrator","text":"x"},
           {"at":"never","from":"bosun","text":"x"},{"from":"bosun","text":"no time"},
           {"at":"2026-12-07T09:44:00Z","from":"bosun","text":"kept"}],
         "hint":"  ","workingIn":7}]}
      """)
    XCTAssertEqual(status.items.map(\.id), ["task:2026-12-07/abcdef"])
    let item = status.items[0]
    XCTAssertTrue(item.open, "unreadable open reads as open")
    XCTAssertFalse(item.needsYou)
    XCTAssertNil(item.since)
    XCTAssertEqual(item.children, [])
    XCTAssertEqual(item.thread.map(\.text), ["kept"], "an unknown sender or a bad time drops the entry")
    XCTAssertNil(item.hint, "blank is none")
    XCTAssertNil(item.workingIn)
    XCTAssertEqual(item.command, "")
    XCTAssertEqual(item.shownTitle, "task:2026-12-07/abcdef", "no title or text: the id")
  }

  /// A newer bosun's words for a hint, a state or a child's kind are kept as words: the item still shows, and reads
  /// by its state.
  func testUnknownWordsAreKept() {
    let status = MacStatus.decode(
      """
      {"items":[{"id":"task:2026-12-07/abcdef","hint":"errand","state":"on hold","open":true,
        "children":[{"id":"deploy:acme/web#3","kind":"deploy","state":"rolling"}]},
        {"id":"task:2026-12-07/ghjkmn","state":"done","open":false}]}
      """)
    XCTAssertEqual(status.items.map(\.id), ["task:2026-12-07/abcdef", "task:2026-12-07/ghjkmn"])
    let item = status.items[0]
    XCTAssertEqual(item.hint, "errand")
    XCTAssertEqual(item.children.map(\.kind), ["deploy"])
    XCTAssertEqual(ItemReading.of(item, seen: nil).words, "on hold")
  }

  func testTextsAreBoundedAndLinksAreHttps() {
    let long = String(repeating: "x", count: 900)
    let status = MacStatus.decode(
      """
      {"items":[{"id":"task:2026-12-07/abcdef","text":"\(long)","summary":"\(long)",
        "children":[{"id":"a","url":"javascript:alert(1)"},{"id":"b","url":"http://example.com/x"},
          {"id":"c","url":"https://example.com/pull/1"},{"kind":"no id"}],
        "thread":[{"at":"2026-12-07T09:43:00Z","from":"you","text":"\(long)"}]}]}
      """)
    let item = status.items[0]
    XCTAssertEqual(item.text.count, 600)
    XCTAssertEqual(item.summary?.count, 300)
    XCTAssertEqual(item.thread.first?.text.count, 600)
    XCTAssertEqual(item.children.map(\.id), ["a", "b", "c"])
    XCTAssertEqual(item.children.map { $0.url?.absoluteString }, [nil, nil, "https://example.com/pull/1"])
  }

  func testShownTitleFallsBackToTheFirstLine() {
    var item = ComposedItem(id: "task:2026-12-07/abcdef")
    item.text = "First line\nsecond"
    XCTAssertEqual(item.shownTitle, "First line")
    item.title = " Given "
    XCTAssertEqual(item.shownTitle, "Given")
  }

  func testTheRelayAddsItsActions() throws {
    let status = Data(#"{"version":1,"compose":1,"items":[{"id":"task:2026-12-07/abcdef"}]}"#.utf8)
    let patched = try MacStatusPatch.patched(status, closed: [], missed: [:])
    let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: patched) as? [String: Any])
    XCTAssertEqual(object["actions"] as? [String], CommandAction.allCases.map(\.rawValue))
    XCTAssertTrue((object["actions"] as? [String] ?? []).contains("compose"))
    XCTAssertEqual((object["items"] as? [[String: Any]])?.count, 1, "bosun's items pass through")
    let decoded = MacStatus.decode(try XCTUnwrap(String(bytes: patched, encoding: .utf8)))
    XCTAssertTrue(decoded.takesCompose)
  }

  func testTheStatusRoundTrips() {
    let once = MacStatus.decode(MacStatus.decode(full).json)
    XCTAssertEqual(once.items.count, 1)
    XCTAssertEqual(MacStatus.decode(once.json), once, "the record's JSON keeps every compose field")
  }
}
