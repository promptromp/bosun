import Foundation

// The keep-awake items (MenuAwake.swift): each runs `bosun awake` and looks at the status again, whose line then
// says until when the Mac is kept awake, or no longer does. A refusal is shown, as for Start.
extension AppCoordinator {
  func awakeItem(_ id: ItemID) async {
    switch id {
    case .keepAwake(let minutes):
      await runAwake(Bosun.keepAwakeLonger(minutes: minutes), failing: "Cannot keep the Mac awake longer")
    case .letSleep: await runAwake(Bosun.letSleep, failing: "Cannot let the Mac sleep")
    case .changeHours: await openSettings()
    default: break  // the submenu itself
    }
  }

  private func runAwake(_ command: Command, failing title: String) async {
    let result = await cli.run(command)
    if result.outcome != .exited(0) { await fail(title, failureText(result)) }
    await refresh(.afterAction)
  }
}
