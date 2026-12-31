// The screens the layout checks and the gallery go through (docs/design/phone-layout.md), each in the stress
// fixture with the measuring on, and what both share: launching one, reading the report, scrolling it through.
import XCTest

struct LayoutScreen: Sendable {
  let name: String
  let args: [String]
  /// How many pages down the gallery shows at most (the checks go to the foot).
  var pages = 3
  /// A long reply in the reply field (a composed item's page).
  var reply = false
  /// The element that shows the screen is as its name says, when that comes after the page itself.
  var ready: String?
}

enum LayoutScreens {
  static let base = [
    "-bosunDemo", "-bosunDemoCompose", "-bosunDemoProposal", "-bosunDemoCommand", "-bosunDemoStress",
    "-bosunLayoutAudit",
  ]

  static let all: [LayoutScreen] = [
    LayoutScreen(name: "waiting", args: ["-bosunTab", "waiting"], pages: 10),
    LayoutScreen(name: "request", args: ["-bosunTab", "waiting", "-bosunOpen", "first"]),
    LayoutScreen(
      name: "proposal", args: ["-bosunTab", "waiting", "-bosunOpen", "proposal:demo:compose00000000kim"]),
    LayoutScreen(name: "compose", args: ["-bosunTab", "compose"], pages: 2),
    LayoutScreen(
      name: "compose-photos", args: ["-bosunTab", "compose", "-bosunComposerPhotos", "4"], pages: 2),
    LayoutScreen(
      name: "item", args: ["-bosunTab", "waiting", "-bosunOpen", "task:2026-12-07/kyg4gd"], reply: true),
    LayoutScreen(
      name: "item-photos",
      args: ["-bosunTab", "waiting", "-bosunOpen", "task:2026-12-07/kyg4gd", "-bosunComposerPhotos", "2"],
      reply: true),
    LayoutScreen(
      name: "waiting-unsent",
      args: ["-bosunTab", "waiting", "-bosunDemoUnsent", "ask-demo-approve", "-bosunUnfold"], pages: 4),
    LayoutScreen(
      name: "request-unsent",
      args: [
        "-bosunTab", "waiting", "-bosunDemoUnsent", "ask-demo-approve", "-bosunOpen", "ask-demo-approve",
      ]),
    // The last save failed: the line says why (task:2026-12-15/x89grr).
    LayoutScreen(
      name: "waiting-unsent-failed",
      args: [
        "-bosunTab", "waiting", "-bosunDemoUnsent", "ask-demo-approve", "-bosunDemoSendFailure",
        "-bosunUnfold",
      ], pages: 4),
    LayoutScreen(
      name: "request-unsent-failed",
      args: [
        "-bosunTab", "waiting", "-bosunDemoUnsent", "ask-demo-approve", "-bosunDemoSendFailure", "-bosunOpen",
        "ask-demo-approve",
      ]),
    // bosun's notice, which asks nothing (task:2026-12-30/ht4qwt).
    LayoutScreen(name: "waiting-notice", args: ["-bosunTab", "waiting", "-bosunDemoNotice"], pages: 1),
    LayoutScreen(
      name: "request-notice",
      args: ["-bosunTab", "waiting", "-bosunDemoNotice", "-bosunOpen", "notice:acme-api:3752e5471b0c7751"]),
    LayoutScreen(name: "pending", args: ["-bosunTab", "waiting", "-bosunOpen", "pending"], pages: 2),
    LayoutScreen(name: "history", args: ["-bosunTab", "history"], pages: 5),
    // A closed notice among the rest (task:2026-12-30/09rm3v).
    LayoutScreen(name: "history-notice", args: ["-bosunTab", "history", "-bosunDemoNotice"], pages: 1),
    LayoutScreen(name: "macs", args: ["-bosunTab", "macs"], pages: 4),
    LayoutScreen(name: "mac", args: ["-bosunTab", "macs", "-bosunOpenMac", "Home"], pages: 4),
    LayoutScreen(
      name: "schedule", args: ["-bosunTab", "macs", "-bosunOpenMac", "Home", "-bosunOpenScheduleEdit"]),
    LayoutScreen(name: "settings", args: ["-bosunTab", "settings"], pages: 4),
    LayoutScreen(name: "diagnostics", args: ["-bosunTab", "diagnostics"]),
    // Send diagnostics pressed in the demo, which sends nothing: failed, with share and copy (task:2026-12-16/jwtfnb).
    LayoutScreen(
      name: "diagnostics-send-failed", args: ["-bosunTab", "diagnostics", "-bosunDemoDiagnostics"], pages: 8,
      ready: "diagnostics-line"),
    LayoutScreen(
      name: "card", args: ["-bosunTab", "diagnostics", "-bosunDiagnosticsPage", "Card"], pages: 8),
  ]

  /// Faults that another task fixes, by the start of the fault's line: an expected failure that names it, until
  /// that task's pull request removes its line here.
  static let known: [(prefix: String, owner: String)] = []

  /// Buttons that float over the content (the compose circle, the chat composer's mic, Send, + and its photos with
  /// their remove buttons, pinned at the foot of the compose sheet and of an item's thread): checked at the foot of the
  /// list, where the content must clear them.
  static let floating: Set<String> = Set(
    ["compose-open"]
      + ["compose", "reply"].flatMap { prefix in
        ["send", "mic", "attach"].map { "\(prefix)-\($0)" }
          + (1...4).flatMap { ["\(prefix)-photo-\($0)", "\(prefix)-photo-\($0)-remove"] }
      })

