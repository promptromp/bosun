// The pure parts of the Macs tab and a Mac's page: which Macs there are and what a row says, the
// schedule's days and times, which controls a status leaves enabled, and the words of the command
// sheet. The views only draw these.
import Foundation

/// One row of the Macs tab.
struct MacRow: Equatable, Sendable {
  var deployment: String
  /// nil when the Mac has only sent requests, never a status.
  var record: MacRecord?
  var lastRequest: Date?
  var waiting: Int
  var fresh: Bool
  var windows: [String]
}

enum MacRows {
  /// A row for every Mac name seen in a status or in a request within `WaitingRule.fetchWindow` (an older
  /// request makes no row and no "last request"), names cleaned as the Mac cleans `--deployment`
  /// (`Deployment.clean`), sorted by name.
  static func build(macs: [MacRecord], asks allAsks: [Ask], waiting: [Ask], now: Date) -> [MacRow] {
    let cutoff = WaitingRule.fetchCutoff(now: now)
    let asks = allAsks.filter { $0.sentAt > cutoff }
    var records: [String: MacRecord] = [:]
    for mac in macs {
      let name = Deployment.clean(mac.deployment)
      if let kept = records[name], kept.reportedAt >= mac.reportedAt { continue }
      records[name] = mac
    }
    let names = Set(records.keys).union(asks.map { Deployment.clean($0.deployment) })
    return names.sorted { $0.localizedCaseInsensitiveCompare($1) == .orderedAscending }.map { name in
      let mine = asks.filter { Deployment.clean($0.deployment) == name }
      let record = records[name]
      var windows = record?.status.windows ?? []
      if windows.isEmpty {
        for window in mine.sorted(by: { $0.sentAt > $1.sentAt }).map(\.window)
        where !window.isEmpty && !windows.contains(window) {
          windows.append(window)
        }
      }
      return MacRow(
        deployment: name, record: record, lastRequest: mine.map(\.sentAt).max(),
        waiting: waiting.filter { Deployment.clean($0.deployment) == name }.count,
        fresh: record.map { MacFreshness.fresh(reportedAt: $0.reportedAt, now: now) } ?? false,
        windows: windows)
    }
  }

  /// What the Macs say they closed, as `ClosedAsksStore` keeps it: the union of every Mac's list, each entry
  /// keyed by that Mac and the request id (`ClosedKey`), so a Mac's list closes only that Mac's requests.
  static func closedMap(_ macs: [MacRecord]) -> [String: String] {
    var out: [String: String] = [:]
    for mac in macs {
      let name = Deployment.clean(mac.deployment)
      for id in mac.status.closed { out[ClosedKey.key(deployment: name, askId: id)] = name }
    }
    return out
  }

  /// The union of the Macs' `missed` maps, keyed as `closedMap` ("<Mac>|<askId>"), the relay's word as the value.
  static func missedMap(_ macs: [MacRecord]) -> [String: String] {
    var out: [String: String] = [:]
    for mac in macs {
      let name = Deployment.clean(mac.deployment)
      for (id, word) in mac.status.missed { out[ClosedKey.key(deployment: name, askId: id)] = word }
    }
    return out
  }

  /// "Last request 2m ago · 2 waiting"; `age` is the request's age as the screen writes it.
  static func detail(lastRequestAge age: String?, waiting: Int) -> String {
    "\(age.map { "Last request \($0)" } ?? "No requests yet") · \(waiting) waiting"
  }

  /// "Running since 9:00 · reported 1m ago", "Stopped · reported 1m ago", or just the report when
  /// the Mac did not say. `since` is the start already formatted as a time.
  static func stateLine(running: Bool?, since: String?, reportedAge: String) -> String {
    let state: String
    switch running {
    case true?: state = since.map { "Running since \($0)" } ?? "Running"
    case false?: state = "Stopped"
    case nil: state = "—"
    }
    return "\(state) · reported \(reportedAge)"
  }

  /// The tab's one-line explanation when no Mac is known yet.
  static let empty =
    "No Mac yet. Install bosun on the Mac, sign it in to this iCloud account, "
    + "and turn on the phone in bosun's settings."
}

