// An open item page reads its Mac and the replies on their way again on its own (`ThreadWatch`), since the Mac record
// has no push: bosun's answer, your reply's progress and where the item stands show while you stay on the page, not
// only once you leave it (task:2026-12-08/2mr6nc). Only while the app is in front; the loop ends with the page.
import SwiftUI

struct ThreadRefresh: ViewModifier {
  @EnvironmentObject var model: PhoneModel
  @EnvironmentObject var compose: ComposeModel
  @Environment(\.scenePhase) private var scenePhase
  let deployment: String
  let itemId: String

  func body(content: Content) -> some View {
    content.task(id: scenePhase == .active) {
      guard scenePhase == .active else { return }
      await watch()
    }
  }

  private var item: ComposedItem? {
    FromYou.mac(deployment, in: model.macs)?.status.items.first { $0.id == itemId }
  }

  private func watch() async {
    var shown = item
    var changed = Date()
    while !Task.isCancelled {
      let onItsWay = compose.replies(on: itemId).contains(where: FromYou.moving)
      let delay =
        compose.demo
        ? 1 : ThreadWatch.delay(replyOnItsWay: onItsWay, sinceChange: Date().timeIntervalSince(changed))
      try? await Task.sleep(for: .seconds(delay))
      if Task.isCancelled { return }
      await model.loadMacs()
      await compose.refresh(macs: model.macs)
      if item != shown {
        shown = item
        changed = Date()
      }
    }
  }
}
