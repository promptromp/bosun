import CoreGraphics
import XCTest

@testable import BosunCodec

final class LayoutRulesTests: XCTestCase {
  /// A text 200 points long on one line of 20 points.
  private func fit(
    _ kind: TextFit.Kind, width: Double, height: Double = 20, full: Double = 20, row: Double = 0,
    text: String = String(repeating: "a", count: 40)
  ) -> TextFit {
    TextFit(
      id: "t", kind: kind, text: text, width: width, height: height, lineWidth: 200, lineHeight: 20,
      fullHeight: full, rowWidth: row)
  }

  func testAWholeTextIsNoFault() {
    for kind in [TextFit.Kind.pill, .control, .title, .besidePill, .capsuleField] {
      XCTAssertNil(LayoutRules.fault(fit(kind, width: 200)), "\(kind)")
    }
  }

  func testAPillOrControlThatWrapsIsAFault() {
    XCTAssertEqual(
      LayoutRules.fault(fit(.pill, width: 100, height: 40, full: 40, text: "waits on you")),
      "t: the pill \"waits on you\" wraps onto 2 lines")
    XCTAssertEqual(
      LayoutRules.fault(fit(.control, width: 10, height: 140, full: 140, text: "Dictate")),
      "t: the label \"Dictate\" wraps onto 7 lines")
  }

  func testACutTextIsAFaultOnlyBelowTwelveCharacters() {
    // 40 characters in 200 points: 50 points show 10 of them, 60 points 12.
    XCTAssertEqual(
      LayoutRules.fault(fit(.control, width: 50)),
      "t: the label \"\(String(repeating: "a", count: 40))\" is cut to 10 characters")
    XCTAssertNil(LayoutRules.fault(fit(.control, width: 60)))
    XCTAssertNotNil(LayoutRules.fault(fit(.title, width: 50)))
    XCTAssertNil(LayoutRules.fault(fit(.title, width: 60)))
    // A title of two lines cut: it shows the share of its whole height it got.
    XCTAssertNil(LayoutRules.fault(fit(.title, width: 100, height: 40, full: 80)))
    XCTAssertEqual(LayoutRules.visible(fit(.title, width: 100, height: 40, full: 80), lines: 2), 20)
  }

  func testAShortTextCutAtAllIsJudgedByItsLength() {
    // "Stop" is shorter than 12: cut to 3 of 4 is still under its whole length.
    XCTAssertNotNil(LayoutRules.fault(fit(.control, width: 150, text: "Stop")))
  }

  func testATitleBesideAPillKeepsItsShareOfTheRow() {
    let squeezed = fit(.besidePill, width: 60, height: 40, full: 120, row: 300)
    XCTAssertEqual(
      LayoutRules.fault(squeezed),
      "t: a pill takes the room of \"\(String(repeating: "a", count: 40))\", cut with 20% of its row")
    // Cut with 70% of its row: a long title, not a pill's fault, and it shows more than 12 characters.
    XCTAssertNil(LayoutRules.fault(fit(.besidePill, width: 210, height: 40, full: 60, row: 300)))
  }

  func testACapsuleFieldOnTwoLinesIsAFault() {
    XCTAssertEqual(
      LayoutRules.fault(fit(.capsuleField, width: 200, height: 40, full: 40, text: "a long reply")),
      "t: the text in a capsule field runs onto 2 lines, past its rounded ends")
  }

  func testNothingMeasuredYetIsNoFault() {
    XCTAssertNil(LayoutRules.fault(fit(.pill, width: 0)))
    XCTAssertNil(LayoutRules.fault(fit(.pill, width: 100, text: "")))
  }

  func testThePillGoesUnderTheTitleWhenItWouldTakeItsRoom() {
    XCTAssertEqual(LayoutRules.pillPlacement(rowWidth: 343, pillWidth: 60, spacing: 12), .beside)
    XCTAssertEqual(LayoutRules.pillPlacement(rowWidth: 343, pillWidth: 150, spacing: 12), .below)
    // 35% of 300 is 105: a 93-point pill and 12 of spacing just fit.
    XCTAssertEqual(LayoutRules.pillPlacement(rowWidth: 300, pillWidth: 93, spacing: 12), .beside)
    XCTAssertEqual(LayoutRules.pillPlacement(rowWidth: 300, pillWidth: 96, spacing: 12), .below)
  }

  func testOverlapsNeedMoreThanTouching() {
    let first = CGRect(x: 0, y: 0, width: 100, height: 50)
    XCTAssertFalse(LayoutRules.overlaps(first, CGRect(x: 100, y: 0, width: 50, height: 50)))
    XCTAssertFalse(LayoutRules.overlaps(first, CGRect(x: 99.5, y: 0, width: 50, height: 50)))
    XCTAssertTrue(LayoutRules.overlaps(first, CGRect(x: 90, y: 10, width: 50, height: 50)))
  }

