import XCTest

@testable import BosunCodec

/// `run` never exits on its command line: unknown flags are ignored, bad values are problems to report.
final class RelayRunArgumentsTests: XCTestCase {
  func testKnownFlags() {
    let parsed = RelayRunArguments.parse([
      "--bosun", "/Users/me/.local/bin/bosun", "--state", "/tmp/relay", "--deployment", "acme-laptop",
      "--label",
      "com.example.relay",
    ])
    XCTAssertEqual(
      parsed.values,
      [
        "bosun": "/Users/me/.local/bin/bosun", "state": "/tmp/relay", "deployment": "acme-laptop",
        "label": "com.example.relay",
      ])
    XCTAssertEqual(parsed.ignored, [])
    XCTAssertEqual(parsed.problems, [:])
    XCTAssertNil(parsed.firstProblem)
  }

  func testUnknownFlagsAreIgnoredWithTheirValues() {
    let parsed = RelayRunArguments.parse([
      "--future", "x", "--bosun", "/b", "--switch", "--later", "--future", "y", "stray",
    ])
    XCTAssertEqual(parsed.values, ["bosun": "/b"])
    XCTAssertEqual(parsed.ignored, ["--future", "--switch", "--later", "stray"])
    XCTAssertEqual(parsed.problems, [:])
  }

  func testAKnownFlagWithoutAValueIsAProblem() {
    let parsed = RelayRunArguments.parse(["--bosun", "/b", "--state"])
    XCTAssertEqual(parsed.values, ["bosun": "/b"])
    XCTAssertEqual(parsed.problems, ["state": "--state needs a value"])
    XCTAssertEqual(parsed.firstProblem, "--state needs a value")
  }

  func testAFlagFollowedByAFlagHasNoValue() {
    let parsed = RelayRunArguments.parse(["--state", "--bosun", "/b"])
    XCTAssertEqual(parsed.values, ["bosun": "/b"])
    XCTAssertEqual(parsed.problems, ["state": "--state needs a value"])
  }

  func testAnEmptyValueIsAProblem() {
    let parsed = RelayRunArguments.parse(["--bosun", ""])
    XCTAssertEqual(parsed.values, [:])
    XCTAssertEqual(parsed.problems, ["bosun": "--bosun needs a value"])
  }

  func testTheLastOfARepeatedFlagWins() {
    let parsed = RelayRunArguments.parse(["--state", "--bosun", "/a", "--state", "/s", "--bosun", "/b"])
    XCTAssertEqual(parsed.values, ["bosun": "/b", "state": "/s"])
    XCTAssertEqual(parsed.problems, [:], "a later good value clears an earlier problem")
  }

  func testTheFirstProblemIsByName() {
    let parsed = RelayRunArguments.parse(["--state", "--label", "--deployment"])
    XCTAssertEqual(parsed.firstProblem, "--deployment needs a value")
  }

  func testNothingGivenIsNoProblemHere() {
    let parsed = RelayRunArguments.parse([])
    XCTAssertEqual(parsed, RelayRunArguments())
  }
}
