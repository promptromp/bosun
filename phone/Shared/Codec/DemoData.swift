// Fixtures for the demo mode (a DEBUG build launched with `-bosunDemo`), the screenshots and
// the tests: fictional requests, History and Macs that cover every case a screen draws.
import Foundation

enum DemoData {
  /// 70 characters: the longest recommended label a screen has to lay out.
  static let longLabel = "Roll back the invoice-exporter release and reopen its ticket in review"

  /// 200 characters.
  static let longBody =
    "The invoice-exporter job failed on 3 of 12 customers after the schema change. The retry used the "
    + "old column names, so every retry fails the same way. Patch the exporter now, or wait "
    + "for the migration?"

  static func asks(now: Date) -> [Ask] {
    func ago(_ seconds: TimeInterval) -> Date { now.addingTimeInterval(-seconds) }
    return [
      Ask(
        askId: "ask-demo-approve", title: "Merge PR #42 in invoice-exporter?",
        body: "All checks passed. Two approvals. Squash merge into main.",
        variant: .timeSensitive, window: "api", category: AskCategory.decide, sentAt: ago(120),
        deployment: "Home",
        effect: "Squash-merges PR #42 into main and deletes its branch. The release job does not run."),
      Ask(
        askId: "ask-demo-choice-rec", title: "How should I handle the failed export?",
        body: "Three customers are affected.", variant: .active, window: "orchestrator",
        category: AskCategory.choice, sentAt: ago(900), deployment: "Home",
        options: ["Retry now", longLabel, "Skip these customers"], recommended: 2),
      Ask(
        askId: "ask-demo-choice-plain", title: "Which environment should the preview deploy to?",
        body: "The web window finished the dashboard change.", variant: .passive, window: "web",
        category: AskCategory.choiceNoRecommendation, sentAt: ago(3_600), deployment: "Work",
        options: ["Staging", "Preview", "Both"],
        effect: "Deploys the dashboard change to the environment you pick. Production is not touched."),
      Ask(
        askId: "ask-demo-long", title: "Patch the exporter now?", body: longBody, variant: .active,
        window: "api", category: AskCategory.decide, sentAt: ago(7_200), deployment: "Work"),
      // The oldest, so it is the last card: the first screen keeps its approval and its choice. Its window
      // is no demo Mac's waiting one, so the Working rows don't change.
      Ask(
        askId: "ask-demo-at-mac", title: "Trust the files in this folder?",
        body: "Claude Code asks this before the docs window works in a new folder.", variant: .active,
        window: "docs", category: AskCategory.atMac, sentAt: ago(10_800), deployment: "Work"),
    ]
  }

  /// History's own source in demo mode (`DemoHistoryPages`): two pages of older requests, newest first. The first
  /// (days old) is read when History shows, the second (past History's old 30 days, one past half a year) by "Show
  /// older"; each has its text, which the request's page shows from History alone.
  static func olderAsks(now: Date) -> [[Ask]] {
    func ask(_ id: String, _ title: String, _ body: String, window: String, days: Double) -> Ask {
      Ask(
        askId: id, title: title, body: body, variant: .active, window: window, category: AskCategory.decide,
        sentAt: now.addingTimeInterval(-days * 86_400), deployment: "Home")
    }
    return [
      [
        ask(
          "ask-demo-old-1", "Bump the exporter's minor version?",
          "The changelog lists two fixes and one feature.",
          window: "api", days: 3),
        ask(
          "ask-demo-old-2", "Close the stale design issue?", "No comment on it for six weeks.", window: "web",
          days: 9),
      ],
      [
        ask(
          "ask-demo-old-3", "Archive last quarter's exports?",
          "About 4 GB in the bucket, none read since March.",
          window: "orchestrator", days: 45),
        ask(
          "ask-demo-old-4", "Drop the legacy CSV format?", "Nobody has downloaded it this year.",
          window: "api",
          days: 200),
      ],
    ]
  }

