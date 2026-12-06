import Testing

@testable import BosunMenuCore

/// The problems `bosun status --json` lists, each saying whether it is still going on or over, and how many of them
/// a Clear would hide (the warnings, and the errors that are over).
@Suite struct StatusProblemsContractTests {
  @Test func anErrorThatIsOverSaysSoAndMayBeCleared() throws {
    let status = try Fixtures.status("status-error-over")
    #expect(status.level == .error)
    #expect(status.problems.count == 1)
    #expect(status.problems.first?.hasPrefix("Over, last at 08:01: ") == true)
    #expect(status.clearableCount == 1)
  }

  @Test func aWarningListsItsProblems() throws {
    let status = try Fixtures.status("status-warning")
    #expect(status.sentence == "bosun is running, with a warning")
    #expect(status.problems == ["Still going on: The acme-web window has waited at a prompt for 45 min."])
    #expect(status.clearableCount == 1)
  }
}
