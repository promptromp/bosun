import Foundation
import Testing

@testable import BosunMenuCore

private func menuOf(_ name: String, current: Bool = true, flow: FlowState = FlowState()) throws -> MenuModel {
  menu(for: .loaded(try Fixtures.status(name), current: current), update: .idle, flow: flow)
}

/// A status as an older bosun printed it, before `bosun awake`: no `keep_awake` field.
private func withoutKeepAwake(_ name: String) throws -> StatusSnapshot {
  var object = try #require(
    try JSONSerialization.jsonObject(with: Data(Fixtures.text(name).utf8)) as? [String: Any])
  object.removeValue(forKey: "keep_awake")
  let data = try JSONSerialization.data(withJSONObject: object)
  return try decodeContract(StatusSnapshot.self, from: try #require(String(bytes: data, encoding: .utf8)))
}

@Suite struct MenuAwakeTests {
  @Test func theStatusSaysTheEndAsAFullTime() throws {
    let status = try Fixtures.status("status-ok")
    #expect(status.keepAwake == KeepAwake(until: "2026-11-11T20:00+00:00"))
    #expect(status.keptAwake)
    #expect(!(try Fixtures.status("status-resting")).keptAwake)
  }

  @Test func whileAKeepAwakeHoldsItOffersMoreHoursAndSleepNow() throws {
    let menu = try menuOf("status-ok")
    let longer = menu.item(.awakeMenu)
    #expect(longer.title == "Keep Awake Longer")
    #expect(longer.children.map(\.title) == ["1 More Hour", "2 More Hours", "4 More Hours"])
    #expect(longer.children.map(\.id) == [60, 120, 240].map { .keepAwake(minutes: $0) })
    #expect(menu.item(.letSleep).title == "Let the Mac Sleep Now")
    #expect(menu.item(.changeHours).title == "Change Your Hours…")
    #expect(longer.enabled && longer.children.allSatisfy(\.enabled) && menu.item(.letSleep).enabled)
  }

  @Test func withNoneHeldItOffersToKeepItAwakeAndNoSleep() throws {
    let menu = try menuOf("status-resting")
    #expect(menu.item(.awakeMenu).title == "Keep Mac Awake")
    #expect(menu.item(.awakeMenu).children.map(\.title) == ["For 1 Hour", "For 2 Hours", "For 4 Hours"])
    #expect(!menu.has(.letSleep))
    #expect(menu.has(.changeHours))
  }

  @Test func theSectionComesAfterTheActionsAndBeforeTheConsole() throws {
    let sections = try menuOf("status-warning").sections.map { $0.map(\.id) }
    #expect(
      sections.prefix(3) == [
        [.showProblems], [.awakeMenu, .letSleep, .changeHours],
        [.openConsole, .openOrchestrator, .attachSession],
      ])
  }

  @Test func anOlderBosunWithoutBosunAwakeGetsNoKeepAwakeItems() throws {
    let status = try withoutKeepAwake("status-ok")
    #expect(status.keepAwake == nil)
    #expect(status.keepAwakeUntil == "20:00")  // its line still says it
    let menu = menu(for: .loaded(status, current: true), update: .idle, flow: FlowState())
    #expect(!menu.has(.awakeMenu) && !menu.has(.letSleep) && !menu.has(.changeHours))
  }

  @Test func aStoppedBosunGetsNoKeepAwakeItems() throws {
    #expect(!(try menuOf("status-stopped")).has(.awakeMenu))
  }

  @Test func theChoicesAreGreyedOnAStatusThatIsNotCurrentOrWhileAFlowRuns() throws {
    for menu in [
      try menuOf("status-ok", current: false), try menuOf("status-ok", flow: flowRunning(.update)),
    ] {
      #expect(!menu.item(.awakeMenu).enabled)
      #expect(!menu.item(.keepAwake(minutes: 60)).enabled)
      #expect(!menu.item(.letSleep).enabled)
      #expect(menu.item(.changeHours).enabled)  // Settings opens whatever runs
    }
  }

  @Test func theItemsHaveHookNames() {
    for id: ItemID in [.awakeMenu, .keepAwake(minutes: 120), .letSleep, .changeHours] {
      #expect(ItemID(name: id.name) == id)
    }
    #expect(ItemID.keepAwake(minutes: 120).name == "keepAwake.120")
    #expect(ItemID(name: "keepAwake.7") == nil)
  }

  @Test func theCommandsAreBosunAwakes() {
    #expect(Bosun.keepAwakeLonger(minutes: 120).args == ["awake", "longer", "120"])
    #expect(Bosun.letSleep.args == ["awake", "sleep"])
    #expect(!Bosun.letSleep.detached)
  }
}

@MainActor @Suite struct CoordinatorAwakeTests {
  @Test func keepAwakeLongerRunsBosunAwakeAndLooksAgain() async throws {
    let world = try await World(status: "status-ok")
    await world.refresh(.launch)
    await world.reply(Bosun.keepAwakeLonger(minutes: 120), exited(0, "The Mac is kept awake until 22:00.\n"))
    await world.coordinator.perform(.keepAwake(minutes: 120))
    await world.coordinator.settle()
    let calls = await world.cli.calls
    let ran = try #require(calls.firstIndex(of: Bosun.keepAwakeLonger(minutes: 120).args))
    #expect(calls[ran...].contains(Bosun.status.args))
    #expect(world.ui.presented.isEmpty)
  }

  @Test func letSleepRunsBosunAwakeSleep() async throws {
    let world = try await World(status: "status-ok")
    await world.refresh(.launch)
    await world.reply(Bosun.letSleep, exited(0, "The Mac may sleep: no keep-awake is held.\n"))
    await world.coordinator.perform(.letSleep)
    await world.coordinator.settle()
    #expect(await world.cli.calls.contains(Bosun.letSleep.args))
  }

  @Test func aRefusalSaysWhy() async throws {
    let world = try await World(status: "status-ok")
    await world.refresh(.launch)
    await world.reply(
      Bosun.keepAwakeLonger(minutes: 60),
      exited(1, "", err: "bosun: bosun init or bosun settings set is running\n"))
    world.ui.answer("OK")
    await world.coordinator.perform(.keepAwake(minutes: 60))
    await world.coordinator.settle()
    #expect(world.ui.lastSpec?.title == "Cannot keep the Mac awake longer")
    #expect(world.ui.lastSpec?.message.contains("bosun settings set is running") == true)
  }

  @Test func letSleepIsNotRunWhereTheMenuHasNoSuchItem() async throws {
    let world = try await World(status: "status-resting")
    await world.refresh(.launch)
    await world.coordinator.perform(.letSleep)
    #expect(await !world.cli.calls.contains(Bosun.letSleep.args))
  }

  @Test func changeYourHoursOpensSettings() async throws {
    let world = try await World(status: "status-ok")
    await world.refresh(.launch)
    try await world.reply(Bosun.settingsGet, fixture: "settings-get")
    await world.coordinator.perform(.changeHours)
    #expect(world.ui.settingsShown.count == 1)
  }
}
