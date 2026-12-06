import Foundation

// Open Orchestrator and Attach to Session: Terminal on `bosun attach`, as What's Wrong opens a window that needs
// you. Closing that Terminal window only detaches; the windows run on.

extension AppCoordinator {
  /// The args `bosun` runs in Terminal for a window item: the orchestrator's window selected first, or the
  /// session as it is. Nil when the status names no orchestrator (the item is greyed then).
  nonisolated static func attachArgs(_ id: ItemID, orchestrator: String?) -> [String]? {
    switch id {
    case .openOrchestrator: return orchestrator.map { ["attach", $0] }
    case .attachSession: return ["attach"]
    default: return nil
    }
  }

  /// Open Console, Open Orchestrator or Attach to Session, chosen.
  func open(_ id: ItemID) async {
    if id == .openConsole { return await openConsole() }
    guard let args = Self.attachArgs(id, orchestrator: snapshot?.orchestrator) else { return }
    await openTerminal(running: args)
  }
}
