// The gallery (docs/design/phone-layout.md): a picture of every screen of `LayoutScreens` in the stress fixture,
// page by page, at the default and the largest text size, light and dark. `phone/build.sh gallery` runs it on the
// iPhone SE and an iPad (full and narrow) and makes one page of them; each picture goes to BOSUN_GALLERY_DIR
// (TEST_RUNNER_ prefix) as <BOSUN_GALLERY_LABEL>-<size>-<appearance>-<screen>-<page>.png.
import XCTest

@MainActor
final class GalleryUITests: XCTestCase {
  override func setUp() { continueAfterFailure = true }

  override func tearDown() { XCUIDevice.shared.appearance = .light }

  func testDefaultLight() throws { try pictures(size: LayoutScreens.standard, "default", .light) }
  func testDefaultDark() throws { try pictures(size: LayoutScreens.standard, "default", .dark) }
  func testLargestLight() throws { try pictures(size: LayoutScreens.largest, "largest", .light) }
  func testLargestDark() throws { try pictures(size: LayoutScreens.largest, "largest", .dark) }

  private var folder: URL? {
    let dir = ProcessInfo.processInfo.environment["BOSUN_GALLERY_DIR"] ?? ""
    return dir.isEmpty ? nil : URL(fileURLWithPath: dir)
  }

  private var label: String {
    let label = ProcessInfo.processInfo.environment["BOSUN_GALLERY_LABEL"] ?? ""
    return label.isEmpty ? "phone" : label
  }

  private func pictures(size: [String], _ sizeName: String, _ appearance: XCUIDevice.Appearance) throws {
    // Not asked for (a plain uitest run): the gallery is `phone/build.sh gallery`'s, about ten minutes a device.
    guard let folder else { throw XCTSkip("BOSUN_GALLERY_DIR is not set") }
    XCUIDevice.shared.appearance = appearance
    let shade = appearance == .dark ? "dark" : "light"
    for screen in LayoutScreens.all {
      let run = LayoutRun.launch(screen, size: size)
      run.pages(limit: screen.pages) { page, atFoot in
        guard !atFoot else { return }
        let png = XCUIScreen.main.screenshot().pngRepresentation
        let name = "\(label)-\(sizeName)-\(shade)-\(screen.name)-\(page).png"
        try? png.write(to: folder.appendingPathComponent(name))
      }
      run.app.terminate()
    }
  }
}