/// The schedule's days: seven toggles, M to U, carried as the letters of `MTWRFSU`.
enum MacDays {
  static let letters = Array("MTWRFSU")
  static let fullNames = [
    "M": "Monday", "T": "Tuesday", "W": "Wednesday", "R": "Thursday", "F": "Friday",
    "S": "Saturday", "U": "Sunday",
  ]
  static let names = ["M": "Mon", "T": "Tue", "W": "Wed", "R": "Thu", "F": "Fri", "S": "Sat", "U": "Sun"]

  static func selected(_ days: String) -> Set<Character> { Set(days).intersection(letters) }

  /// The letters of `selected` in week order.
  static func string(_ selected: Set<Character>) -> String { String(letters.filter(selected.contains)) }

  /// `days` with `letter` flipped; nil when that would leave no day (the Mac refuses an empty list).
  static func toggled(_ days: String, _ letter: Character) -> String? {
    guard letters.contains(letter) else { return nil }
    var selection = selected(days)
    if selection.contains(letter) { selection.remove(letter) } else { selection.insert(letter) }
    return selection.isEmpty ? nil : string(selection)
  }

  /// "Mon–Fri" for a run, else the names with commas ("Mon, Wed, Fri"); "—" for none.
  static func summary(_ days: String) -> String {
    let picked = letters.filter(selected(days).contains)
    guard let first = picked.first, let last = picked.last else { return "—" }
    let span = (letters.firstIndex(of: last) ?? 0) - (letters.firstIndex(of: first) ?? 0) + 1
    let name: (Character) -> String = { names[String($0)] ?? String($0) }
    if picked.count >= 3, span == picked.count { return "\(name(first))–\(name(last))" }
    return picked.map(name).joined(separator: ", ")
  }
}

/// A time of day as the Mac's settings carry it: `HH:mm`, 24-hour.
enum ClockTime {
  static func format(hour: Int, minute: Int) -> String {
    String(format: "%02d:%02d", min(max(hour, 0), 23), min(max(minute, 0), 59))
  }

  /// nil unless `text` is exactly `HH:mm` with a valid hour and minute.
  static func parse(_ text: String) -> (hour: Int, minute: Int)? {
    guard CommandTable.isClockTime(text) else { return nil }
    let bytes = Array(text.utf8)
    let digit = { (index: Int) in Int(bytes[index]) - 48 }
    return (digit(0) * 10 + digit(1), digit(3) * 10 + digit(4))
  }
}

/// Which controls of a Mac's page work for the status it reported.
struct MacControls: Equatable, Sendable {
  static let passwordNote =
    "Needs your Mac's password: change it on the Mac, or run bosun settings allow-wake there once"

  var days: Bool
  var start: Bool
  var awakeUntil: Bool
  var startAtLogin: Bool
  var restart: Bool
  var update: Bool
  /// Start when stopped, Stop when running; neither while unknown.
  var stop: Bool
  var startBosun: Bool
  var showPasswordNote: Bool

  init(_ status: MacStatus) {
    let known = status.schedule
    // A wake change (days, start time) needs the Mac's password when it says so.
    let wake = status.wakeNeedsPassword != true
    days = wake && !(known?.days.isEmpty ?? true)
    start = wake && !(known?.start.isEmpty ?? true)
    awakeUntil = !(known?.awakeUntil.isEmpty ?? true)
    startAtLogin = known?.startAtLogin != nil
    restart = status.running == true && status.agents.contains { $0.outdated > 0 }
    update = !(status.updateAvailable ?? "").isEmpty
    stop = status.running == true
    startBosun = status.running == false
    showPasswordNote = status.wakeNeedsPassword == true && known != nil
  }
}

/// The sheet: what will happen, the command line it names, and where the command stands.
enum CommandText {
  /// The button's verb: "Change", "Restart", "Update", "Start" or "Stop".
  static func verb(_ action: CommandAction) -> String {
    switch action {
    case .schedule: return "Change"
    case .refresh: return "Restart"
    case .update: return "Update"
    case .start: return "Start"
    case .stop: return "Stop"
    case .message, .compose, .diagnostics: return "Send"
    }
  }

  static func buttonTitle(_ action: CommandAction) -> String { "\(verb(action)) with Face ID" }

