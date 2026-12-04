import XCTest

@testable import BosunCodec

/// The rules that keep an at-the-Mac request from being answered from the phone, outside the screens.
final class AtMacTests: XCTestCase {
  func testAnAtMacRequestIsNeverACommunicationNotification() {
    XCTAssertEqual(Variant.communication.presented(category: AskCategory.atMac), .active)
    // Any other variant keeps its own way of being presented, as does any other category.
    for variant in Variant.allCases where variant != .communication {
      XCTAssertEqual(variant.presented(category: AskCategory.atMac), variant)
    }
    for category in AskCategory.all where category != AskCategory.atMac {
      XCTAssertEqual(Variant.communication.presented(category: category), .communication)
    }
  }

  /// Siri's message handler files an answer from a locked phone unless the extension is restricted while locked.
  func testTheMessageHandlerIsRestrictedWhileLocked() throws {
    let plist = URL(fileURLWithPath: #filePath)
      .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
      .appendingPathComponent("PhoneIntents/Info.plist")
    let object = try PropertyListSerialization.propertyList(from: Data(contentsOf: plist), format: nil)
    let root = try XCTUnwrap(object as? [String: Any])
    let attributes = try XCTUnwrap(
      (root["NSExtension"] as? [String: Any])?["NSExtensionAttributes"] as? [String: Any])
    let restricted = attributes["IntentsRestrictedWhileLocked"] as? [String]
    XCTAssertEqual(restricted, ["INSendMessageIntent"])
    XCTAssertEqual(attributes["IntentsSupported"] as? [String], ["INSendMessageIntent"])
  }
}
