import XCTest

@testable import BosunCodec

final class MacTitleTests: XCTestCase {
  func testMacTitlePrefersTheStatusName() {
    XCTAssertEqual(MacTitle.text(deployment: "acme-laptop", statusName: "Acme laptop"), "Acme laptop")
    XCTAssertEqual(MacTitle.text(deployment: Deployment.fallback, statusName: "Studio"), "Studio")
    XCTAssertEqual(MacTitle.text(deployment: "acme-laptop", statusName: "  Acme laptop \n"), "Acme laptop")
    let long = String(repeating: "x", count: 50)
    XCTAssertEqual(
      MacTitle.text(deployment: "acme-laptop", statusName: long), String(repeating: "x", count: 40))
  }

  func testMacTitleFallsBackWithoutAName() {
    XCTAssertEqual(MacTitle.text(deployment: "acme-laptop", statusName: nil), "Acme laptop")
    XCTAssertEqual(MacTitle.text(deployment: "acme-laptop", statusName: ""), "Acme laptop", "blank")
    XCTAssertEqual(MacTitle.text(deployment: "acme-laptop", statusName: " \t\n"), "Acme laptop", "blank")
    XCTAssertEqual(MacTitle.text(deployment: Deployment.fallback, statusName: nil), "This Mac")
    XCTAssertEqual(MacTitle.text(deployment: Deployment.fallback, statusName: "  "), "This Mac")
  }

  private func record(_ deployment: String, name: String?, reportedAt: TimeInterval = 0) -> MacRecord {
    MacRecord(
      deployment: deployment, reportedAt: Date(timeIntervalSince1970: reportedAt),
      status: MacStatus(name: name))
  }

  func testMacTitleLooksTheMacUpByItsCleanedId() {
    let macs = [record("acme-laptop", name: "Acme laptop"), record("acme-lab", name: "Lab")]
    XCTAssertEqual(MacTitle.text(deployment: "acme-lab", macs: macs), "Lab")
    XCTAssertEqual(MacTitle.text(deployment: "acme-laptop", macs: macs), "Acme laptop")
    XCTAssertEqual(MacTitle.text(deployment: "acme-cabin", macs: macs), "Acme cabin", "no record: guessed")
    XCTAssertEqual(MacTitle.text(deployment: "acme-cabin", macs: []), "Acme cabin")
    let padded = [record(" acme-laptop ", name: "Acme laptop")]
    XCTAssertEqual(MacTitle.text(deployment: "acme-laptop", macs: padded), "Acme laptop")
  }

  func testMacTitleTakesTheNewestRecordsName() {
    let macs = [
      record("acme-laptop", name: "Old name", reportedAt: 100),
      record("acme-laptop", name: "New name", reportedAt: 200),
      record("acme-laptop", name: nil, reportedAt: 50),
    ]
    XCTAssertEqual(MacTitle.text(deployment: "acme-laptop", macs: macs), "New name")
    let unnamed = [
      record("acme-laptop", name: "Old name", reportedAt: 100),
      record("acme-laptop", name: nil, reportedAt: 200),
    ]
    XCTAssertEqual(
      MacTitle.text(deployment: "acme-laptop", macs: unnamed), "Acme laptop",
      "the newest report says it has no name")
  }
}
