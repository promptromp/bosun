// Drives the Simulator build in demo mode (its own store folder, fresh at each launch; no iCloud).
import XCTest

@MainActor
final class WaitingUITests: XCTestCase {
    override func setUp() {
        continueAfterFailure = false
    }

    private func launch(_ extra: [String] = []) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-bosunDemo", "-bosunTab", "waiting"] + extra
        app.launch()
        return app
    }

    private func row(_ app: XCUIApplication, _ id: String) -> XCUIElement { app.otherElements["row-\(id)"] }

    private func waitGone(_ e: XCUIElement) {
        let gone = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == false"), object: e)
        XCTAssertEqual(XCTWaiter.wait(for: [gone], timeout: 8), .completed)
    }

    /// Polls until `condition` holds (the timeout is a failsafe only).
    private func waitUntil(_ what: String, line: UInt = #line, _ condition: () -> Bool) {
        let end = Date().addingTimeInterval(10)
        while !condition(), Date() < end { RunLoop.current.run(until: Date().addingTimeInterval(0.1)) }
        XCTAssertTrue(condition(), what, line: line)
    }

    /// `.badge` reaches the accessibility value after the view updates: wait for it. iOS 26.x's tab bar
    /// exposes no badge in the accessibility tree at all (the value stays empty, whatever the wait), so
    /// there the Waiting rows, which the badge counts, are waited for instead.
    private func waitForBadge(_ app: XCUIApplication, _ count: Int, line: UInt = #line) {
        if ProcessInfo.processInfo.operatingSystemVersion.majorVersion == 26 {
            let rows = app.otherElements.matching(NSPredicate(format: "identifier BEGINSWITH 'row-'"))
            waitUntil("expected \(count) rows", line: line) { rows.count == count }
        } else {
            let tab = app.tabBars.buttons.element(boundBy: 0)
            waitUntil("badge is \"\(tab.value ?? "nil")\", expected \(count)", line: line) {
                ((tab.value as? String) ?? "").hasPrefix("\(count)")
            }
        }
    }

    func testApproveRemovesTheRowAndLowersTheBadge() {
        let app = launch()
        XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
        waitForBadge(app, 4)
        app.buttons["approve-ask-demo-approve"].tap()
        waitGone(row(app, "ask-demo-approve"))
        waitForBadge(app, 3)
    }

    /// The count line (the navigation subtitle on iOS 26 and later, the list's first row before) and each
    /// Mac header's count agree with the rows the demo data puts on screen.
    func testCountsMatchTheRowsOnScreen() {
        let app = launch()
        XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
        let rows = app.otherElements.matching(NSPredicate(format: "identifier BEGINSWITH 'row-'")).count
        // A header may surface as its count alone ("2") or as the combined phrase ("Home, 2 requests"):
        // one entry per Mac, its number the first run of digits in the label.
        let elements = app.descendants(matching: .any)
            .matching(NSPredicate(format: "identifier BEGINSWITH 'mac-count-'")).allElementsBoundByIndex
        var byMac: [String: Int] = [:]
        for e in elements where byMac[e.identifier] == nil {
            byMac[e.identifier] = e.label.split(whereSeparator: { !$0.isNumber }).first.flatMap { Int($0) }
        }
        let headers = Array(byMac.keys)
        let counts = byMac.values.compactMap { $0 }
        XCTAssertEqual(counts.count, headers.count, "every header shows a number: \(byMac)")
        XCTAssertEqual(counts.reduce(0, +), rows, "the Macs' counts add up to the rows")
        XCTAssertGreaterThan(headers.count, 1, "the demo data has more than one Mac")
        let expected = "\(rows) requests \u{00B7} \(headers.count) Macs"
        let line = app.staticTexts[expected]
        XCTAssertTrue(line.waitForExistence(timeout: 10), "the count line reads \(expected)")
    }

    func testSwipeDismissRemovesTheRow() {
        let app = launch()
        let r = row(app, "ask-demo-choice-plain")
        XCTAssertTrue(r.waitForExistence(timeout: 10))
        r.swipeLeft()
        app.buttons["Dismiss"].tap()
        waitGone(r)
        waitForBadge(app, 3)
    }

    func testTypedAnswerOnTheRequestPageReturnsToWaiting() {
        let app = launch()
        XCTAssertTrue(app.staticTexts["title-ask-demo-approve"].waitForExistence(timeout: 10))
        app.staticTexts["title-ask-demo-approve"].tap()
        let field = app.textFields["request-text"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        field.typeText("ship it")
        app.buttons["request-send"].tap()
        XCTAssertTrue(app.navigationBars["Waiting"].waitForExistence(timeout: 5))
        waitGone(row(app, "ask-demo-approve"))
    }

    func testChooseOpensTheChoiceSheet() {
        let app = launch()
        let choose = app.buttons["choose-ask-demo-choice-plain"]
        XCTAssertTrue(choose.waitForExistence(timeout: 10))
        choose.tap()
        XCTAssertTrue(app.buttons["choice-option-1"].waitForExistence(timeout: 5))
        app.buttons["choice-option-1"].tap()
        waitGone(row(app, "ask-demo-choice-plain"))
    }

    func testAnsweredRequestAppearsInHistoryUnderToday() {
        let app = launch()
        XCTAssertTrue(row(app, "ask-demo-approve").waitForExistence(timeout: 10))
        app.buttons["approve-ask-demo-approve"].tap()
        waitGone(row(app, "ask-demo-approve"))
        app.tabBars.buttons.element(boundBy: 1).tap()
        XCTAssertTrue(app.navigationBars["History"].waitForExistence(timeout: 5))
        let pill = app.staticTexts["pill-ask-demo-approve"]
        XCTAssertTrue(pill.waitForExistence(timeout: 5))
        XCTAssertEqual(pill.label, "approve · the app")
        XCTAssertTrue(app.staticTexts["Today"].exists)
        XCTAssertTrue(app.staticTexts["Yesterday"].exists)
        // The seeded outcomes read as specified.
        XCTAssertEqual(app.staticTexts["pill-ask-demo-h2"].label, "dismissed")
        XCTAssertEqual(app.staticTexts["pill-ask-demo-h3"].label, "closed on Home")
    }

    func testHistoryRowOpensTheReadOnlyPage() {
        let app = XCUIApplication()
        app.launchArguments = ["-bosunDemo", "-bosunTab", "history"]
        app.launch()
        let row = app.descendants(matching: .any)["history-ask-demo-h1"].firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        row.tap()
        XCTAssertTrue(app.navigationBars["Request"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Run the database migration?"].exists)
        XCTAssertTrue(app.staticTexts["approve · notification"].exists)
        XCTAssertFalse(app.buttons["request-approve"].exists)
        XCTAssertFalse(app.textFields["request-text"].exists)
    }
}
