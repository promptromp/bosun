// The line after a send: "Sent to Home · bosun files it as a task", for four seconds over the top of the screen. The
// phone does not wait for the Mac; From you shows where it stands from then on.
import SwiftUI

struct ComposeToastView: View {
  @EnvironmentObject var compose: ComposeModel

  var body: some View {
    if let toast = compose.toast {
      HStack(spacing: 10) {
        Image(systemName: toast.waiting ? "icloud.slash" : "checkmark.circle.fill")
          .foregroundStyle(toast.waiting ? Palette.muted : Palette.teal)
          .accessibilityHidden(true)
        VStack(alignment: .leading, spacing: 1) {
          Text(toast.title).font(.subheadline.weight(.semibold)).foregroundStyle(Palette.ink)
          Text(toast.detail).font(.footnote).foregroundStyle(Palette.muted)
        }
        Spacer(minLength: 0)
      }
      .padding(.horizontal, 16).padding(.vertical, 10)
      .background(Capsule().fill(Palette.section).shadow(color: .black.opacity(0.15), radius: 12, y: 4))
      .padding(.horizontal, 16).padding(.top, 4)
      .accessibilityElement(children: .combine)
      .accessibilityIdentifier("compose-toast")
      .transition(.move(edge: .top).combined(with: .opacity))
      .task(id: toast.id) {
        try? await Task.sleep(for: .seconds(4))
        if !Task.isCancelled { withAnimation { compose.toast = nil } }
      }
      .onTapGesture { withAnimation { compose.toast = nil } }
    }
  }
}
