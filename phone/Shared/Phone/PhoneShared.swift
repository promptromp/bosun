// What the iOS app and both extensions share: the App Group files and log, the locked-phone
// probe, and which asks were shown. Beside it: the outbox and recorder (Recorder.swift), the
// recent and latest ask caches (RecentAsks.swift), the notification categories (Categories.swift),
// the communication-notification styling (Styler.swift) and the Asks zone's changes
// (AsksZoneChanges.swift).
import Foundation

// MARK: - App Group files

enum GroupFiles {
  /// The App Group container, or (unsigned simulator builds, where it is nil) the
  /// process's own Application Support folder, so the code still runs.
  static var root: URL { BosunConfig.demo ? demoRoot : realRoot }

  /// Demo mode (DEBUG, `-bosunDemo`) keeps every store in a `demo/` folder beside the real
  /// ones, emptied at each launch, so no demo request ever reaches real state.
  private static let demoRoot: URL = {
    let url = realRoot.appendingPathComponent("demo", isDirectory: true)
    try? FileManager.default.removeItem(at: url)
    try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
    return url
  }()

  private static var realRoot: URL {
    let fm = FileManager.default
    let groupURL =
      BosunConfig.appGroup.isEmpty
      ? nil : fm.containerURL(forSecurityApplicationGroupIdentifier: BosunConfig.appGroup)
    if let groupURL { return groupURL }
    let fallback = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
      .appendingPathComponent("bosun-group-fallback", isDirectory: true)
    try? fm.createDirectory(at: fallback, withIntermediateDirectories: true)
    return fallback
  }

  static var log: URL { root.appendingPathComponent("events.jsonl") }
  static var outbox: URL { root.appendingPathComponent("outbox", isDirectory: true) }
  /// The last failed save of an outbox record (`LastSendFailureStore`).
  static var lastSendFailure: URL { root.appendingPathComponent("last-send-failure.json") }
  /// When a failed retry of each kind last left the Mac a note (`SendFailureNotes`).
  static var sendFailureNotes: URL { root.appendingPathComponent("send-failure-notes.json") }
  static var latestAsk: URL { root.appendingPathComponent("latest-ask.json") }
  static var recentAsks: URL { root.appendingPathComponent("recent-asks.json") }
  static var lockProbe: URL { root.appendingPathComponent("lock-probe.bin") }
  static var zoneToken: URL { root.appendingPathComponent("asks-zone-token.bin") }
  static var pendingAsks: URL { root.appendingPathComponent("pending-asks.json") }
  static var shownAsks: URL { root.appendingPathComponent("shown-asks.json") }
  static var conversations: URL { root.appendingPathComponent("conversations.json") }
  static var cardSwitches: URL { root.appendingPathComponent("card-switches.json") }
  static var appearance: URL { root.appendingPathComponent("appearance.txt") }
  static var cardShown: URL { root.appendingPathComponent("card-shown.json") }
  static var answeredAsks: URL { root.appendingPathComponent("answered-asks.json") }
  static var history: URL { root.appendingPathComponent("history.json") }
  /// History's own store (`HistoryArchive`): the app's alone.
  static var historyArchive: URL { root.appendingPathComponent("history-archive.json") }
  static var closedAsks: URL { root.appendingPathComponent("closed-asks.json") }
  static var missedAsks: URL { root.appendingPathComponent("missed-asks.json") }
  static var settledAsks: URL { root.appendingPathComponent("settled-asks.json") }
  static var forgottenMacs: URL { root.appendingPathComponent("forgotten-macs.json") }
  static var snoozes: URL { root.appendingPathComponent("snoozes.json") }
  static var cardSighting: URL { root.appendingPathComponent("card-sighting.json") }
  static var claims: URL { root.appendingPathComponent("claims", isDirectory: true) }
}

/// The asks this phone answered (the last 200, with the answer), from every process, so
/// the card never offers an answered ask again.
enum AnsweredAsks {
  struct Entry: Codable, Equatable, Sendable {
    var askId: String
    var text: String
  }

  private static let queue = DispatchQueue(label: "bosun.answered")

  static func load() -> [Entry] {
    (try? Data(contentsOf: GroupFiles.answeredAsks)).flatMap {
      try? JSONDecoder().decode([Entry].self, from: $0)
    } ?? []
  }

  static func ids() -> Set<String> { Set(load().map(\.askId)) }

  static func text(for askId: String) -> String? { load().last { $0.askId == askId }?.text }

  static func add(_ askId: String, text: String) {
    add([Entry(askId: askId, text: text)])
  }

  /// Several at once, in one read and one write of the file (an id's last entry wins). The ids no ask owns
  /// (empty, "none", "unknown") are skipped.
  static func add(_ entries: [Entry]) {
    let valid = entries.filter { !$0.askId.isEmpty && $0.askId != "none" && $0.askId != "unknown" }
    guard !valid.isEmpty else { return }
    queue.sync {
      var list = load()
      for entry in valid {
        list.removeAll { $0.askId == entry.askId }
        list.append(entry)
      }
      if let data = try? JSONEncoder().encode(Array(list.suffix(200))) {
        try? data.write(to: GroupFiles.answeredAsks, options: [.atomic])
      }
    }
  }
}

/// The card's update-path switches (Status tab), read by the NSE and the app.
/// What every card has shown through (`CardResume.through`), so a card swiped away comes back only for a newer
/// request. Written by whichever process changes the card: the app, the NSE or a card button's intent.
enum CardShownStore {
  private static let queue = DispatchQueue(label: "bosun.card-shown")

