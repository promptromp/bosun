// The relay's decisions about asks and the Mac record, pure over a report and its state.
import Foundation

enum RelayAsks {
  /// The least time between two saves of the Mac record, when it changed.
  static let macMinGap: TimeInterval = 2
  /// The most time the Mac record goes unsaved.
  static let macMaxGap: TimeInterval = 300

  /// Unheld asks not yet sent, in the report's order.
  static func toSend(_ report: RelayReport, _ state: RelayState) -> [ReportAsk] {
    report.asks.filter { !$0.held && state.sent[$0.id] == nil }
  }

  /// How long after a close the relay still reads the phone's answers to that request, to tell the phone that one
  /// came late (`AnswerOutcome.late`). The race it covers is a card or notification tapped before the phone learned of
  /// the close; past this the phone's own check, which reads the Closes record before it sends, is what remains.
  static let lateWindow: TimeInterval = 600

  /// For a report that succeeded: an ask it lists leaves `closed`, because it is open again, and a `late` answer to it
  /// no longer counts (that answer was not used, and a new one may be run); sent asks it misses join `closed`; entries
  /// older than 24 h leave, and the late answers' bookkeeping keeps only asks still in `closed`.
  static func closing(_ report: RelayReport, _ state: inout RelayState, now: Date) {
    let open = Set(report.asks.map(\.id))
    for id in open {
      state.closed[id] = nil
      if state.answered[id] == .late { state.answered[id] = nil }
    }
    for id in state.sent.keys where !open.contains(id) {
      state.closed[id] = now
      state.sent[id] = nil
    }
    state.closed = state.closed.filter { now.timeIntervalSince($0.value) <= RelayState.closedKept }
    let closed = Set(state.closed.keys)
    state.lateInMac.formIntersection(closed)
    state.lateSaved.formIntersection(closed)
  }

  /// The asks closed within `lateWindow` with no answer run: the relay still reads their answers, each of which came
  /// late. Sorted, so a poll asks for the same ids in the same order.
  static func lateWatch(_ state: RelayState, now: Date) -> [String] {
    state.closed.filter { now.timeIntervalSince($0.value) <= lateWindow && state.answered[$0.key] == nil }
      .keys.sorted()
  }

  /// True when a late answer the Mac record already lists has had no Closes save since: saving the Closes record again
  /// (only its `savedAt` changes) fires the phone's silent subscription, and the phone then reads the Mac record.
  static func lateClosesDue(_ state: RelayState) -> Bool {
    !state.lateInMac.subtracting(state.lateSaved).isEmpty
  }

  /// The ids for `MacStatus.closed`, oldest closed first, ties by id.
  static func closedIds(_ state: RelayState) -> [String] {
    state.closed.sorted { ($0.value, $0.key) < ($1.value, $1.key) }.map(\.key)
  }

  /// For `MacStatus.missed`: each phone answer the relay ran that typed nothing (or may not have), by ask id, for
  /// asks still open or closed in the last day (so the list stays as short as `closed`). An answer still
  /// `answering` when a report runs was cut short (passes never overlap), so whether it typed is unknown.
  static func missed(_ state: RelayState, open: Set<String>) -> [String: String] {
    var out: [String: String] = [:]
    for (id, outcome) in state.answered where outcome != .typed {
      guard open.contains(id) || state.closed[id] != nil else { continue }
      out[id] = (outcome == .answering ? AnswerOutcome.unknown : outcome).rawValue
    }
    return out
  }

  /// True when the Closes record is due: since its last save, an id joined `closed` (a close) or left it before its
  /// 24 hours (a request open again). An id leaving after 24 hours is no change, since the phone has dropped that
  /// request by then and a save would only cost a silent push; nor is time: the record has no heartbeat. Nothing is
  /// due before the first close. A save that failed stays due, so the next report tries it again.
  static func closesDue(_ state: RelayState, now: Date) -> Bool {
    let current = Set(state.closed.keys)
    guard let saved = state.closesSaved else { return !current.isEmpty }
    let unexpired = saved.filter { now.timeIntervalSince($0.value) <= RelayState.closedKept }
    return current != Set(unexpired.keys)
  }

  /// True when the Mac record is due: a new digest and 2 s since the last save, or 300 s since it.
  static func macDue(digest: String, _ state: RelayState, now: Date) -> Bool {
    guard let saved = state.macSavedAt else { return true }
    let gap = now.timeIntervalSince(saved)
    return gap >= macMaxGap || (digest != state.macDigest && gap >= macMinGap)
  }
}
