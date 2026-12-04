import XCTest

@testable import BosunCodec

final class RelayLockTests: XCTestCase {
  private let boot = Date(timeIntervalSince1970: 1_796_370_000)
  private var afterBoot: LockInfo {
    LockInfo(pid: 4242, startedAt: boot.addingTimeInterval(60), build: "20261204.1200")
  }

  private func decide(_ existing: LockInfo?, alive: Bool, launchd: Bool) -> LockDecision {
    RelayLock.decide(existing: existing, pidAlive: alive, bootTime: boot, launchedByLaunchd: launchd)
  }

  func testNoLockTakes() {
    XCTAssertEqual(decide(nil, alive: false, launchd: true), .take)
    XCTAssertEqual(decide(nil, alive: false, launchd: false), .take)
  }

  func testDeadPidTakes() {
    XCTAssertEqual(decide(afterBoot, alive: false, launchd: true), .take)
    XCTAssertEqual(decide(afterBoot, alive: false, launchd: false), .take)
  }

  func testLockFromBeforeBootTakes() {
    // Its pid may be alive again, as another program's.
    let stale = LockInfo(pid: 4242, startedAt: boot.addingTimeInterval(-3_600), build: "20261203.0900")
    XCTAssertEqual(decide(stale, alive: true, launchd: true), .take)
    XCTAssertEqual(decide(stale, alive: true, launchd: false), .take)
  }

  func testLiveLockMakesLaunchdWait() {
    XCTAssertEqual(decide(afterBoot, alive: true, launchd: true), .wait)
  }

  func testLiveLockMakesHandRunExit() {
    XCTAssertEqual(decide(afterBoot, alive: true, launchd: false), .exit)
  }

  func testHeldIsALiveLockFromThisBoot() {
    XCTAssertTrue(RelayLock.held(afterBoot, pidAlive: true, bootTime: boot))
    XCTAssertFalse(RelayLock.held(afterBoot, pidAlive: false, bootTime: boot))
    XCTAssertFalse(RelayLock.held(nil, pidAlive: true, bootTime: boot))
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
    let data = try RelayLock.encode(afterBoot)
    let object = try XCTUnwrap(try JSONSerialization.jsonObject(with: data) as? [String: Any])
    XCTAssertEqual(Set(object.keys), ["pid", "startedAt", "build"])
    XCTAssertEqual(object["pid"] as? Int, 4242)
    XCTAssertEqual(object["startedAt"] as? String, "2026-12-04T07:41:00.000Z")
    XCTAssertEqual(RelayLock.decode(data), afterBoot)
    XCTAssertNil(RelayLock.decode(Data("not json".utf8)))
  }
}
