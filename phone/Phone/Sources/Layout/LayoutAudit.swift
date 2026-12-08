// The layout checks' measuring (docs/design/phone-layout.md). DEBUG builds only, and only with `-bosunLayoutAudit`:
// a text marked with `layoutAudit` is measured against what it needs (`TextFit`), the codec's `LayoutRules` say
// whether that is a fault, and the faults on screen are the label of one accessibility element, `layout-faults`, in
// a window of its own above the app's, so that the UI tests read it over any sheet. In a release build, and in a
// debug one without the argument, `layoutAudit` changes nothing.
import SwiftUI
import UIKit

enum LayoutAudit {
  /// The element the UI tests read: "none", or the faults on screen, one per line.
  static let identifier = "layout-faults"

  static var enabled: Bool {
    #if DEBUG
      ProcessInfo.processInfo.arguments.contains("-bosunLayoutAudit")
    #else
      false
    #endif
  }
}

extension View {
  /// Measures this text, laid out in `font`, and reports it as `kind` breaks its rule (`LayoutRules.fault`).
  /// `id` names it in the report, unique on screen (a row's id in it).
  @ViewBuilder func layoutAudit(_ id: String, _ kind: TextFit.Kind, text: String, font: Font) -> some View {
    #if DEBUG
      if LayoutAudit.enabled {
        modifier(LayoutAuditModifier(id: id, kind: kind, text: text, font: font))
      } else {
        self
      }
    #else
      self
    #endif
  }

  /// On the app's root: puts the report's window up at launch, so that "none" is there before any audited text.
  @ViewBuilder func layoutAuditReporter() -> some View {
    #if DEBUG
      if LayoutAudit.enabled { onAppear { LayoutAuditReport.shared.start() } } else { self }
    #else
      self
    #endif
  }

  /// The row a `besidePill` title shares with a pill: its width, for the title's measuring.
  @ViewBuilder func layoutAuditRow() -> some View {
    #if DEBUG
      if LayoutAudit.enabled { modifier(LayoutAuditRowModifier()) } else { self }
    #else
      self
    #endif
  }
}

#if DEBUG
  private struct RowWidthKey: EnvironmentKey {
    static let defaultValue: CGFloat = 0
  }

  extension EnvironmentValues {
    fileprivate var layoutAuditRowWidth: CGFloat {
      get { self[RowWidthKey.self] }
      set { self[RowWidthKey.self] = newValue }
    }
  }

  private struct LayoutAuditRowModifier: ViewModifier {
    @State private var width: CGFloat = 0

    func body(content: Content) -> some View {
      content
        .environment(\.layoutAuditRowWidth, width)
        .onGeometryChange(for: CGFloat.self) {
          $0.size.width
        } action: {
          width = $0
        }
    }
  }

  /// The text as laid out, and two hidden copies of it: one line whole (its natural width and a line's height),
  /// and the height it needs at the width it was given with no line limit.
  private struct LayoutAuditModifier: ViewModifier {
    let id: String
    let kind: TextFit.Kind
    let text: String
    let font: Font
    @Environment(\.layoutAuditRowWidth) private var rowWidth
    @State private var given = CGSize.zero
    @State private var line = CGSize.zero
    @State private var full: CGFloat = 0

    func body(content: Content) -> some View {
      content
        .onGeometryChange(for: CGSize.self) {
          $0.size
        } action: {
          given = $0
        }
        .background(alignment: .topLeading) {
          ZStack(alignment: .topLeading) {
            Text(verbatim: text).font(font).fixedSize()
              .onGeometryChange(for: CGSize.self) {
                $0.size
              } action: {
                line = $0
              }
            Text(verbatim: text).font(font).frame(width: max(given.width, 1), alignment: .leading)
              .fixedSize(horizontal: false, vertical: true)
              .onGeometryChange(for: CGFloat.self) {
                $0.size.height
              } action: {
                full = $0
              }
          }
          .hidden()
          .accessibilityHidden(true)
        }
        .onChange(of: Reading(given: given, line: line, full: full, row: rowWidth), initial: true) { _, _ in
          report()
        }
        .onDisappear { LayoutAuditReport.shared.set(id, nil) }
    }

    private struct Reading: Equatable {
      let given: CGSize
      let line: CGSize
      let full: CGFloat
      let row: CGFloat
    }

    private func report() {
      let fit = TextFit(
        id: id, kind: kind, text: text, width: given.width, height: given.height, lineWidth: line.width,
        lineHeight: line.height, fullHeight: full, rowWidth: rowWidth)
      LayoutAuditReport.shared.set(id, LayoutRules.fault(fit))
    }
  }

  /// The faults on screen, as the label of `LayoutAudit.identifier` in a two-point window above the app's.
  @MainActor final class LayoutAuditReport {
    static let shared = LayoutAuditReport()
    private var faults: [String: String] = [:]
    private var window: UIWindow?
    private let label = UILabel()

    func start() { install() }

    func set(_ id: String, _ fault: String?) {
      install()
      guard faults[id] != fault else { return }
      faults[id] = fault
      let report = LayoutRules.report(faults.values)
      label.accessibilityLabel = report.isEmpty ? "none" : report
    }

    private func install() {
      guard window == nil,
        let scene = UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene }).first
      else { return }
      let window = UIWindow(windowScene: scene)
      window.frame = CGRect(x: 0, y: 0, width: 2, height: 2)
      window.windowLevel = .alert + 1
      window.isUserInteractionEnabled = false
      let root = UIViewController()
      root.view.backgroundColor = .clear
      label.frame = CGRect(x: 0, y: 0, width: 2, height: 2)
      label.alpha = 0.02
      label.isAccessibilityElement = true
      label.accessibilityIdentifier = LayoutAudit.identifier
      label.accessibilityLabel = "none"
      root.view.addSubview(label)
      window.rootViewController = root
      window.isHidden = false
      self.window = window
    }
  }
#endif
