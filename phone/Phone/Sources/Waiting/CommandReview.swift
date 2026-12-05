// A long command on its page (docs/design/phone-relay.md, "Long commands"): the whole command, monospaced and
// scrollable, then Approve and Reject, each behind Face ID. The only place on the phone that answers it.
import SwiftUI

struct CommandReview: View {
  @EnvironmentObject var model: PhoneModel
  @Environment(\.dismiss) private var dismiss
  let ask: Ask
  @State private var problem: String?
  @State private var busy = false

  var body: some View {
    Group {
      Section("Command") {
        Text(ask.command)
          .font(.system(.callout, design: .monospaced))
          .textSelection(.enabled)
          .accessibilityIdentifier("request-command")
      }
      Section {
        Button {
          answer(approve: true)
        } label: {
          Label("Approve", systemImage: "checkmark").fontWeight(.semibold).foregroundStyle(Palette.action)
        }
        .accessibilityIdentifier("request-approve")
        Button {
          answer(approve: false)
        } label: {
          Label(Proposal.rejectLabel, systemImage: "xmark").foregroundStyle(Palette.muted)
        }
        .accessibilityIdentifier("request-deny")
      } footer: {
        Text(problem ?? "Face ID first. Approve runs exactly this command, once; Reject stops it.")
          .accessibilityIdentifier("request-command-footer")
      }
      .disabled(busy)
    }
  }

  private func answer(approve: Bool) {
    let model = model
    let ask = ask
    busy = true
    Task {
      let reason = "\(approve ? "Approve" : "Reject") the command in \(SpokenName.words(ask.window))"
      if !AppMode.demo, let refused = await FaceID.confirm(reason: reason) {
        problem = refused.isEmpty ? nil : refused
        busy = false
        return
      }
      await model.answerCommand(ask, approve: approve)
      dismiss()
    }
  }
}
