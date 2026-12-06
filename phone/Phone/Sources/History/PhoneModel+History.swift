// History's part of the model: its own store and source (D3), apart from Waiting's.
import Foundation

extension PhoneModel {
  func loadHistory() {
    history = historyShelf.update(adding: HistoryKeep.withText(HistoryStore.load(), asks: asks))
    // With nothing to read from (no container, an empty demo), what is stored is all there is.
    historyAtEnd = historyShelf.coverage.atEnd || !historyHasSource
  }

  /// Whether History has records to read: iCloud's (a container), or the demo's older requests.
  private var historyHasSource: Bool { demo ? !DemoLaunch.empty : !BosunConfig.containerID.isEmpty }

  /// History's own source: what is new among the older requests since the last read (pull to refresh, History shown).
  func refreshHistory() async { await readHistory(.catchUp, fresh: true) }

  /// "Show older": one more stretch of older requests.
  func loadOlderHistory() async { await readHistory(.older, fresh: false) }

  private func readHistory(_ goal: HistoryRead.Goal, fresh: Bool) async {
    guard !historyLoading else { return }
    let current = fresh ? nil : historyRead
    guard let pages = current?.pages ?? newHistoryPages() else {
      loadHistory()
      return
    }
    var scan = current?.scan ?? HistoryScan()
    historyLoading = true
    defer { historyLoading = false }
    let result = await HistoryRead.read(
      pages, scan: &scan, coverage: historyShelf.coverage, goal: goal, now: Date())
    historyRead = (pages, scan)
    historyShelf.update(adding: result.add, coverage: result.coverage)
    if let failure = result.failure {
      Recorder.note("history-read-failed", String(failure.prefix(300)), source: Source.app)
    }
    loadHistory()
  }

  /// iCloud's records, the demo's older requests, or none (no container, an empty demo).
  private func newHistoryPages() -> (any HistoryPages)? {
    if demo { return DemoLaunch.empty ? nil : DemoHistoryPages(pages: DemoData.olderAsks(now: Date())) }
    return PhoneCloud.db.map { CloudHistoryPages(db: $0) }
  }

  /// The owner swipes a request away: History says "dismissed" and its notifications go.
  func dismiss(_ ask: Ask) {
    HistoryStore.add(
      HistoryEntry(
        askId: ask.askId, deployment: ask.deployment, window: ask.window,
        title: ask.title, at: Date(), outcome: .dismissed))
    Task { await DeliveredNotifications.remove(askId: ask.askId) }
    recompute()
  }
}
