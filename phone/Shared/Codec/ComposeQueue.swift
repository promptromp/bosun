// What the phone keeps of its composes until a Mac lists the item they filed, and Waiting's "From you" section: the
// pending composes first (filing, queued, waiting for network, not sent), then the Macs' items (open, or closed in the
// last 24 hours). Pure: the app keeps the list in a file and reads each command's record.
import Foundation

/// A compose this phone sent, or holds until the network is back (`saved` false: the record is not in iCloud yet).
/// `command` follows the record as the phone last read it.
struct PendingCompose: Codable, Equatable, Sendable, Identifiable {
  var command: Command
  var saved: Bool

  var id: String { command.commandId }
  var deployment: String { command.deployment }
  var text: String { command.args["text"] ?? "" }
  /// The item a reply is on; nil for new work.
  var item: String? { command.args["item"] }
  var hint: ComposeHint? { command.args["hint"].flatMap(ComposeHint.init(rawValue:)) }

  /// Where it stands, on this phone's last read of its record and of its Mac's report.
  enum Stage: Equatable, Sendable {
    case waitingForNetwork
    /// The Mac reported recently, so it files the compose soon (or is filing it).
    case filing
    /// The Mac has not reported for a while (asleep or offline): it files the compose when it is back.
    case queued(lastReport: Date?)
    case filed(item: String?)
    case notFiled(reason: String)
    /// Expired: the Mac did not take it within a day.
    case notSent
    case cancelled
  }

  func stage(mac: MacRecord?, now: Date) -> Stage {
    guard saved else { return .waitingForNetwork }
    switch command.state {
    case .requested:
      if now.timeIntervalSince(command.requestedAt) > CommandRules.composeMaxAge { return .notSent }
      guard let mac, MacFreshness.fresh(reportedAt: mac.reportedAt, now: now) else {
        return .queued(lastReport: mac?.reportedAt)
      }
      return .filing
    case .running: return .filing
    case .done: return .filed(item: ComposeAnswer(result: command.result)?.item)
    case .failed: return .notFiled(reason: command.result)
    case .expired: return .notSent
    case .cancelled: return .cancelled
    }
  }

  /// Only a record still waiting for its Mac can be taken back (the relay's claim wins a race).
  var canCancel: Bool { saved && command.state == .requested }

  /// Over without an item: it can be edited and sent again.
  func canResend(mac: MacRecord?, now: Date) -> Bool {
    switch stage(mac: mac, now: now) {
    case .notFiled, .notSent, .cancelled: true
    case .waitingForNetwork, .filing, .queued, .filed: false
    }
  }

  /// The words under its title: "filing", "queued · Home last reported 2 h ago", "waiting for network". A reply
  /// on an item is sent, not filed: "sending", then "sent" until its thread lists it.
  func words(mac: MacRecord?, macName: String, now: Date) -> String {
    switch stage(mac: mac, now: now) {
    case .waitingForNetwork: return "waiting for network"
    case .filing: return item == nil ? "filing" : "sending"
    case .filed where item != nil: return "sent"
    case .queued(let last):
      return last.map {
        "queued \u{00B7} \(macName) last reported \(ShortDuration.text(since: $0, now: now)) ago"
      }
        ?? "queued \u{00B7} \(macName) has not reported"
    case .filed(let item): return item.map { "filed as \($0)" } ?? "filed"
    case .notFiled(let reason): return reason.isEmpty ? "not filed" : "not filed: \(reason)"
    case .notSent: return "not sent after 24 h"
    case .cancelled: return "cancelled"
    }
  }
}

/// A row of From you: a compose still on its way, or an item a Mac lists.
enum FromYouRow: Equatable, Sendable, Identifiable {
  case pending(PendingCompose)
  case item(deployment: String, ComposedItem)

  var id: String {
    switch self {
    case .pending(let pending): "pending-\(pending.id)"
    case .item(let deployment, let item): "item-\(deployment)-\(item.id)"
    }
  }
}

enum FromYou {
  /// A closed item stays this long after its last change.
  static let closedShown: TimeInterval = 86_400
  /// A compose that ended without an item (not filed, not sent) leaves the list after this long.
  static let endedKept: TimeInterval = 7 * 86_400

  static func mac(_ deployment: String, in macs: [MacRecord]) -> MacRecord? {
    let name = Deployment.clean(deployment)
    return macs.first { Deployment.clean($0.deployment) == name }
  }

  /// The item a Mac lists for this compose, if it lists one.
  static func item(for pending: PendingCompose, macs: [MacRecord]) -> ComposedItem? {
    mac(pending.deployment, in: macs)?.status.items.first { $0.came(fromCommand: pending.id) }
  }

