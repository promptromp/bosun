import XCTest

@testable import BosunCodec

private struct Pair: Decodable {
  var input: String
  var valid: Bool

  private enum CodingKeys: String, CodingKey {
    case input = "in"
    case valid
  }
}

/// `Fixtures/record-name.json` is the rule bosun's setup reads too, so that it refuses a Mac id the relay would.
final class RecordNameTests: XCTestCase {
  func testRecordNameVector() throws {
    let url = try XCTUnwrap(Bundle.module.url(forResource: "Fixtures/record-name", withExtension: "json"))
    let pairs = try JSONDecoder().decode([Pair].self, from: Data(contentsOf: url))
    XCTAssertGreaterThanOrEqual(pairs.count, 8)
    XCTAssertTrue(pairs.contains { $0.input == String(repeating: "a", count: 256) })
    for pair in pairs {
      XCTAssertEqual(RecordName.validMac(pair.input), pair.valid, "Mac id \(pair.input.debugDescription)")
      XCTAssertEqual(RecordName.valid(pair.input), pair.valid, "\(pair.input.debugDescription)")
    }
  }

  func testAskIdsOfTheSampleAreValid() throws {
    for ask in try RelayFixture.report().asks { XCTAssertTrue(RecordName.valid(ask.id), ask.id) }
  }

  func testTheLimitIsBytes() {
    XCTAssertTrue(RecordName.valid(String(repeating: "a", count: 255)))
    XCTAssertFalse(RecordName.valid(String(repeating: "a", count: 256)))
    XCTAssertFalse(RecordName.validMac(String(repeating: "a", count: 252)), "mac- makes it 256")
  }

  func testAMacIdIsCheckedBareAndPrefixed() {
    XCTAssertTrue(RecordName.valid("mac-_x"))
    XCTAssertFalse(RecordName.validMac("_x"))
  }

  func testControlAndNonASCIICharactersAreRefused() {
    for name in ["tab\there", "new\nline", "Mac\u{E9}", "del\u{7F}"] {
      XCTAssertFalse(RecordName.valid(name), name.debugDescription)
    }
  }
}