  /// One sentence for what will happen. `mac` is the Mac as the screen names it.
  static func sentence(_ command: Command, mac: String, updateVersion: String?) -> String {
    let version = updateVersion.flatMap { $0.isEmpty ? nil : $0 }
    switch command.action {
    case .schedule: return "\(mac) will change its schedule: \(scheduleChanges(command.args))."
    case .refresh: return "\(mac) will restart its idle windows on the new version of their agent."
    // `bosun update --yes` installs whatever is newest when it runs, which may be past the version reported.
    case .update:
      return "\(mac) will update bosun to the newest version\(version.map { " (\($0) is available)" } ?? "")."
    case .start: return "\(mac) will start bosun now."
    case .stop:
      return command.args["letFinish"] == "true"
        ? "\(mac) will stop bosun for today once its windows finish what they are doing."
        : "\(mac) will stop bosun for today now, windows included."
    case .message: return "Send your message to “\(command.args["window"] ?? "")” on \(mac)."
    case .compose:
      return command.args["item"] == nil
        ? "Send this to \(mac): bosun files it as yours." : "Send your reply to \(mac)."
    case .diagnostics: return "Send this phone's diagnostics to \(mac), for its orchestrator."
    }
  }

  private static func scheduleChanges(_ args: [String: String]) -> String {
    CommandTable.scheduleKeys.compactMap { key -> String? in
      guard let value = args[key] else { return nil }
      switch key {
      case "BOSUN_DAYS": return "days \(MacDays.summary(value))"
      case "BOSUN_START_TIME": return "starts at \(value)"
      case "BOSUN_AWAKE_UNTIL": return "awake until \(value)"
      default: return "start at login \(value == "1" ? "on" : "off")"
      }
    }.joined(separator: ", ")
  }

  /// A message's text is shown up to this many characters, then an ellipsis.
  static let shownTextLimit = 200

  /// "Runs `bosun refresh` on Home", or the table's refusal. A message adds its text, quoted, on its own line.
  static func runsLine(_ command: Command, mac: String) -> String {
    switch CommandTable.argv(command) {
    case .success(let argv):
      let line = "Runs `\(argv.joined(separator: " "))` on \(mac)"
      guard let text = CommandTable.input(command) else { return line }
      let shown = text.count > shownTextLimit ? "\(text.prefix(shownTextLimit))…" : text
      return "\(line)\n“\(shown)”"
    case .failure(let failure): return failure.reason
    }
  }

  /// Why the table would refuse this command, nil when it would run it. The sheet checks it before it
  /// offers Face ID and again before it sends.
  static func problem(_ command: Command) -> String? {
    if case .failure(let failure) = CommandTable.argv(command) { return failure.reason }
    return nil
  }

  /// What the screens say when iCloud could not be read or written (the details go to the log).
  static let cloudDown = "Couldn't reach iCloud. Try again."
  static let sendFailed = "Couldn't send it. Try again."
  static let pollFailing = "Can't check on it right now"
  /// After this many failed reads in a row the sheet says `pollFailing` (it keeps trying).
  static let pollFailureLimit = 3

  /// The line under the state once reads of the command keep failing, nil before that.
  static func pollNote(failures: Int) -> String? { failures >= pollFailureLimit ? pollFailing : nil }

  /// Whether the sheet keeps polling for this state.
  static func isFinal(_ state: CommandState) -> Bool {
    switch state {
    case .requested, .running: return false
    case .done, .failed, .expired, .cancelled: return true
    }
  }

  /// A message a busy agent queued: delivered, final, though the agent reads it only when its turn ends.
  static let deliveredQueued = "Delivered, it takes it when its turn ends"

  /// Sent / Running / Done / Failed: <result> / Expired; "Waiting for <Mac> to wake" while the
  /// command waits and the Mac's report is not fresh. A message a busy agent queued is `deliveredQueued`.
  static func stateLine(_ state: CommandState, result: String, mac: String, macFresh: Bool) -> String {
    switch state {
    case .requested: return macFresh ? "Sent" : "Waiting for \(mac) to wake"
    case .running: return "Running"
    case .done: return result == CommandResult.queued ? deliveredQueued : "Done"
    case .failed: return result.isEmpty ? "Failed" : "Failed: \(result)"
    case .expired: return "Expired"
    case .cancelled: return "Cancelled"
    }
  }
}
