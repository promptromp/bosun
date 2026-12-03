// Settings tab in demo mode: the Version row's seven taps, and a switch that reads back.
import XCTest

@MainActor
final class SettingsUITests: XCTestCase {
    override func setUp() { continueAfterFailure = false }

    /// `-bosunTapWindow 30`: XCUITest's seven taps take about 6 s, over the real rule's 3 s (the rule is
    /// unit-tested in TapUnlockTests); the app's DEBUG build accepts a wider window.
    private func launch(extra: [String] = []) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-bosunDemo", "-bosunTab", "settings", "-bosunResetDiagnostics"] + extra
        app.launch()
        return app
    }

    private func element(_ app: XCUIApplication, _ id: String) -> XCUIElement {
        app.descendants(matching: .any)[id].firstMatch
    }

    private func waitUntil(_ what: String, line: UInt = #line, _ condition: () -> Bool) {
        let end = Date().addingTimeInterval(10)
        while !condition(), Date() < end { RunLoop.current.run(until: Date().addingTimeInterval(0.1)) }
        XCTAssertTrue(condition(), what, line: line)
    }

    private func scroll(_ app: XCUIApplication, to e: XCUIElement) {
        var n = 0
        while !(e.exists && e.isHittable), n < 15 {
            app.swipeUp(velocity: .slow)
            n += 1
        }
        XCTAssertTrue(e.exists && e.isHittable, "could not scroll to \(e)")
    }

    func testSevenTapsOnVersionShowAndHideDiagnostics() {
        let app = launch(extra: ["-bosunTapWindow", "30"])
        let version = element(app, "settings-version")
        scroll(app, to: version)
        // The tab bar's items are icon-only: by label the Diagnostics button is not reliably found on iOS 26's
        // floating tab bar, so count the bar's buttons (four tabs; Diagnostics is a fifth).
        let tabs = app.tabBars.buttons
        var diagnosticsShown: Bool { tabs.count >= 5 }
        XCTAssertFalse(diagnosticsShown)
        for _ in 0..<7 { version.tap() }
        waitUntil("Diagnostics tab appears") { diagnosticsShown }
        // Back on Settings (the tab bar keeps it selected); seven more take it away again.
        app.tabBars.buttons["Settings"].tap()
        scroll(app, to: version)
        for _ in 0..<7 { version.tap() }
        waitUntil("Diagnostics tab goes") { !diagnosticsShown }
    }

    func testQuietSwitchReadsBackAfterSwitchingTabs() {
        let app = launch()
        let quiet = app.switches["settings-quiet"]
        scroll(app, to: quiet)
        XCTAssertEqual(quiet.value as? String, "0")
        quiet.switches.firstMatch.tap()
        waitUntil("quiet is on") { quiet.value as? String == "1" }
        app.tabBars.buttons["Waiting"].tap()
        app.tabBars.buttons["Settings"].tap()
        let again = app.switches["settings-quiet"]
        scroll(app, to: again)
        XCTAssertEqual(again.value as? String, "1")
    }
}
