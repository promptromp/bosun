// ISO 8601 dates and the App Group's JSON-lines log.
import Foundation

enum ISO {
  static func format(_ date: Date) -> String {
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    return formatter.string(from: date)
  }

  static func parse(_ text: String) -> Date? {
    let formatter = ISO8601DateFormatter()
    formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    if let date = formatter.date(from: text) { return date }
    formatter.formatOptions = [.withInternetDateTime]
    return formatter.date(from: text)
  }
}

/// One line of the App Group log: an Event or an Answer, as the process wrote it.
struct LogLine: Codable, Equatable, Sendable {
  var kind: String  // "event" or "answer"
  var at: Date
  var source: String
  var locked: Bool
  var name: String  // the event's name, or "answer"
  var detail: String
  var askId: String?
  var text: String?
  var via: String?
  var deployment: String?

  init(event: Event) {
    kind = "event"
    at = event.at
    source = event.source
    locked = event.locked
    name = event.name
    detail = event.detail
  }

  init(answer: Answer) {
    kind = "answer"
    at = answer.at
    source = answer.source
    locked = answer.locked
    name = "answer"
    detail = "via=\(answer.via)"
    askId = answer.askId
    text = answer.text
    via = answer.via
    deployment = answer.deployment
  }
}

enum JSONLines {
  static func encoder() -> JSONEncoder {
    let jsonEncoder = JSONEncoder()
    jsonEncoder.dateEncodingStrategy = .custom { date, enc in
      var container = enc.singleValueContainer()
      try container.encode(ISO.format(date))
    }
    jsonEncoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
    return jsonEncoder
  }

  static func decoder() -> JSONDecoder {
    let jsonDecoder = JSONDecoder()
    jsonDecoder.dateDecodingStrategy = .custom { dec in
      let container = try dec.singleValueContainer()
      let text = try container.decode(String.self)
      guard let date = ISO.parse(text) else {
        throw DecodingError.dataCorruptedError(in: container, debugDescription: "not ISO 8601: \(text)")
      }
      return date
    }
    return jsonDecoder
  }

  static func line<T: Encodable>(_ value: T) throws -> String {
    let data = try encoder().encode(value)
    guard let text = String(data: data, encoding: .utf8) else {
      throw EncodingError.invalidValue(
        value, EncodingError.Context(codingPath: [], debugDescription: "not UTF-8"))
    }
    return text
  }

  /// Decodes every line that parses; a torn or foreign line is skipped, not fatal.
  static func decodeAll<T: Decodable>(_ type: T.Type, from text: String) -> [T] {
    let jsonDecoder = decoder()
    return text.split(whereSeparator: \.isNewline).compactMap { line in
      try? jsonDecoder.decode(T.self, from: Data(line.utf8))
    }
  }
}
