import XCTest

@testable import BosunCodec

final class MacForgetTests: XCTestCase {
  let now = Date(timeIntervalSince1970: 1_790_100_000)

  func mac(_ name: String, ago: TimeInterval) -> MacRecord {
    MacRecord(deployment: name, reportedAt: now.addingTimeInterval(-ago), status: MacStatus())
  }

  func ask(_ mac: String, ago: TimeInterval) -> Ask {
    Ask(
      askId: "a-\(mac)", title: "t", body: "", variant: .active, window: "api", category: AskCategory.decide,
      sentAt: now.addingTimeInterval(-ago), deployment: mac)
  }

  func row(_ name: String, macs: [MacRecord], asks: [Ask] = []) -> MacRow? {
    MacRows.build(macs: macs, asks: asks, waiting: [], now: now).first { $0.deployment == name }
  }

  // MARK: Hidden until it reports or asks again

  /// Every row can be forgotten (no rule hides the action): a forgotten one stays hidden while its newest report
  /// and its newest request are older than the forget, whether it has a record or only requests.
  func testAForgottenRowStaysHiddenUntilItReportsOrAsksAgain() {
    let rows = MacRows.build(
      macs: [mac("Lab", ago: 7_200), mac("Home", ago: 120)],
      asks: [ask("Lab", ago: 3_600), ask("Cabin", ago: 60)], waiting: [], now: now)
    let forgotten = ["Lab": now, "Cabin": now, "Home": now]
    XCTAssertEqual(MacForget.visibleRows(rows, forgotten: forgotten), [])
    XCTAssertEqual(MacForget.visibleRows(rows, forgotten: [:]).map(\.deployment), ["Cabin", "Home", "Lab"])
  }

  func testAReportOrARequestAfterTheForgetBringsTheRowBack() {
    let forgotten = ["Lab": now.addingTimeInterval(-60), "Cabin": now.addingTimeInterval(-60)]
    let rows = MacRows.build(
      macs: [mac("Lab", ago: 30)], asks: [ask("Cabin", ago: 30)], waiting: [], now: now)
    XCTAssertEqual(MacForget.visibleRows(rows, forgotten: forgotten).map(\.deployment), ["Cabin", "Lab"])
  }

  // MARK: Remembered across launches

  func testTheForgetsRoundTrip() {
    let at = now.addingTimeInterval(-3_600)
    XCTAssertEqual(MacForget.loaded(MacForget.stored(["Attic": at]), now: now), ["Attic": at])
  }

  /// By then no record or request of the Mac is fetched any more.
  func testAForgetOlderThanThirtyDaysIsDropped() {
    let old = ISO.format(now.addingTimeInterval(-31 * 86_400))
    XCTAssertEqual(MacForget.loaded(["Attic": old], now: now), [:])
  }

  func testAMalformedForgetIsSkipped() {
    XCTAssertEqual(MacForget.loaded(["Attic": "soon", "Lab": ISO.format(now)], now: now), ["Lab": now])
  }

  // MARK: What it deletes

  func testItDeletesEveryRecordWithTheRowsCleanName() {
    let macs = [mac("Home", ago: 90_000), mac(" Home ", ago: 95_000), mac("Work", ago: 90_000)]
    XCTAssertEqual(MacForget.recordNames("Home", macs: macs), ["mac-Home", "mac- Home "])
  }

  func testTheUnnamedDeploymentsRecordIsMacDefault() {
    let unnamed = [mac(Deployment.fallback, ago: 90_000)]
    XCTAssertEqual(MacForget.recordNames(Deployment.fallback, macs: unnamed), ["mac-default"])
  }

  // MARK: Hidden until a newer report

  /// A query can still return a record just deleted, and the demo's Macs come back at every load.
  func testAForgottenMacsOldReportStaysHidden() {
    let macs = [mac("Attic", ago: 90_000), mac("Work", ago: 90_000)]
    let forgotten = ["Attic": now]
    XCTAssertEqual(MacForget.visible(macs, forgotten: forgotten).map(\.deployment), ["Work"])
  }

  func testAReportAfterTheForgetShowsTheMacAgain() {
    let back = MacRecord(deployment: "Attic", reportedAt: now.addingTimeInterval(5), status: MacStatus())
    XCTAssertEqual(MacForget.visible([back], forgotten: ["Attic": now]).map(\.deployment), ["Attic"])
  }

  func testForgettingMatchesTheCleanName() {
    XCTAssertEqual(MacForget.visible([mac(" Attic ", ago: 90_000)], forgotten: ["Attic": now]), [])
  }

  // MARK: The words

  func testTheConfirmationSaysWhenTheMacComesBack() {
    XCTAssertEqual(MacForget.title("Attic"), "Forget Attic?")
    XCTAssertEqual(
      MacForget.message("Attic", live: false),
      "Attic leaves this list and iCloud. It comes back if it reports or sends a request again.")
    XCTAssertEqual(
      MacForget.message("Home", live: true),
      "Home is reporting now, so it comes back with its next report, within 5 minutes. To keep it away, turn "
        + "its relay off on that Mac.")
  }
}