  static func history(now: Date) -> [HistoryEntry] {
    let calendar = Calendar.current
    let startOfToday = calendar.startOfDay(for: now)
    let elapsed = now.timeIntervalSince(startOfToday)
    func today(_ fraction: Double) -> Date { startOfToday.addingTimeInterval(elapsed * fraction) }
    /// `hour` o'clock on the calendar day `days` before today (so `daysBack(1, ...)` is yesterday).
    func daysBack(_ days: Int, at hour: Double) -> Date {
      let day = calendar.date(byAdding: .day, value: -days, to: startOfToday) ?? startOfToday
      return day.addingTimeInterval(hour * 3_600)
    }
    func id(_ number: Int) -> String { "ask-demo-h\(number)" }
    return [
      HistoryEntry(
        askId: id(1), deployment: "Home", window: "api", title: "Run the database migration?",
        at: today(0.8), outcome: .answered(text: "approve", via: "action-approve")),
      HistoryEntry(
        askId: id(2), deployment: "Work", window: "web", title: "Deploy the preview build?",
        at: today(0.4), outcome: .dismissed),
      HistoryEntry(
        askId: id(3), deployment: "Home", window: "orchestrator", title: "Archive the finished tasks?",
        at: today(0.2), outcome: .closedOnMac(deployment: "Home")),
      HistoryEntry(
        askId: id(4), deployment: "Home", window: "api", title: "Delete the stale branch?",
        at: daysBack(1, at: 21), outcome: .answered(text: "deny", via: "live-deny")),
      HistoryEntry(
        askId: id(5), deployment: "Work", window: "web", title: "Pick a color for the badge",
        at: daysBack(1, at: 17), outcome: .answered(text: "Blue", via: "in-app-option-1")),
      HistoryEntry(
        askId: id(6), deployment: "Work", window: "api", title: "Rotate the staging key?",
        at: daysBack(2, at: 19), outcome: .expired),
      HistoryEntry(
        askId: id(7), deployment: "Home", window: "orchestrator", title: "Reply to the review comment?",
        at: daysBack(3, at: 22), outcome: .answered(text: "Looks good, merging", via: "in-app-voice")),
    ]
  }

  /// The status a stand-in Mac reports for a scenario; nil for an unknown one.
  static func macStatus(scenario: String, now: Date = Date()) -> MacStatus? {
    let schedule = Schedule(days: "MTWRF", start: "08:30", awakeUntil: "18:00", startAtLogin: true)
    let since = Date(timeIntervalSince1970: 1_790_000_000)
    func status(
      running: Bool = true, update: String? = nil, outdated: Int = 0, password: Bool = false
    ) -> MacStatus {
      MacStatus(
        bosunVersion: "v2026.12.01", updateAvailable: update, running: running,
        since: running ? since : nil, schedule: schedule, wakeNeedsPassword: password,
        windows: running ? ["orchestrator", "api", "web"] : [],
        agents: [AgentStatus(agent: "Claude Code", version: "2.1.0", windows: 3, outdated: outdated)])
    }
    switch scenario {
    case "working":
      var working = status()
      working.windows = ["orchestrator", "api", "web", "docs"]
      working.activity = [
        WindowActivity(
          window: "api", state: .working, doing: "running the tests", since: now.addingTimeInterval(-120)),
        WindowActivity(
          window: "web", state: .working, doing: "writing the dashboard",
          since: now.addingTimeInterval(-1_080)),
        WindowActivity(
          window: "orchestrator", state: .waiting, doing: nil, since: now.addingTimeInterval(-240)),
        WindowActivity(window: "docs", state: .idle, doing: nil, since: now.addingTimeInterval(-3_600)),
      ]
      return working
    case "current": return status()
    case "outdated": return status(outdated: 2)
    case "update": return status(update: "v2026.12.02")
    case "stopped": return status(running: false)
    case "password": return status(password: true)
    default: return nil
    }
  }

  /// What settled History's request that Home closed (`ask-demo-h3`): approved at the Mac, as bosun's status says.
  static func settled(now: Date) -> [SettledAsk] {
    let startOfToday = Calendar.current.startOfDay(for: now)
    let at = startOfToday.addingTimeInterval(now.timeIntervalSince(startOfToday) * 0.2)
    return [SettledAsk(ask: "ask-demo-h3", answer: "Approved", place: "mac", at: at)]
  }

  /// Every case the Macs screens draw: current and fresh, an update, windows on an older version, stopped,
  /// a wake that needs the password, and one that reported nothing (every field "—").
  static func macs(now: Date) -> [MacRecord] {
    func mac(_ name: String, _ scenario: String, ago: TimeInterval) -> MacRecord {
      MacRecord(
        deployment: name, reportedAt: now.addingTimeInterval(-ago),
        status: {
          var status = macStatus(scenario: scenario, now: now) ?? MacStatus()
          status.activity = activity(for: name, now: now)
          return status
        }())
    }
    var home = mac("Home", "current", ago: 120)
    home.status.settled = settled(now: now)
    return [
      home,
      mac("Work", "update", ago: 300),
      mac("Lab", "outdated", ago: 1_200),
      mac("Cabin", "stopped", ago: 7_200),
      mac("Studio", "password", ago: 60),
      MacRecord(deployment: "Attic", reportedAt: now.addingTimeInterval(-90_000), status: MacStatus()),
    ]
  }

