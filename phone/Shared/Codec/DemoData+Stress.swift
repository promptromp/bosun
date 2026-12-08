// The stress fixture (`-bosunDemoStress`, docs/design/phone-layout.md): the demo with the longest names bosun
// really sends, so that the layout checks and the gallery see a row at its fullest. Every name stays within what
// the Mac side allows (a Mac's name as macOS writes it, a window's and a project's name as sessions.yml takes them,
// a title as the ledger keeps it), and all are fictional.
import Foundation

extension DemoData {
  /// A Mac's name as macOS writes it for a long owner's name and model, with the demo Mac's own name last so that
  /// two Macs still differ, near the 40 characters the phone shows (`MacTitle.maxLength`):
  /// "Maximiliana's MacBook Pro M4 Max Studio".
  static func stressMacName(_ deployment: String) -> String {
    String("Maximiliana's MacBook Pro M4 Max \(deployment)".prefix(MacTitle.maxLength))
  }

  /// A window's name as long as the phone takes one (`WindowName.maxLength`, 40), the demo window's own name in it:
  /// "acme-invoice-exporter-api-review-billing".
  static func stressWindow(_ window: String) -> String {
    WindowName.clean("acme-invoice-exporter-\(window)-review-billing-reconciliation")
  }

  static let stressProject = "acme-invoice-exporter-backend-billing"
  static let stressTitle =
    "Reconcile the March invoice exports with the ledger, then reopen the billing ticket in review"
  /// Near the 120 characters a Mac sends (`WindowActivity.maxDoingLength`).
  static let stressDoing =
    "running the invoice-exporter integration tests against the staging ledger, then the March reconciliation"

  /// The Macs with the stress names: each Mac's name, its windows' names and what they do, and the composed
  /// items' titles, windows and projects.
  static func stressed(_ macs: [MacRecord]) -> [MacRecord] {
    macs.map { mac in
      var record = mac
      record.status.name = stressMacName(mac.deployment)
      record.status.activity = mac.status.activity.map { entry in
        var long = entry
        long.window = stressWindow(entry.window)
        if entry.doing != nil { long.doing = stressDoing }
        return long
      }
      record.status.projects = mac.status.projects.map { "\($0)-backend-billing" }
      record.status.items = mac.status.items.map(stressed)
      return record
    }
  }

  static func stressed(_ item: ComposedItem) -> ComposedItem {
    var long = item
    long.title = "\(item.title), then reconcile it with the March ledger and reopen the billing ticket"
    if let window = item.workingIn { long.workingIn = stressWindow(window) }
    if item.project != nil { long.project = stressProject }
    return long
  }

  /// The requests with the stress names: each one's window.
  static func stressed(_ asks: [Ask]) -> [Ask] {
    asks.map { ask in
      var long = ask
      long.window = stressWindow(ask.window)
      return long
    }
  }

  /// A compose the phone holds, with a long first line.
  static func stressed(_ pending: PendingCompose) -> PendingCompose {
    var long = pending
    long.command.args["text"] = stressTitle
    return long
  }
}
