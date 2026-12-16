import CloudKit
import XCTest

@testable import BosunCodec

final class CloudErrorTests: XCTestCase {
  func testRateLimitedAndUnavailableWaitForTheRetryAfter() {
    for code in [CloudErrorCode.requestRateLimited, CloudErrorCode.serviceUnavailable] {
      XCTAssertEqual(StoreError.from(code: code, retryAfter: 12.5), .throttled(retryAfter: 12.5), "\(code)")
    }
  }

  func testAMissingRetryAfterWaitsThirtySeconds() {
    for code in [CloudErrorCode.requestRateLimited, CloudErrorCode.serviceUnavailable] {
      XCTAssertEqual(StoreError.from(code: code, retryAfter: nil), .throttled(retryAfter: 30), "\(code)")
    }
  }

  func testZoneBusyWaitsForTheRetryAfterElseThirtySeconds() {
    XCTAssertEqual(
      StoreError.from(code: CloudErrorCode.zoneBusy, retryAfter: nil), .throttled(retryAfter: 30))
    XCTAssertEqual(
      StoreError.from(code: CloudErrorCode.zoneBusy, retryAfter: 4.5), .throttled(retryAfter: 4.5))
  }

  func testNetworkErrors() {
    for code in [CloudErrorCode.networkUnavailable, CloudErrorCode.networkFailure] {
      XCTAssertEqual(StoreError.from(code: code, retryAfter: nil), .network, "\(code)")
    }
  }

  func testNotAuthenticatedIsNoAccount() {
    XCTAssertEqual(StoreError.from(code: CloudErrorCode.notAuthenticated, retryAfter: nil), .noAccount)
  }

  func testAnythingElseIsOneLineWithTheCodeOnly() {
    for code in [CloudErrorCode.serverRecordChanged, 1, 2, 11, 12, 25, 9_999] {
      guard case .other(let text) = StoreError.from(code: code, retryAfter: 5) else {
        return XCTFail("code \(code) was not .other")
      }
      XCTAssertEqual(text, "CloudKit error \(code)")
      XCTAssertFalse(text.contains("\n"))
    }
  }

  func testTheConstantsAreCloudKitsRawValues() {
    let pairs: [(Int, CKError.Code)] = [
      (CloudErrorCode.networkUnavailable, .networkUnavailable),
      (CloudErrorCode.networkFailure, .networkFailure),
      (CloudErrorCode.serviceUnavailable, .serviceUnavailable),
      (CloudErrorCode.requestRateLimited, .requestRateLimited),
      (CloudErrorCode.notAuthenticated, .notAuthenticated),
      (CloudErrorCode.serverRecordChanged, .serverRecordChanged),
      (CloudErrorCode.zoneBusy, .zoneBusy),
      (CloudErrorCode.permissionFailure, .permissionFailure),
      (CloudErrorCode.invalidArguments, .invalidArguments),
      (CloudErrorCode.quotaExceeded, .quotaExceeded),
      (CloudErrorCode.zoneNotFound, .zoneNotFound),
      (CloudErrorCode.userDeletedZone, .userDeletedZone),
      (CloudErrorCode.accountTemporarilyUnavailable, .accountTemporarilyUnavailable),
    ]
    for (constant, code) in pairs { XCTAssertEqual(constant, code.rawValue, "\(code)") }
  }
}
