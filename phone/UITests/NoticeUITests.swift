// bosun's notice that an approval went to the wrong window (`-bosunDemoNotice`): its card, its page and the Lock
// Screen card's preview, as pictures.
import XCTest

@MainActor
final class NoticeUITests: XCTestCase {
  private let notice = "notice:acme-api:3752e5471b0c7751"

  override func setUp() { continueAfterFailure = false }

  override func tearDown() { XCUIDevice.shared.appearance = .light }

  private func launch(_ extra: [String]) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-bosunDemo", "-bosunDemoNotice"] + extra
    app.launch()
    return app
  }

  /// Written to BOSUN_SHOTS_DIR when set (`phone/build.sh uitest`), and always attached to the result.
  private func shot(_ name: String) {
    let screenshot = XCUIScreen.main.screenshot()
    let attachment = XCTAttachment(screenshot: screenshot)
    attachment.name = name
    attachment.lifetime = .keepAlways
    add(attachment)
    let dir = ProcessInfo.processInfo.environment["BOSUN_SHOTS_DIR"] ?? ""
    guard !dir.isEmpty else { return }
    let file = URL(fileURLWithPath: dir).appendingPathComponent("\(name).png")
    try? screenshot.pngRepresentation.write(to: file)
  }

  private func shots(_ shade: String) {
    var app = launch(["-bosunTab", "waiting"])
    XCTAssertTrue(app.staticTexts["title-\(notice)"].waitForExistence(timeout: 10))
    shot("notice-waiting-\(shade)")
    app.terminate()
    app = launch(["-bosunTab", "waiting", "-bosunOpen", notice])
    XCTAssertTrue(app.navigationBars["Request"].waitForExistence(timeout: 10))
    shot("notice-page-\(shade)")
    app.terminate()
    app = launch(["-bosunTab", "diagnostics", "-bosunDiagnosticsPage", "Card"])
    let preview = app.staticTexts["Notice"].firstMatch
    XCTAssertTrue(preview.waitForExistence(timeout: 10))
    for _ in 0..<8 { app.swipeUp() }
    shot("notice-card-\(shade)")
  }

  func testPicturesLight() { shots("light") }

  func testPicturesDark() {
    XCUIDevice.shared.appearance = .dark
    shots("dark")
  }
}