  /// The rows, pending first and then the items, each newest first. A compose whose item is listed shows as the
  /// item; a cancelled one and a reply show nowhere here (a reply is on its item's page).
  static func rows(pending: [PendingCompose], macs: [MacRecord], now: Date) -> [FromYouRow] {
    let waiting =
      pending
      .filter { $0.item == nil && $0.command.state != .cancelled && item(for: $0, macs: macs) == nil }
      .sorted { $0.command.requestedAt > $1.command.requestedAt }
      .map(FromYouRow.pending)
    var items: [(Date, FromYouRow)] = []
    for mac in macs {
      for item in mac.status.items where shown(item, now: now) {
        items.append((item.since ?? item.updated ?? .distantPast, .item(deployment: mac.deployment, item)))
      }
    }
    return waiting + items.sorted { $0.0 > $1.0 }.map(\.1)
  }

  static func shown(_ item: ComposedItem, now: Date) -> Bool {
    if item.open { return true }
    guard let last = item.updated ?? item.since else { return false }
    return now.timeIntervalSince(last) <= closedShown
  }

  /// Whether a reply now shows in its item's thread, so that its faded bubble can go without the reply vanishing
  /// in between (task:2026-12-08/2mr6nc): bosun took it (done), and its Mac saved a report after the record's
  /// `finishedAt`. Each relay pass runs the report before the commands, one pass at a time, and takes both times
  /// from the Mac's clock, so a report saved after the finish was made after bosun wrote the note, and one saved
  /// before cannot hold it (whatever earlier lines say the same words). A record without `finishedAt` lands once a
  /// line of yours since it was sent has its words. An item its Mac no longer lists has nowhere to show it; a Mac
  /// not read (a failed read, a Mac forgotten) proves nothing, and the reply waits out `endedKept`.
  static func landed(_ reply: PendingCompose, macs: [MacRecord]) -> Bool {
    guard let itemId = reply.item, reply.command.state == .done, let mac = mac(reply.deployment, in: macs)
    else { return false }
    guard let item = mac.status.items.first(where: { $0.id == itemId }) else { return true }
    if let finished = reply.command.finishedAt { return mac.reportedAt > finished }
    let words = ComposedEntry.comparable(reply.text)
    let since = reply.command.requestedAt.addingTimeInterval(-clockSkew)
    return item.thread.contains {
      $0.from == .you && $0.at >= since && ComposedEntry.comparable($0.text) == words
    }
  }

  /// How far the Mac's clock may run behind the phone's, for a thread line's time against a send's.
  static let clockSkew: TimeInterval = 300

  /// Whether a reply on an item still moves: on its way to the Mac, or taken and not yet in the thread. One that
  /// failed or expired stays faded until it is dropped, and needs no reading.
  static func moving(_ reply: PendingCompose) -> Bool {
    !CommandText.isFinal(reply.command.state) || reply.command.state == .done
  }

  /// The list to keep: without composes a Mac now lists, cancelled ones, replies in their item's thread, and ones
  /// that ended (filed but never listed, not filed, not sent) over a week ago.
  static func kept(_ pending: [PendingCompose], macs: [MacRecord], now: Date) -> [PendingCompose] {
    pending.filter { compose in
      if item(for: compose, macs: macs) != nil || compose.command.state == .cancelled { return false }
      if landed(compose, macs: macs) { return false }
      let ended = [CommandState.done, .failed, .expired].contains(compose.command.state)
      return !(ended && now.timeIntervalSince(compose.command.requestedAt) > endedKept)
    }
  }

  /// The Macs a compose may go to (bosun and its relay take it), the one that reported most recently first.
  static func targets(_ macs: [MacRecord]) -> [MacRecord] {
    macs.filter(\.status.takesCompose).sorted { $0.reportedAt > $1.reportedAt }
  }
}

/// How an item reads in its row and on its page, in the app's colours' order of meaning: something waits on you
/// (amber), a reply you have not read (navy), a window works on it (teal), else where it stands (grey).
enum ItemReading: Equatable, Sendable {
  case needsYou
  case unread(Int)
  case working(window: String)
  case closed(state: String)
  case open(state: String)

  /// `seen`: the newest thread entry the item's page showed, nil when it never did.
  static func of(_ item: ComposedItem, seen: Date?) -> ItemReading {
    if item.needsYou || item.children.contains(where: \.needsYou) { return .needsYou }
    let unread = item.thread.filter { entry in
      entry.from == .bosun && (seen.map { entry.at > $0 } ?? true)
    }.count
    if unread > 0 { return .unread(unread) }
    if let window = item.workingIn, item.open { return .working(window: window) }
    return item.open ? .open(state: item.state) : .closed(state: item.state)
  }

  /// The pill's words: "waits on you", "1 reply", "working", "done". The window an item is with is shown beside the
  /// Mac's name, not in the pill, where a long window name took the title's space.
  var words: String {
    switch self {
    case .needsYou: "waits on you"
    case .unread(let count): count == 1 ? "1 reply" : "\(count) replies"
    case .working: "working"
    case .closed(let state), .open(let state): state.isEmpty ? "filed" : state
    }
  }

  /// The newest thread entry, for `seen` once the page showed it.
  static func newest(_ item: ComposedItem) -> Date? { item.thread.map(\.at).max() }
}
