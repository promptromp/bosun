import XCTest

@testable import BosunCodec

/// `Fixtures/phone-report-compose.json`, bosun's own report with composed items (`tools/contract_samples.py` writes
/// it): the relay reads it, adds its `actions`, and the phone reads the status it saved.
final class ComposeReportTests: XCTestCase {
  private func status() throws -> MacStatus {
    let url = try XCTUnwrap(
      Bundle.module.url(forResource: "Fixtures/phone-report-compose", withExtension: "json"))
    let report = try RelayReport.decode(Data(contentsOf: url))
    let saved = try MacStatusPatch.patched(report.mac.status, closed: [], missed: [:])
    return MacStatus.decode(try XCTUnwrap(String(bytes: saved, encoding: .utf8)))
  }

  func testTheStatusTakesCompose() throws {
    let status = try status()
    XCTAssertEqual(status.compose, 2)
    XCTAssertEqual(status.projects, ["acme-exporter", "acme-web"])
    XCTAssertTrue(status.takesCompose, "bosun says compose 2 and the relay lists the action")
    XCTAssertTrue(status.takesPhotos, "bosun keeps photos and the relay fetches them")
    XCTAssertEqual(status.items.count, 2)
  }

  func testPhotosNeedBothBosunAndTheRelay() {
    func status(compose: Int?, relay: Int?) -> MacStatus {
      var status = MacStatus()
      status.compose = compose
      status.composePhotos = relay
      status.actions = MacStatusPatch.actions
      return status
    }
    XCTAssertTrue(status(compose: 2, relay: 1).takesPhotos)
    XCTAssertFalse(status(compose: 1, relay: 1).takesPhotos, "an older bosun")
    XCTAssertTrue(status(compose: 1, relay: 1).takesCompose, "which still takes words")
    XCTAssertFalse(status(compose: 2, relay: nil).takesPhotos, "an older relay")
    XCTAssertFalse(MacStatus.decode(#"{"compose": 2, "composePhotos": "yes"}"#).takesPhotos)
  }

  func testAProposedItemWithNoOptionalKeys() throws {
    let item = try XCTUnwrap(try status().items.first)
    XCTAssertEqual(item.id, "task:2026-12-04/k5m2qa")
    XCTAssertEqual(item.state, "proposed")
    XCTAssertTrue(item.needsYou)
    XCTAssertTrue(item.open)
    XCTAssertNil(item.hint)
    XCTAssertNil(item.project)
    XCTAssertNil(item.window)
    XCTAssertNil(item.workingIn)
    XCTAssertNil(item.summary)
    XCTAssertEqual(item.children, [])
    XCTAssertEqual(item.thread, [])
    XCTAssertTrue(item.came(fromCommand: "1796380200-0a1b2c"))
    XCTAssertEqual(ItemReading.of(item, seen: nil), .needsYou)
  }

  func testAnItemWithEverything() throws {
    let items = try status().items
    let item = try XCTUnwrap(items.last)
    XCTAssertEqual(item.id, "task:2026-12-04/r7t3wx")
    XCTAssertEqual(item.hint, "task")
    XCTAssertEqual(item.project, "acme-exporter")
    XCTAssertEqual(item.window, "acme-api")
    XCTAssertEqual(item.workingIn, "acme-api")
    XCTAssertEqual(item.summary, "Streams the file in chunks; the tests pass, CI pending.")
    XCTAssertEqual(item.since, ISO8601DateFormatter().date(from: "2026-12-04T08:10:00Z"))
    XCTAssertEqual(item.children.count, 1)
    let child = try XCTUnwrap(item.children.first)
    XCTAssertEqual(child.id, "mypr:acme/exporter#12")
    XCTAssertEqual(child.kind, "my-pr")
    XCTAssertEqual(child.url, URL(string: "https://github.com/acme/exporter/pull/12"))
    XCTAssertEqual(item.thread.map(\.from), [.bosun, .you, .bosun])
    XCTAssertEqual(item.thread.last?.text, "PR #12 is up; CI is running.")
    XCTAssertEqual(ItemReading.of(item, seen: nil), .unread(2))
    XCTAssertEqual(
      ItemReading.of(item, seen: ItemReading.newest(item)), .working(window: "acme-api"))
  }
}
