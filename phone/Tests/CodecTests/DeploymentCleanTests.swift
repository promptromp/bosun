import XCTest

@testable import BosunCodec

private struct Pair: Decodable {
  var input: String
  var output: String

  private enum CodingKeys: String, CodingKey {
    case input = "in"
    case output = "out"
  }
}

/// `Fixtures/deployment-clean.json` is the one cleaning rule that bosun's own tests read too.
final class DeploymentCleanTests: XCTestCase {
  func testDeploymentCleanVector() throws {
    let url = try XCTUnwrap(
      Bundle.module.url(forResource: "Fixtures/deployment-clean", withExtension: "json"))
    let pairs = try JSONDecoder().decode([Pair].self, from: Data(contentsOf: url))
    XCTAssertGreaterThanOrEqual(pairs.count, 10)
    for pair in pairs {
      XCTAssertEqual(Deployment.clean(pair.input), pair.output, "clean(\(pair.input.debugDescription))")
    }
  }

  func testNilCleansToTheFallback() {
    XCTAssertEqual(Deployment.clean(nil), Deployment.fallback)
  }
}