  /// The chat composer's parts, pinned at the foot of the compose sheet and of an item's thread: the page swipes
  /// start above them.
  static let pinned: Set<String> = floating.subtracting(["compose-open"])
    .union(["compose-text", "reply-text"])

  static let largest = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXXXL"]
  static let standard = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryL"]
  static let reply =
    "Keep the column order as it is, and add the grand total under the March invoices before the export runs."

  /// `BOSUN_LAYOUT_WIDTH` (TEST_RUNNER_ prefix, `phone/build.sh`): the narrow iPad column, as `-bosunWidth`.
  static var width: [String] {
    contentWidth.map { ["-bosunWidth", String(Int($0))] } ?? []
  }

  /// The narrow column's width in points, nil when the app has the whole screen.
  static var contentWidth: Double? {
    Double(ProcessInfo.processInfo.environment["BOSUN_LAYOUT_WIDTH"] ?? "")
  }
}

@MainActor
struct LayoutRun {
  let app: XCUIApplication

  /// Launches the screen, in `shade`, and waits for its report to settle.
  static func launch(_ screen: LayoutScreen, size: [String], shade: Shade = .light) -> LayoutRun {
    let app = XCUIApplication()
    app.launchArguments = LayoutScreens.base + screen.args + size + LayoutScreens.width + shade.arguments
    // The reply already in the field (`ComposerDemo.text`), never typed: typing leaves the keyboard up, which a swipe
    // does not take down on an iPad, and a page read under it scrolls too little and seems to end mid-list.
    if screen.reply { app.launchEnvironment["BOSUN_COMPOSER_TEXT"] = LayoutScreens.reply }
    app.launch()
    let run = LayoutRun(app: app)
    XCTAssertTrue(run.report.waitForExistence(timeout: 15), "\(screen.name): no layout report")
    if screen.reply {
      let field = app.descendants(matching: .any)["reply-text"]
      XCTAssertTrue(field.waitForExistence(timeout: 5), "\(screen.name): the reply")
    }
    if let ready = screen.ready {
      let element = app.descendants(matching: .any)[ready].firstMatch
      XCTAssertTrue(element.waitForExistence(timeout: 30), "\(screen.name): no \(ready)")
    }
    run.settle()
    return run
  }

  var report: XCUIElement { app.descendants(matching: .any)["layout-faults"] }

  /// The report once two readings half a second apart agree (the measuring reports as layout ends).
  @discardableResult func settle() -> [String] {
    var last = faults
    for _ in 0..<8 {
      Thread.sleep(forTimeInterval: 0.5)
      let now = faults
      if now == last { return now }
      last = now
    }
    return last
  }

  var faults: [String] {
    let label = report.label
    return label == "none" ? [] : label.split(separator: "\n").map(String.init)
  }

  /// The screen's elements as the overlap check reads them, and the content's area between its bars.
  func elements() -> (all: [LayoutRules.Element], area: CGRect) {
    guard let root = try? app.snapshot() else { return ([], .zero) }
    var found: [LayoutRules.Element] = []
    var top = root.frame.minY
    var bottom = root.frame.maxY
    func walk(_ node: XCUIElementSnapshot) {
      switch node.elementType {
      case .navigationBar: top = max(top, node.frame.maxY)
      case .tabBar: bottom = min(bottom, node.frame.minY)
      default: break
      }
      if !node.identifier.isEmpty, node.identifier != "layout-faults", !node.frame.isEmpty {
        found.append(
          LayoutRules.Element(id: node.identifier, frame: node.frame, isButton: node.elementType == .button))
      }
      node.children.forEach(walk)
    }
    walk(root)
    let area = CGRect(x: root.frame.minX, y: top, width: root.frame.width, height: max(bottom - top, 0))
    return (found, area)
  }

  /// Goes down the screen a page at a time to its foot (at most `limit` pages), `visit` at each new page with its
  /// number, and once more at the foot with `atFoot` (a swipe that moved nothing: the page `visit` last saw).
  func pages(limit: Int = 16, visit: (_ page: Int, _ atFoot: Bool) -> Void) {
    var before = elements().all.map(\.frame)
    visit(0, false)
    for page in 1..<max(limit, 1) {
      swipeContent()
      settle()
      let now = elements().all.map(\.frame)
      if now == before {
        visit(page, true)
        return
      }
      visit(page, false)
      before = now
    }
  }

  /// A slow swipe up in the content above the chat composer pinned at the foot. The screen's centre, where
  /// `swipeUp` starts, lies on the composer once photos make it tall (the SE, the iPad's column at the largest size),
  /// and a swipe there moves nothing, which would read as the foot of a list never scrolled.
  func swipeContent() {
    let (all, area) = elements()
    let composerTop = all.filter { LayoutScreens.pinned.contains($0.id) && area.intersects($0.frame) }
      .map(\.frame.minY).min()
    let bottom = min(composerTop ?? area.maxY, area.maxY)
    let height = bottom - area.minY
    guard height > 60 else {
      app.swipeUp(velocity: .slow)
      return
    }
    let origin = app.coordinate(withNormalizedOffset: .zero)
    let start = origin.withOffset(CGVector(dx: area.midX, dy: area.minY + height * 0.85))
    let end = origin.withOffset(CGVector(dx: area.midX, dy: area.minY + height * 0.1))
    start.press(forDuration: 0.05, thenDragTo: end, withVelocity: .slow, thenHoldForDuration: 0.1)
  }
}
