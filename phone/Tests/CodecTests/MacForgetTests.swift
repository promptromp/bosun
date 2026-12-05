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

  // MARK: Which rows offer it

  func testAGreyMacWithNoRecentRequestCanBeForgotten() throws {
    let attic = try XCTUnwrap(row("Attic", macs: [mac("Attic", ago: 90_000)]))
    XCTAssertTrue(MacForget.allowed(attic))
  }

  func testAGreenMacCannotBeForgotten() throws {
    let home = try XCTUnwrap(row("Home", macs: [mac("Home", ago: 120)]))
    XCTAssertFalse(MacForget.allowed(home))
  }

  func testAMacJustPastTheFreshWindowCanBeForgotten() throws {
    let lab = try XCTUnwrap(row("Lab", macs: [mac("Lab", ago: MacFreshness.window + 1)]))
    XCTAssertTrue(MacForget.allowed(lab))
  }

  func testARowWithOnlyRequestsHasNoRecordToForget() throws {
    let cabin = try XCTUnwrap(row("Cabin", macs: [], asks: [ask("Cabin", ago: 60)]))
    XCTAssertFalse(MacForget.allowed(cabin))
  }

  /// Its requests would keep the row listed, so Forget would seem to do nothing.
  func testAGreyMacWithARequestInTheWindowCannotBeForgotten() throws {
    let lab = try XCTUnwrap(row("Lab", macs: [mac("Lab", ago: 7_200)], asks: [ask("Lab", ago: 3_600)]))
    XCTAssertFalse(MacForget.allowed(lab))
  }

  func testARequestOlderThanTheWindowDoesNotStopIt() throws {
    let old = WaitingRule.fetchWindow + 60
    let lab = try XCTUnwrap(row("Lab", macs: [mac("Lab", ago: old)], asks: [ask("Lab", ago: old)]))
    XCTAssertTrue(MacForget.allowed(lab))
  }

  /// The stand-in's unnamed Mac, which the phone calls "This Mac".
  func testTheUnnamedDeploymentCanBeForgotten() throws {
    let unnamed = try XCTUnwrap(row(Deployment.fallback, macs: [mac(Deployment.fallback, ago: 90_000)]))
    XCTAssertTrue(MacForget.allowed(unnamed))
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

  func testTheConfirmationNamesTheMacAndSaysALiveOneComesBack() {
    XCTAssertEqual(MacForget.title("Attic"), "Forget Attic?")
    XCTAssertEqual(
      MacForget.message("Attic"),
      "Attic leaves this list and iCloud. If its relay is still running, it comes back with its next report.")
  }
}
