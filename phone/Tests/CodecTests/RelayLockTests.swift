import XCTest

@testable import BosunCodec

final class RelayLockTests: XCTestCase {
  func testFreeLockTakes() {
    XCTAssertEqual(RelayLock.decide(heldByAnother: false, launchedByLaunchd: true), .take)
    XCTAssertEqual(RelayLock.decide(heldByAnother: false, launchedByLaunchd: false), .take)
  }

  func testHeldLockMakesLaunchdWait() {
    XCTAssertEqual(RelayLock.decide(heldByAnother: true, launchedByLaunchd: true), .wait)
  }

  func testHeldLockMakesHandRunExit() {
    XCTAssertEqual(RelayLock.decide(heldByAnother: true, launchedByLaunchd: false), .exit)
  }

  func testLaunchedByLaunchdIsTheJobsLabel() {
    let env = ["XPC_SERVICE_NAME": "com.example.acme.relay"]
    XCTAssertTrue(RelayLock.launchedByLaunchd(environment: env, label: "com.example.acme.relay"))
    XCTAssertFalse(RelayLock.launchedByLaunchd(environment: env, label: "com.example.acme.other"))
    XCTAssertFalse(RelayLock.launchedByLaunchd(environment: env, label: nil), "no --label: by hand")
    // A shell started from Terminal has XPC_SERVICE_NAME "0".
    XCTAssertFalse(RelayLock.launchedByLaunchd(environment: ["XPC_SERVICE_NAME": "0"], label: ""))
    XCTAssertFalse(RelayLock.launchedByLaunchd(environment: [:], label: "com.example.acme.relay"))
  }

  func testLockFileIsPidStartedAtAndBuild() throws {
    let info = LockInfo(
      pid: 4242, startedAt: Date(timeIntervalSince1970: 1_796_370_060), build: "20261204.1200")
    let data = try RelayLock.encode(info)
    let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: data) as? [String: Any])
    XCTAssertEqual(Set(object.keys), ["pid", "startedAt", "build"])
    XCTAssertEqual(object["pid"] as? Int, 4242)
    XCTAssertEqual(object["startedAt"] as? String, "2026-12-04T07:41:00.000Z")
    XCTAssertEqual(RelayLock.decode(data), info)
    XCTAssertNil(RelayLock.decode(Data("not json".utf8)))
  }
}
