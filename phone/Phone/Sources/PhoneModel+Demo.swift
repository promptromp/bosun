// The demo's data for PhoneModel (a DEBUG build's `-bosunDemo` and its launch arguments).
import Foundation

extension PhoneModel {
  /// `-bosunDemoUnsent <askId>`: that request answered "approve" once, its answer left in the outbox.
  func answerDemoUnsent() {
    guard let askId = DemoLaunch.unsentAsk, AnsweredAsks.text(for: askId) == nil,
      let ask = asks.first(where: { $0.askId == askId })
    else { return }
    Recorder.answer(
      askId: askId, text: "approve", via: "in-app", source: Source.app, locked: false,
      deployment: ask.deployment, title: ask.title, window: ask.window)
  }

  /// The demo's requests as the launch arguments shape them.
  static func demoAsks(now: Date) -> [Ask] {
    guard !DemoLaunch.empty else { return [] }
    var asks = DemoData.asks(now: now)
    if DemoLaunch.proposal { asks.append(DemoData.proposal(now: now)) }
    if DemoLaunch.command { asks.append(DemoData.command(now: now)) }
    if DemoLaunch.notice { asks.append(DemoData.notice(now: now)) }
    if DemoLaunch.compose { asks.append(DemoData.composeProposal(now: now)) }
    return DemoLaunch.stress ? DemoData.stressed(asks) : asks
  }

  /// The demo's History as the launch arguments shape it.
  static func demoHistory(now: Date) -> [HistoryEntry] {
    (DemoLaunch.notice ? [DemoData.closedNotice(now: now)] : []) + DemoData.history(now: now)
  }

  /// The demo's Macs as the launch arguments shape them.
  static func demoMacs(now: Date) -> [MacRecord] {
    var demoMacs = DemoLaunch.empty ? [] : DemoData.macs(now: now)
    // As for real: the Mac lists the miss once the phone has answered.
    if let askId = DemoLaunch.miss, AnsweredAsks.ids().contains(askId) {
      demoMacs = DemoData.withMiss(demoMacs, askId: askId, asks: DemoData.asks(now: now))
    }
    if DemoLaunch.compose {
      demoMacs = DemoData.withReplies(
        DemoData.withCompose(demoMacs, now: now), sent: ComposeModel.shared.demoReplies, now: now)
    }
    demoMacs = DemoData.renamed(demoMacs, macName: DemoLaunch.macName, window: DemoLaunch.windowName)
    return DemoLaunch.stress ? DemoData.stressed(demoMacs) : demoMacs
  }
}
