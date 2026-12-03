import XCTest

@testable import BosunCodec

/// Build 48: answers already in iCloud (any device on the Apple ID) count as answered on this phone.
final class AnswerAdoptionTests: XCTestCase {
    let now = Date(timeIntervalSince1970: 1_790_000_000)

    func answer(_ askId: String, _ text: String, ago: TimeInterval, via: String = "live-approve") -> Answer {
        Answer(id: UUID().uuidString, askId: askId, text: text, via: via, at: now.addingTimeInterval(-ago),
               locked: false, source: "app")
    }

    func ask(_ id: String, deployment: String = "home") -> Ask {
        Ask(askId: id, title: "Merge \(id)?", body: "", variant: .active, window: "api", category: AskCategory.decide,
            sentAt: now.addingTimeInterval(-600), deployment: deployment)
    }

    func cloud(_ pairs: [(String, String)]) -> [String: Answer] {
        Dictionary(uniqueKeysWithValues: pairs.map { ($0.0, answer($0.0, $0.1, ago: 60)) })
    }

    func testToAdoptIsTheCloudsAnswersToFetchedRequestsNotDoneSortedByAskId() {
        let cloud = cloud([("ask-c", "deny"), ("ask-a", "approve"), ("ask-b", "Blue"), ("ask-local", "approve")])
        let fetched = [ask("ask-c"), ask("ask-b", deployment: "work"), ask("ask-a"), ask("ask-local")]
        let adopted = AnswerAdoption.toAdopt(cloud: cloud, fetched: fetched, done: ["ask-local", "ask-elsewhere"])
        XCTAssertEqual(adopted.map(\.ask.askId), ["ask-a", "ask-b", "ask-c"])
        XCTAssertEqual(adopted.map(\.answer.text), ["approve", "Blue", "deny"])
        XCTAssertEqual(adopted[1].ask.deployment, "work", "each with its own request")
    }

    func testToAdoptSkipsARequestNotFetched() {
        let adopted = AnswerAdoption.toAdopt(cloud: cloud([("ask-1", "approve"), ("ask-gone", "deny")]),
                                             fetched: [ask("ask-1")], done: [])
        XCTAssertEqual(adopted.map(\.ask.askId), ["ask-1"], "an answer to a request this fetch did not find waits")
    }

    func testToAdoptSkipsARequestAlreadyInHistoryOrAnswered() {
        // `done` is AnsweredAsks' ids and History's (dismissed, closed on a Mac, expired, answered here).
        let adopted = AnswerAdoption.toAdopt(cloud: cloud([("ask-1", "approve"), ("ask-dismissed", "deny")]),
                                             fetched: [ask("ask-1"), ask("ask-dismissed")], done: ["ask-dismissed"])
        XCTAssertEqual(adopted.map(\.ask.askId), ["ask-1"])
        XCTAssertTrue(AnswerAdoption.toAdopt(cloud: cloud([("ask-1", "approve")]), fetched: [ask("ask-1")],
                                             done: ["ask-1"]).isEmpty)
    }

    func testToAdoptSkipsAnswersNoRequestOwns() {
        let ids = ["", "none", "unknown", "conv:orchestrator", "conv:", "ask-1"]
        let adopted = AnswerAdoption.toAdopt(cloud: cloud(ids.map { ($0, "x") }), fetched: ids.map { ask($0) }, done: [])
        XCTAssertEqual(adopted.map(\.ask.askId), ["ask-1"])
        XCTAssertTrue(AnswerAdoption.toAdopt(cloud: [:], fetched: [ask("ask-1")], done: []).isEmpty)
    }

    func testAnAdoptedAnswersHistoryEntryHasTheRequestAndTheAnswersOwnTimeAndVia() {
        let a = answer("ask-1", "Looks good", ago: 3_600, via: "in-app-voice")
        let e = AnswerAdoption.historyEntry(ask("ask-1", deployment: "work"), a)
        XCTAssertEqual(e, HistoryEntry(askId: "ask-1", deployment: "work", window: "api", title: "Merge ask-1?",
                                       at: now.addingTimeInterval(-3_600),
                                       outcome: .answered(text: "Looks good", via: "in-app-voice")))
        XCTAssertEqual(ViaLabel.text("in-app-voice"), "voice", "History says how it was given")
    }

    func testLatestKeepsEachRequestsNewestAnswer() {
        let latest = AnswerAdoption.latest([
            answer("ask-1", "deny", ago: 10, via: "live-deny"), answer("ask-1", "approve", ago: 300),
            answer("ask-2", "Blue", ago: 60, via: "in-app-option-1"),
        ])
        XCTAssertEqual(latest.mapValues(\.text), ["ask-1": "deny", "ask-2": "Blue"],
                       "the newest by `at`, whatever the order read")
        XCTAssertEqual(latest["ask-1"]?.via, "live-deny", "its via and time come with it")
        XCTAssertEqual(latest["ask-1"]?.at, now.addingTimeInterval(-10))
        let tie = AnswerAdoption.latest([answer("ask-1", "first", ago: 5), answer("ask-1", "second", ago: 5)])
        XCTAssertEqual(tie.mapValues(\.text), ["ask-1": "second"], "a tie goes to the later in the list")
        XCTAssertEqual(AnswerAdoption.latest([]), [:])
    }

    func testAnswerPagesAreReadToTheEnd() {
        var p = AnswerPages(cap: 500)
        p.add([answer("a", "x", ago: 30), answer("b", "x", ago: 20)], more: true)
        XCTAssertFalse(p.done, "a cursor means more to read")
        p.add([answer("c", "x", ago: 10)], more: false)
        XCTAssertTrue(p.done)
        XCTAssertFalse(p.capped)
        XCTAssertEqual(p.answers.map(\.askId), ["a", "b", "c"])
    }

    func testAnswerPagesStopAtTheCapAndSaySo() {
        var p = AnswerPages(cap: 3)
        p.add((0..<5).map { answer("a\($0)", "x", ago: Double(100 - $0)) }, more: false)
        XCTAssertTrue(p.done)
        XCTAssertTrue(p.capped)
        XCTAssertEqual(p.answers.count, 3)

        var exact = AnswerPages(cap: 3)
        exact.add((0..<3).map { answer("a\($0)", "x", ago: Double(100 - $0)) }, more: true)
        XCTAssertTrue(exact.done)
        XCTAssertTrue(exact.capped, "the cap reached with a cursor left")

        var whole = AnswerPages(cap: 3)
        whole.add((0..<3).map { answer("a\($0)", "x", ago: Double(100 - $0)) }, more: false)
        XCTAssertTrue(whole.done)
        XCTAssertFalse(whole.capped, "exactly the cap and nothing more")
    }
}
