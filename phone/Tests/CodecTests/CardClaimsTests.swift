import XCTest

@testable import BosunCodec

final class CardClaimsTests: XCTestCase {
    var dir: ClaimDirectory!
    let now = Date(timeIntervalSince1970: 1_790_000_000)

    override func setUp() {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("claims-\(UUID().uuidString)")
        dir = ClaimDirectory(url: url)
    }

    override func tearDown() { try? FileManager.default.removeItem(at: dir.url) }

    func testFirstClaimWinsAndTheSecondLosesWhoeverAsks() {
        XCTAssertEqual(dir.claim(askId: "ask-1", by: .cardPending, now: now), .won)
        XCTAssertEqual(dir.claim(askId: "ask-1", by: .notification, now: now), .lost)
        XCTAssertEqual(dir.claim(askId: "ask-1", by: .cardPending, now: now), .lost)
        XCTAssertEqual(dir.claimant(askId: "ask-1"), .cardPending)
    }

    func testMarkingTheStageKeepsTheWinner() {
        XCTAssertEqual(dir.claim(askId: "m", by: .cardPending, now: now), .won)
        XCTAssertTrue(dir.mark(askId: "m", as: .cardAlerted))
        XCTAssertEqual(dir.claimant(askId: "m"), .cardAlerted)
        XCTAssertEqual(dir.claim(askId: "m", by: .notification, now: now), .lost)
        XCTAssertEqual(dir.claimant(askId: "m"), .cardAlerted)
    }

    func testMarkingWithoutAClaimDoesNothing() {
        XCTAssertFalse(dir.mark(askId: "none", as: .cardAlerted))
        XCTAssertNil(dir.claimant(askId: "none"))
    }

    func testRequestsAreClaimedSeparately() {
        XCTAssertEqual(dir.claim(askId: "a", by: .notification, now: now), .won)
        XCTAssertEqual(dir.claim(askId: "b", by: .cardPending, now: now), .won)
        XCTAssertEqual(dir.claimant(askId: "a"), .notification)
        XCTAssertEqual(dir.claimant(askId: "b"), .cardPending)
        XCTAssertNil(dir.claimant(askId: "c"))
    }

    func testOddIdsAreSafeFileNames() {
        XCTAssertEqual(dir.claim(askId: "../x/y z", by: .cardPending, now: now), .won)
        XCTAssertEqual(dir.claimant(askId: "../x/y z"), .cardPending)
        XCTAssertNil(dir.claimant(askId: "x"))
    }

    func testConcurrentClaimsHaveOneWinner() {
        let results = Results()
        DispatchQueue.concurrentPerform(iterations: 40) { i in
            results.add(dir.claim(askId: "race", by: i % 2 == 0 ? .cardPending : .notification, now: now))
        }
        XCTAssertEqual(results.values.filter { $0 == .won }.count, 1)
        XCTAssertEqual(results.values.filter { $0 == .lost }.count, 39)
    }

    func testOldClaimsArePrunedAtClaimTime() throws {
        XCTAssertEqual(dir.claim(askId: "old", by: .cardPending, now: now), .won)
        let file = try XCTUnwrap(FileManager.default.contentsOfDirectory(at: dir.url, includingPropertiesForKeys: nil).first)
        try FileManager.default.setAttributes([.modificationDate: now.addingTimeInterval(-25 * 3600)], ofItemAtPath: file.path)
        XCTAssertEqual(dir.claim(askId: "new", by: .cardPending, now: now), .won)
        XCTAssertNil(dir.claimant(askId: "old"))
        XCTAssertEqual(dir.claimant(askId: "new"), .cardPending)
        XCTAssertEqual(dir.claim(askId: "old", by: .notification, now: now), .won)
    }

    func testUnwritableFolderIsAnErrorNotALoss() {
        let blocked = ClaimDirectory(url: URL(fileURLWithPath: "/dev/null/claims"))
        XCTAssertEqual(blocked.claim(askId: "a", by: .cardPending, now: now), .error)
        XCTAssertNil(blocked.claimant(askId: "a"))
    }
}

private final class Results: @unchecked Sendable {
    private let lock = NSLock()
    private var all: [ClaimResult] = []
    func add(_ r: ClaimResult) { lock.lock(); all.append(r); lock.unlock() }
    var values: [ClaimResult] { lock.lock(); defer { lock.unlock() }; return all }
}
