// What a CloudKit push payload's fields carry of an ask.
import Foundation

/// What the Notification Service Extension can recover from a CloudKit push.
struct PushedAsk: Equatable, Sendable {
  var askId: String?
  var meta: AskMeta?
  var sentAt: Date?
  /// Field names the extension expected and did not find.
  var missing: [String]
}

enum PushCodec {
  /// `fields` is `CKQueryNotification.recordFields`; `recordName` its `recordID`.
  static func parse(fields: [String: Any]?, recordName: String?) -> PushedAsk {
    let fields = fields ?? [:]
    let meta = AskMeta(packed: fields["meta"] as? String)
    let sentAt = lenientDate(fields["sentAt"])
    var missing: [String] = []
    if recordName == nil { missing.append("recordID") }
    if meta == nil { missing.append("meta") }
    if sentAt == nil { missing.append("sentAt") }
    return PushedAsk(askId: recordName, meta: meta, sentAt: sentAt, missing: missing)
  }

  /// A date as a push payload may carry it: NSDate, a bare number, or an ISO 8601 string.
  /// A number is seconds since the Apple reference date (2001-01-01), as
  /// CKQueryNotification.recordFields delivers a Date field: read as Unix seconds, the
  /// device reported latencyMs=978307201299 for a 1.3 s push.
  static func lenientDate(_ value: Any?) -> Date? {
    switch value {
    case let date as Date:
      return date
    case let number as NSNumber:
      return Date(timeIntervalSinceReferenceDate: number.doubleValue)
    case let string as String:
      return ISO.parse(string)
    default:
      return nil
    }
  }

  static func latencyMs(sentAt: Date, now: Date) -> Int {
    Int((now.timeIntervalSince(sentAt) * 1000).rounded())
  }
}