  func testOverlapFaults() {
    let area = CGRect(x: 0, y: 100, width: 375, height: 500)
    let row = LayoutRules.Element(
      id: "row", frame: CGRect(x: 0, y: 500, width: 375, height: 80), isButton: true)
    let send = LayoutRules.Element(
      id: "send", frame: CGRect(x: 300, y: 540, width: 60, height: 30), isButton: true)
    let list = LayoutRules.Element(id: "list", frame: area, isButton: false)
    let under = LayoutRules.Element(
      id: "under", frame: CGRect(x: 0, y: 650, width: 375, height: 40), isButton: true)
    let circle = LayoutRules.Element(
      id: "compose-open", frame: CGRect(x: 300, y: 520, width: 60, height: 60), isButton: true)
    // A button inside a row is held whole by it: no overlap. Under the tab bar is outside the area.
    XCTAssertEqual(LayoutRules.overlapFaults([row, send, list, under], area: area), [])
    let cut = LayoutRules.Element(
      id: "cut", frame: CGRect(x: 0, y: 545, width: 320, height: 25), isButton: true)
    XCTAssertEqual(LayoutRules.overlapFaults([row, cut, send], area: area), ["cut and send overlap"])
    // The circle over a row mid-list is the pattern; at the foot of the list it is a fault.
    XCTAssertEqual(LayoutRules.overlapFaults([row, circle], area: area, floating: ["compose-open"]), [])
    XCTAssertEqual(
      LayoutRules.overlapFaults([row, list, circle], area: area, floating: ["compose-open"], atFoot: true),
      ["compose-open covers row at the foot of the list"])
    // What a floating button holds (its own glyph) is part of it, never covered by it.
    let glyph = LayoutRules.Element(
      id: "faceid", frame: CGRect(x: 318, y: 538, width: 24, height: 24), isButton: false)
    XCTAssertEqual(
      LayoutRules.overlapFaults([glyph, circle], area: area, floating: ["compose-open"], atFoot: true), [])
  }

  func testAButtonSqueezedIntoAColumnIsAFault() {
    let tall = LayoutRules.Element(
      id: "compose-to", frame: CGRect(x: 71, y: 98, width: 148, height: 1856), isButton: true)
    let row = LayoutRules.Element(
      id: "row", frame: CGRect(x: 20, y: 0, width: 335, height: 525), isButton: true)
    let send = LayoutRules.Element(
      id: "send", frame: CGRect(x: 300, y: 0, width: 60, height: 44), isButton: true)
    let text = LayoutRules.Element(
      id: "text", frame: CGRect(x: 0, y: 0, width: 40, height: 400), isButton: false)
    // A keyboard's icon button is narrow and taller than wide, but no label wraps in it.
    let icon = LayoutRules.Element(
      id: "assistantUndo", frame: CGRect(x: 0, y: 0, width: 22, height: 49), isButton: true)
    XCTAssertEqual(
      LayoutRules.columnFaults([tall, row, send, text, icon], screenWidth: 375),
      ["compose-to: a button 148 points wide and 1856 tall, its label wrapping"])
    // In a narrow column the rule measures against the column, not the screen.
    let narrowRow = LayoutRules.Element(
      id: "row", frame: CGRect(x: 0, y: 0, width: 288, height: 855), isButton: true)
    XCTAssertEqual(LayoutRules.columnFaults([narrowRow], screenWidth: 320), [])
  }

  func testTheReportIsSortedAndEmptyWhenClear() {
    XCTAssertEqual(LayoutRules.report(["b", "a"]), "a\nb")
    XCTAssertEqual(LayoutRules.report([String]()), "")
  }

  func testTheStressNamesStayWithinWhatThePhoneTakes() {
    let now = Date(timeIntervalSince1970: 1_790_000_000)
    let macs = DemoData.stressed(DemoData.withCompose(DemoData.macs(now: now), now: now))
    let names = macs.map { $0.status.name ?? "" }
    XCTAssertEqual(Set(names).count, macs.count)
    XCTAssertTrue(names.allSatisfy { $0.count <= MacTitle.maxLength && $0.count >= 36 }, "\(names)")
    XCTAssertEqual(names.map { MacTitle.named($0) }, names)
    let doing = macs.flatMap(\.status.activity).compactMap(\.doing)
    XCTAssertFalse(doing.isEmpty)
    XCTAssertTrue(doing.allSatisfy { $0.count <= WindowActivity.maxDoingLength && $0.count > 100 })
    let items = macs.flatMap(\.status.items)
    XCTAssertEqual(items.count, 3)
    XCTAssertTrue(items.allSatisfy { $0.title.count > 80 && $0.title.count <= ComposedItem.textLimit })
    XCTAssertEqual(items.compactMap(\.workingIn), ["acme-invoice-exporter-api-review-billing"])
    let windows = macs.flatMap(\.status.activity).map(\.window)
    XCTAssertTrue(
      windows.allSatisfy { $0 == WindowName.clean($0) && $0.count == WindowName.maxLength }, "\(windows)")
    let asks = DemoData.stressed(DemoData.asks(now: now))
    XCTAssertTrue(asks.allSatisfy { $0.window.hasPrefix("acme-invoice-exporter-") })
    let pending = DemoData.stressed(DemoData.pendingCompose(now: now))
    XCTAssertEqual(pending.text, DemoData.stressTitle)
  }

  func testTheStressedMacsSurviveTheirCodec() throws {
    let now = Date(timeIntervalSince1970: 1_790_000_000)
    let macs = DemoData.stressed(DemoData.withCompose(DemoData.macs(now: now), now: now))
    for mac in macs {
      let data = try JSONLines.encoder().encode(mac.status)
      let back = try JSONLines.decoder().decode(MacStatus.self, from: data)
      XCTAssertEqual(back.name, mac.status.name)
      XCTAssertEqual(back.activity.map(\.window), mac.status.activity.map(\.window))
    }
  }
}
