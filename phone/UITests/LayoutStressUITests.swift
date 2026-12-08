// The layout checks (docs/design/phone-layout.md): every screen of `LayoutScreens` in the stress fixture, scrolled
// to its foot, fails on a cut or wrapped text the app's measuring reports and on an overlap at rest. A fault
// another task fixes is an expected failure that names it (`LayoutScreens.known`). `phone/build.sh layout` runs
// it on the iPhone SE and in the iPad's narrow column.
import XCTest

@MainActor
final class LayoutStressUITests: XCTestCase {
  override func setUp() {
    continueAfterFailure = true
    XCUIDevice.shared.appearance = .light
  }

  func testTheLargestTextSize() { check(size: LayoutScreens.largest, label: "largest") }

  func testTheDefaultTextSize() { check(size: LayoutScreens.standard, label: "default") }

  private func check(size: [String], label: String) {
    for screen in LayoutScreens.all {
      let run = LayoutRun.launch(screen, size: size)
      var faults = Set<String>()
      run.pages { page, atFoot in
        faults.formUnion(run.faults)
        let (all, area) = run.elements()
        faults.formUnion(
          LayoutRules.overlapFaults(all, area: area, floating: LayoutScreens.floating, atFoot: atFoot))
        let width = LayoutScreens.contentWidth ?? Double(area.width)
        faults.formUnion(LayoutRules.columnFaults(all, screenWidth: width))
        if page == 0 { attach(run.app, "\(label)-\(screen.name)") }
      }
      for fault in faults.sorted() { report("\(screen.name) (\(label)): \(fault)", fault: fault) }
      run.app.terminate()
    }
  }

  private func report(_ line: String, fault: String) {
    if let known = LayoutScreens.known.first(where: { fault.hasPrefix($0.prefix) }) {
      let options = XCTExpectedFailure.Options()
      options.isStrict = false
      XCTExpectFailure("fixed by \(known.owner)", options: options) { XCTFail(line) }
    } else {
      XCTFail(line)
    }
  }

  private func attach(_ app: XCUIApplication, _ name: String) {
    let shot = XCTAttachment(screenshot: app.screenshot())
    shot.name = name
    shot.lifetime = .deleteOnSuccess
    add(shot)
  }
}
