import XCTest

@testable import BosunCodec

final class LoginItemTests: XCTestCase {
  private let home = URL(fileURLWithPath: "/Users/me", isDirectory: true)

  func testWords() {
    XCTAssertEqual(LoginItem.word(.enabled), "on")
    XCTAssertEqual(LoginItem.word(.requiresApproval), "off")
    XCTAssertEqual(LoginItem.word(.notRegistered), "not registered")
    XCTAssertEqual(LoginItem.word(.notFound), "not found")
  }

  func testThePlistIsTheLabelsInLaunchAgents() {
    XCTAssertEqual(
      LoginItem.plist(label: "com.example.bosun.relay", home: home)?.path,
      "/Users/me/Library/LaunchAgents/com.example.bosun.relay.plist")
  }

  func testALabelThatIsNoneNamesNoPlist() {
    for label in [
      "", ".", "..", "../evil", "a/b", "a b", "réseau", "x\n", String(repeating: "a", count: 256),
    ] {
      XCTAssertNil(LoginItem.plist(label: label, home: home), label)
    }
    XCTAssertNotNil(LoginItem.plist(label: "a_b-c.1", home: home))
  }

  func testTheSnapshotKeepsTheLabelAndStatusAddsTheSwitch() throws {
    let snapshot = RelayStatus(
      health: .ok, lastGoodPoll: nil, lastError: nil, pausedUntil: nil, openAsks: 0, build: "dev",
      label: "com.example.bosun.relay")
    let written = try RelayStatusOutput.encode(snapshot)
    XCTAssertEqual(RelayStatusOutput.label(in: written), "com.example.bosun.relay")
    let printed = RelayStatusOutput.json(snapshot: written, running: false, loginItem: .requiresApproval)
    let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: printed) as? [String: Any])
    XCTAssertEqual(object["loginItem"] as? String, "off")
    XCTAssertEqual(object["label"] as? String, "com.example.bosun.relay")
    XCTAssertEqual(object["running"] as? Bool, false)
  }

  func testNoSwitchLeavesTheFieldOut() throws {
    let printed = RelayStatusOutput.json(snapshot: nil, running: true, loginItem: nil)
    let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: printed) as? [String: Any])
    XCTAssertNil(object["loginItem"])
  }

  func testALabelThatIsNoneIsNotRead() {
    for snapshot in [nil, Data("{torn".utf8), Data(#"{"label":"../x"}"#.utf8), Data(#"{"label":7}"#.utf8)] {
      XCTAssertNil(RelayStatusOutput.label(in: snapshot))
    }
  }

  func testMisconfiguredKeepsTheLabel() {
    let snapshot = RelayStatusOutput.misconfigured("why", build: "dev", label: "com.example.bosun.relay")
    XCTAssertEqual(snapshot.label, "com.example.bosun.relay")
  }
}