  /// An orchestrator proposal the phone may answer (`-bosunDemoProposal`), as bosun's report sends it: Approve and
  /// Reject behind Face ID, its subtitle under the title. The newest request, so it is the first row.
  static func proposal(now: Date) -> Ask {
    Ask(
      askId: "proposal:demo:0123456789abcdef", title: "Merge PR: CSV export, part 2",
      body: "On mypr:acme/exporter#103. Approve runs this, once: "
        + "gh pr merge https://github.com/acme/exporter/pull/103 --squash",
      variant: .active, window: "orchestrator", category: AskCategory.decideAuth,
      sentAt: now.addingTimeInterval(-30), deployment: "Home",
      effect: "Approve lets bosun make exactly this call, once; Reject drops the proposal.",
      subtitle: "GitHub PR \u{00B7} merge \u{00B7} acme/exporter#103")
  }

  /// A long command the phone may answer only from its page (`-bosunDemoCommand`), as bosun's report sends it: at the
  /// Mac everywhere else, the whole command beside its cut body.
  static func command(now: Date) -> Ask {
    let command =
      "gh api graphql -f query='query { repository(owner: \"acme\", name: \"exporter\") { pullRequests(states: OPEN, "
      + "first: 20) { nodes { number title mergeable reviewDecision } } } }' --jq '.data.repository.pullRequests"
      + ".nodes[] | select(.mergeable == \"MERGEABLE\") | [.number, .title] | @tsv' | sort -n | head -20"
    return Ask(
      askId: "toolu-demo-whole:4242:session-a", title: "Run a command in acme-api",
      body: String(command.prefix(120)) + "…", variant: .timeSensitive, window: "acme-api",
      category: AskCategory.atMac, sentAt: now.addingTimeInterval(-20), deployment: "Home",
      effect: "Runs this command in acme-api's folder, once.", command: command)
  }

  /// bosun's notice that an approval went to the wrong window (`-bosunDemoNotice`), as its report sends it: a dialog
  /// at the Mac by its category, with nothing to answer. The newest request, so it is the first row.
  static func notice(now: Date) -> Ask {
    let waits = "9 items still wait: answer them here or in the orchestrator."
    return Ask(
      askId: "notice:acme-api:3752e5471b0c7751", title: "Approval in the wrong window",
      body: "Your \"Approved all\" went to the acme-api window and approved nothing. \(waits)",
      variant: .active, window: "orchestrator", category: AskCategory.atMac,
      sentAt: now.addingTimeInterval(-10), deployment: "Home", effect: "It approved nothing. \(waits)")
  }

  /// An earlier notice in History, which its Mac closed once the items it counted were answered
  /// (`-bosunDemoNotice`).
  static func closedNotice(now: Date) -> HistoryEntry {
    HistoryEntry(
      askId: "notice:acme-web:9d0c1f7a52e846b3", deployment: "Home", window: "orchestrator",
      title: "Approval in the wrong window", at: now.addingTimeInterval(-60),
      outcome: .closedOnMac(deployment: "Home"))
  }

  /// The demo Macs with one answer missed (`-bosunDemoMiss <askId>`): the asking Mac lists it as gone, so the
  /// request comes back once answered. An id no demo request has changes nothing.
  static func withMiss(_ macs: [MacRecord], askId: String, asks: [Ask]) -> [MacRecord] {
    guard let ask = asks.first(where: { $0.askId == askId }) else { return macs }
    return macs.map { mac in
      guard Deployment.clean(mac.deployment) == Deployment.clean(ask.deployment) else { return mac }
      var missed = mac
      missed.status.missed[askId] = "gone"
      return missed
    }
  }

  /// What the windows of a demo Mac are doing; Macs not listed report none.
  static func activity(for deployment: String, now: Date) -> [WindowActivity] {
    func entry(
      _ window: String, _ state: WindowActivity.State, _ ago: TimeInterval, doing: String? = nil
    ) -> WindowActivity {
      WindowActivity(window: window, state: state, doing: doing, since: now.addingTimeInterval(-ago))
    }
    switch deployment {
    case "Home":
      return [
        entry("api", .waiting, 120), entry("orchestrator", .working, 300, doing: "planning the release"),
        entry("web", .idle, 5_400),
      ]
    case "Work":
      return [
        entry("web", .waiting, 3_600), entry("api", .working, 60, doing: "running the tests"),
        entry("docs", .exited, 2_400, doing: "agent exited 10:21 (status 0)"),
      ]
    case "Lab": return [entry("orchestrator", .waiting, 1_500)]
    default: return []
    }
  }
}