  static func load() -> Date? {
    queue.sync {
      (try? Data(contentsOf: GroupFiles.cardShown)).flatMap {
        try? JSONDecoder().decode([String: Date].self, from: $0)
      }?[
        "through"]
    }
  }

  /// After a card shows `state`.
  static func advance(after state: CardState) {
    queue.sync {
      let stored = (try? Data(contentsOf: GroupFiles.cardShown)).flatMap {
        try? JSONDecoder().decode([String: Date].self, from: $0)
      }
      let current = stored?["through"]
      guard let through = CardResume.through(current, after: state), through != current else { return }
      if let data = try? JSONEncoder().encode(["through": through]) {
        try? data.write(to: GroupFiles.cardShown, options: [.atomic])
      }
    }
  }
}

enum CardSwitchStore {
  static func load() -> CardSwitches {
    (try? Data(contentsOf: GroupFiles.cardSwitches)).flatMap {
      try? JSONDecoder().decode(CardSwitches.self, from: $0)
    }
      ?? CardSwitches()
  }

  static func save(_ switches: CardSwitches) {
    if let data = try? JSONEncoder().encode(switches) {
      try? data.write(to: GroupFiles.cardSwitches, options: [.atomic])
    }
  }
}

// MARK: - Locked-phone proxy

enum LockProbe {
  /// True when data protection is up, i.e. the phone is unlocked (or the file
  /// could not be judged). Works in extensions, where UIApplication is unavailable:
  /// a file written with complete protection cannot be read while the phone is locked.
  static func protectedDataAvailable() -> Bool {
    let url = GroupFiles.lockProbe
    let fm = FileManager.default
    if !fm.fileExists(atPath: url.path) {
      // Creating a complete-protection file only works while unlocked.
      do {
        try Data("probe".utf8).write(to: url, options: [.completeFileProtection])
        return true
      } catch {
        return false
      }
    }
    return (try? Data(contentsOf: url)) != nil
  }
}

// MARK: - The log

enum EventLog {
  private static let queue = DispatchQueue(label: "bosun.eventlog")

  static func append(_ line: LogLine) {
    guard let text = try? JSONLines.line(line) else { return }
    let data = Data((text + "\n").utf8)
    queue.sync {
      let url = GroupFiles.log
      if !FileManager.default.fileExists(atPath: url.path) {
        FileManager.default.createFile(atPath: url.path, contents: nil)
      }
      // One write with O_APPEND: lines from the app and the extensions interleave
      // whole, not torn (small writes to a local file are atomic).
      guard let handle = try? FileHandle(forWritingTo: url) else { return }
      defer { try? handle.close() }
      _ = try? handle.seekToEnd()
      try? handle.write(contentsOf: data)
    }
  }

  static func readAll() -> [LogLine] {
    guard let text = try? String(contentsOf: GroupFiles.log, encoding: .utf8) else { return [] }
    return JSONLines.decodeAll(LogLine.self, from: text)
  }
}

// MARK: - Which asks were shown, and which conversation is which deployment's

/// Ask ids a notification already showed (the last 100), so the database/zone path does
/// not show again what the query path showed.
enum ShownAsks {
  static func load() -> Set<String> {
    Set(
      (try? Data(contentsOf: GroupFiles.shownAsks)).flatMap {
        try? JSONDecoder().decode([String].self, from: $0)
      } ?? [])
  }

  static func add(_ askId: String) {
    guard askId != "unknown" else { return }
    var list =
      (try? Data(contentsOf: GroupFiles.shownAsks)).flatMap {
        try? JSONDecoder().decode([String].self, from: $0)
      } ?? []
    list.removeAll { $0 == askId }
    list.append(askId)
    if let data = try? JSONEncoder().encode(Array(list.suffix(100))) {
      try? data.write(to: GroupFiles.shownAsks, options: [.atomic])
    }
  }
}

/// The latest Ask per Siri conversation, so a Reply (which names only the conversation)
/// is filed against the right ask and deployment.
enum Conversations {
  static func remember(_ ask: Ask) {
    var all = load()
    all[Styler.conversationID(window: ask.window, deployment: ask.deployment)] = ask
    if let data = try? JSONLines.encoder().encode(all) {
      try? data.write(to: GroupFiles.conversations, options: [.atomic])
    }
  }

  static func ask(for conversation: String) -> Ask? {
    load()[conversation]
  }

  /// The latest ask of the conversation whose window's email handle (the `email`
  /// donation's sender) is among `handles`.
  static func ask(emailHandle handles: [String]) -> Ask? {
    let wanted = Set(handles.map { $0.lowercased() })
    return load().values.filter { wanted.contains(DonationVariant.emailHandle(window: $0.window)) }
      .max { $0.sentAt < $1.sentAt }
  }

  /// The latest ask of every conversation.
  static func all() -> [Ask] {
    Array(load().values)
  }

  /// The windows seen in any conversation (for Siri's vocabulary).
  static func windows() -> [String] {
    Set(load().values.map(\.window)).sorted()
  }

  private static func load() -> [String: Ask] {
    (try? Data(contentsOf: GroupFiles.conversations))
      .flatMap { try? JSONLines.decoder().decode([String: Ask].self, from: $0) } ?? [:]
  }
}
