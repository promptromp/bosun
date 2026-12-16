// How a CloudKit error becomes a `StoreError`, from the error's code alone, so it is tested without
// CloudKit. The relay's store (Relay/CloudStore.swift) reads `CKError.code.rawValue` and
// `retryAfterSeconds` and calls this. Not imported from CloudKit: the codec is compiled into the app too, and
// CloudErrorTests checks each raw value here against `CKError.Code`.
import Foundation

enum CloudErrorCode {
  /// `CKError.Code.networkUnavailable`
  static let networkUnavailable = 3
  /// `CKError.Code.networkFailure`
  static let networkFailure = 4
  /// `CKError.Code.serviceUnavailable`
  static let serviceUnavailable = 6
  /// `CKError.Code.requestRateLimited`
  static let requestRateLimited = 7
  /// `CKError.Code.notAuthenticated`
  static let notAuthenticated = 9
  /// `CKError.Code.permissionFailure`
  static let permissionFailure = 10
  /// `CKError.Code.invalidArguments`
  static let invalidArguments = 12
  /// `CKError.Code.serverRecordChanged`
  static let serverRecordChanged = 14
  /// `CKError.Code.zoneBusy`
  static let zoneBusy = 23
  /// `CKError.Code.quotaExceeded`
  static let quotaExceeded = 25
  /// `CKError.Code.zoneNotFound`
  static let zoneNotFound = 26
  /// `CKError.Code.userDeletedZone`
  static let userDeletedZone = 28
  /// `CKError.Code.accountTemporarilyUnavailable`
  static let accountTemporarilyUnavailable = 36

  /// The zone the call wrote to is gone: the store makes it again before its next write there.
  static func zoneGone(_ code: Int) -> Bool {
    code == zoneNotFound || code == userDeletedZone
  }
}

extension StoreError {
  /// Waited when iCloud throttles without saying for how long.
  static let defaultRetryAfter: TimeInterval = 30

  /// `retryAfter` is the error's `retryAfterSeconds`, nil when it has none. The `.other` text is one line
  /// with the code only: never a record's contents or ids.
  static func from(code: Int, retryAfter: Double?) -> StoreError {
    switch code {
    case CloudErrorCode.requestRateLimited, CloudErrorCode.serviceUnavailable, CloudErrorCode.zoneBusy:
      .throttled(retryAfter: retryAfter ?? defaultRetryAfter)
    case CloudErrorCode.networkUnavailable, CloudErrorCode.networkFailure:
      .network
    case CloudErrorCode.notAuthenticated, CloudErrorCode.accountTemporarilyUnavailable:
      .noAccount
    default:
      .other("CloudKit error \(code)")
    }
  }
}
