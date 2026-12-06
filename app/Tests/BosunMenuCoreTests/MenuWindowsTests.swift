import Foundation
import Testing

@testable import BosunMenuCore

// Open Orchestrator and Attach to Session: always in the menu with a status, greyed while there is nothing to
// attach to, and each opens Terminal on `bosun attach`.

@MainActor @Suite struct MenuWindowsTests {
  private func menu(_ name: String) throws -> MenuModel {
    BosunMenuCore.menu(
      for: .loaded(try Fixtures.status(name), current: true), update: .idle, flow: FlowState())
  }

  @Test func bothFollowTheConsoleWhileTheSessionRuns() throws {
    let menu = try menu("status-ok")
    #expect(menu.item(.openOrchestrator).title == "Open Orchestrator")
    #expect(menu.item(.attachSession).title == "Attach to Session")
    #expect(menu.item(.openOrchestrator).enabled)
    #expect(menu.item(.attachSession).enabled)
  }

  @Test func bothAreGreyedWhileBosunIsStopped() throws {
    let menu = try menu("status-stopped")
    #expect(!menu.item(.openOrchestrator).enabled)
    #expect(!menu.item(.attachSession).enabled)
  }

  @Test func windowsThatCouldNotBeReadGreyBoth() throws {
    let menu = try menu("status-windows-unreadable")
    #expect(!menu.item(.openOrchestrator).enabled)
    #expect(!menu.item(.attachSession).enabled)
  }

  @Test func aBosunThatNamesNoOrchestratorGreysOnlyOpenOrchestrator() throws {
    let text = try Fixtures.text("status-ok").replacingOccurrences(
      of: "\"orchestrator\": \"acme-orchestrator\",", with: "")
    let menu = BosunMenuCore.menu(
      for: .loaded(try decodeContract(StatusSnapshot.self, from: text), current: true), update: .idle,
      flow: FlowState())
    #expect(!menu.item(.openOrchestrator).enabled)
    #expect(menu.item(.attachSession).enabled)
  }

  @Test func theArgsRunBosunAttach() {
    #expect(AppCoordinator.attachArgs(.openOrchestrator, orchestrator: "orch") == ["attach", "orch"])
    #expect(AppCoordinator.attachArgs(.openOrchestrator, orchestrator: nil) == nil)
    #expect(AppCoordinator.attachArgs(.attachSession, orchestrator: nil) == ["attach"])
    #expect(AppCoordinator.attachArgs(.openConsole, orchestrator: "orch") == nil)
  }

  @Test func openOrchestratorOpensTerminalOnItsWindow() async throws {
    let world = try await World(status: "status-ok")
    await world.refresh(.launch)
    await world.coordinator.perform(.openOrchestrator)
    #expect(world.scripts.written == [["attach", "acme-orchestrator"]])
    #expect(world.ui.opened == [URL(fileURLWithPath: "/tmp/bosun-app/bosun-attach.command")])
  }

  @Test func attachToSessionOpensTerminalOnTheSession() async throws {
    let world = try await World(status: "status-ok")
    await world.refresh(.launch)
    await world.coordinator.perform(.attachSession)
    #expect(world.scripts.written == [["attach"]])
  }

  @Test func neitherRunsWhileBosunIsStopped() async throws {
    let world = try await World(status: "status-stopped")
    await world.refresh(.launch)
    await world.coordinator.perform(.openOrchestrator)
    await world.coordinator.perform(.attachSession)
    #expect(world.scripts.written.isEmpty)
  }

  @Test func theHookNamesRoundTrip() {
    for id in [ItemID.openOrchestrator, .attachSession] {
      #expect(ItemID(name: id.name) == id)
    }
  }
}
