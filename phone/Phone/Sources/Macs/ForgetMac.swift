// Forget a Mac: the swipe action on its Macs row and the button on its page, each behind the same confirmation.
// Every Mac offers it; what it hides and what it says: `MacForget`.
import SwiftUI

extension PhoneModel {
  /// The Macs tab's rows, without the Macs forgotten since their last report or request.
  func macRows(now: Date = Date()) -> [MacRow] {
    MacForget.visibleRows(
      MacRows.build(macs: macs, asks: asks, waiting: waiting, now: now), forgotten: forgotten)
  }

  /// Forgets a Mac: its records leave iCloud (nothing is written in demo mode), then the list, until it reports
  /// or sends a request again. False, with `macsError` set, when iCloud refused; the Mac stays listed.
  @discardableResult
  func forgetMac(_ deployment: String) async -> Bool {
    let names = MacForget.recordNames(deployment, macs: macs)
    if !demo {
      do {
        try await PhoneCloud.deleteMacs(names)
      } catch {
        macsError = CommandText.cloudDown
        Recorder.note("mac-forget-failed", "\(deployment) \(PhoneCloud.short(error))", source: Source.app)
        return false
      }
    }
    forgotten[deployment] = Date()
    ForgottenMacsStore.save(MacForget.stored(forgotten))
    macs = MacForget.visible(macs, forgotten: forgotten)
    recompute()
    Recorder.note("mac-forgotten", "\(deployment) records=\(names.count)", source: Source.app)
    return true
  }
}

/// The confirmation both places show, for the Mac `deployment` names while it is set. `first` runs as soon as
/// it is confirmed (the page closes itself there), then the Mac is forgotten.
struct ForgetConfirmation: ViewModifier {
  @EnvironmentObject var model: PhoneModel
  @Binding var deployment: String?
  var first: () -> Void

  func body(content: Content) -> some View {
    let name = deployment.map { MacName.text($0, macs: model.macs) } ?? ""
    let live = model.macRows().first { $0.deployment == deployment }?.fresh ?? false
    content.confirmationDialog(
      MacForget.title(name),
      isPresented: Binding(get: { deployment != nil }, set: { if !$0 { deployment = nil } }),
      titleVisibility: .visible, presenting: deployment
    ) { target in
      Button(MacForget.action, role: .destructive) {
        first()
        Task { await model.forgetMac(target) }
      }
      Button("Cancel", role: .cancel) {}
    } message: { _ in
      Text(MacForget.message(name, live: live))
    }
  }
}

extension View {
  func forgetConfirmation(_ deployment: Binding<String?>, first: @escaping () -> Void = {}) -> some View {
    modifier(ForgetConfirmation(deployment: deployment, first: first))
  }
}

/// The page's "Forget This Mac", at its foot, below the stop buttons. Confirmed, the page closes and the Mac
/// leaves the list behind it.
struct ForgetMacSection: View {
  @EnvironmentObject var model: PhoneModel
  @Environment(\.dismiss) private var dismiss
  let deployment: String
  @State private var asking: String?

  var body: some View {
    if model.macRows().contains(where: { $0.deployment == deployment }) {
      Section {
        Button(MacForget.pageAction, role: .destructive) { asking = deployment }
          .accessibilityIdentifier("mac-forget")
      }
      .forgetConfirmation($asking) { dismiss() }
    }
  }
}
