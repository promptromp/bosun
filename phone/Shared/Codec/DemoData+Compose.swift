// The demo's composes (`-bosunDemoCompose`): Home, Work and Lab take compose, and Home and Work photos too (Lab's relay
// is older); Home lists three items the phone sent
// (one a window works on with a reply unread, one whose message to someone waits on your Approve, one answered and
// closed), and the phone holds one compose queued for Lab, whose last report is 20 minutes old.
import Foundation

extension DemoData {
  static let composeProjects = ["acme-exporter", "acme-dashboard", "acme-docs"]

  /// The demo Macs with compose: the first three take it, and Home lists its items.
  static func withCompose(_ macs: [MacRecord], now: Date) -> [MacRecord] {
    macs.map { mac in
      guard ["Home", "Work", "Lab"].contains(mac.deployment) else { return mac }
      var taking = mac
      let photos = mac.deployment != "Lab"
      taking.status.compose = photos ? 2 : 1
      taking.status.composePhotos = photos ? 1 : nil
      taking.status.actions = CommandAction.allCases.map(\.rawValue)
      taking.status.projects = composeProjects
      if mac.deployment == "Home" { taking.status.items = composedItems(now: now) }
      return taking
    }
  }

  /// The UI tests' long names: Home reports `macName`, and its first item is with `window`, with no reply unread, so
  /// From you shows it working.
  static func renamed(_ macs: [MacRecord], macName: String?, window: String?) -> [MacRecord] {
    macs.map { mac in
      guard mac.deployment == "Home" else { return mac }
      var named = mac
      if let macName { named.status.name = macName }
      if let window, !named.status.items.isEmpty {
        named.status.items[0].workingIn = window
        named.status.items[0].summary = nil
        named.status.items[0].thread = named.status.items[0].thread.filter { $0.from == .you }
      }
      return named
    }
  }

  static func composedItems(now: Date) -> [ComposedItem] {
    func ago(_ seconds: TimeInterval) -> Date { now.addingTimeInterval(-seconds) }
    var total = ComposedItem(id: "task:2026-12-07/kyg4gd")
    total.command = "cmd-1790000000-a1b2c3"
    total.title = "Add a grand-total row to the invoice CSV export"
    total.text =
      "Add a grand-total row to the invoice CSV export, and make sure the API tests cover a month with no invoices."
    total.state = "accepted"
    total.hint = "task"
    total.project = "acme-exporter"
    total.workingIn = "api"
    total.summary = "running the tests"
    total.since = ago(1_500)
    total.updated = ago(240)
    total.children = [
      ComposedChild(
        id: "pr:acme/exporter#108", kind: "pr", title: "Grand-total row in the CSV export", state: "open",
        url: URL(string: "https://github.com/acme/exporter/pull/108"))
    ]
    total.thread = [
      ComposedEntry(at: ago(900), from: .you, text: "Keep the column order as it is."),
      ComposedEntry(
        at: ago(240), from: .bosun, text: "Will do: the total goes in the last row, columns unchanged."),
    ]
    return [total, reachOut(now: now), answered(now: now)]
  }

  private static func reachOut(now: Date) -> ComposedItem {
    var item = ComposedItem(id: "task:2026-12-07/m3pq7r")
    item.command = "cmd-1789998000-d4e5f6"
    item.title = "Ask Kim in finance whether March's invoices are final"
    item.text = item.title
    item.state = "accepted"
    item.hint = "reach-out"
    item.summary = "a message to Kim waits on your Approve"
    item.since = now.addingTimeInterval(-3_000)
    item.updated = now.addingTimeInterval(-600)
    item.children = [
      ComposedChild(
        id: "out:task:2026-12-07/m3pq7r/k1", kind: "out", title: "Message Kim: are March's invoices final?",
        state: "proposed", needsYou: true)
    ]
    item.thread = [
      ComposedEntry(
        at: now.addingTimeInterval(-600), from: .bosun,
        text: "Drafted the message to Kim; it waits on your Approve.")
    ]
    return item
  }

  private static func answered(now: Date) -> ComposedItem {
    var item = ComposedItem(id: "task:2026-12-07/w8xz2b")
    item.command = "cmd-1789990000-0a1b2c"
    item.title = "Which customers did the March export skip?"
    item.text = item.title
    item.state = "done"
    item.open = false
    item.hint = "question"
    item.since = now.addingTimeInterval(-9_000)
    item.updated = now.addingTimeInterval(-7_200)
    item.thread = [
      ComposedEntry(
        at: now.addingTimeInterval(-7_200), from: .bosun,
        text: "Three: Northwind, Globex and Initech. Their exports hit the old column names.")
    ]
    return item
  }

  /// The Needs-you card of the reach-out's message, so the item's "waits on you" has its card.
  static func composeProposal(now: Date) -> Ask {
    Ask(
      askId: "proposal:demo:compose00000000kim", title: "Send Kim a message in Slack?",
      body: "\u{201C}Hi Kim, are March's invoices final? The exporter runs on them tonight.\u{201D}",
      variant: .active, window: "orchestrator", category: AskCategory.decideAuth,
      sentAt: now.addingTimeInterval(-600), deployment: "Home",
      effect: "Approve sends exactly this message, once; Reject drops it.",
      subtitle: "Slack \u{00B7} direct message \u{00B7} for task:2026-12-07/m3pq7r")
  }

  /// A compose the phone holds for Lab, saved 25 minutes ago and not yet taken.
  static func pendingCompose(now: Date) -> PendingCompose {
    let command = Command(
      commandId: "1789998500-9f8e7d", deployment: "Lab", action: .compose,
      args: ["text": "Look at why the nightly export took 40 minutes", "hint": "question"],
      requestedAt: now.addingTimeInterval(-1_500))
    return PendingCompose(command: command, saved: true)
  }
}
