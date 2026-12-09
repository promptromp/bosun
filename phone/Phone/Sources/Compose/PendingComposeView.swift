// A compose still on its way (From you's grey rows): its words, where it stands and what happens when, and Cancel
// (a save that loses to the Mac's claim), Edit (the sheet with its words, which takes it back as it sends the new one)
// and Resend once it ended without an item.
import SwiftUI

struct PendingComposeView: View {
  @EnvironmentObject var model: PhoneModel
  @EnvironmentObject var compose: ComposeModel
  @Environment(\.dismiss) private var dismiss
  let id: String
  @State private var refusal: String?
  @State private var busy = false

  private var pending: PendingCompose? { compose.pending.first { $0.id == id } }

  var body: some View {
    Group {
      if let pending {
        page(pending)
      } else {
        ContentUnavailableView(
          "Not on this phone any more", systemImage: "tray",
          description: Text("It was filed, cancelled or taken back. Waiting lists what it became."))
      }
    }
    .bosunGround()
    .navigationTitle("From you")
    .navigationBarTitleDisplayMode(.inline)
  }

  private func page(_ pending: PendingCompose) -> some View {
    let mac = FromYou.mac(pending.deployment, in: model.macs)
    let name = MacName.text(pending.deployment, macs: model.macs)
    let now = Date()
    return BosunForm {
      Section("Your words") {
        Text(pending.text).foregroundStyle(Palette.ink).accessibilityIdentifier("pending-text")
      }
      Section {
        let pill = FromYouPill.pendingPill(pending.stage(mac: mac, now: now))
        PillBeside {
          Text(pending.words(mac: mac, macName: name, now: now)).foregroundStyle(Palette.ink)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityIdentifier("pending-words")
        } pill: {
          Pill(words: pill.words, text: pill.text, ground: pill.ground, auditId: "pending-pill")
        }
        LabeledContent("To", value: name)
        LabeledContent("Sent", value: Ages.text(pending.command.requestedAt, now: now))
        if let hint = pending.hint { LabeledContent("What it is", value: hint.label) }
        if let project = pending.command.args["project"] { LabeledContent("Project", value: project) }
        if let window = pending.command.args["window"] {
          LabeledContent("Window", value: WindowLabel.text(window))
        }
      } header: {
        Text("Where it stands")
      } footer: {
        Text(
          "\(name) files it when it next reads iCloud. Within an hour of sending it lands as sent, accepted; later "
            + "it lands proposed, for your Approve. After 24 hours it is not sent."
        )
      }
      actions(pending, mac: mac, now: now)
    }
  }

  @ViewBuilder private func actions(_ pending: PendingCompose, mac: MacRecord?, now: Date) -> some View {
    let again = pending.canResend(mac: mac, now: now)
    let cancellable = pending.canCancel || !pending.saved
    if cancellable || again {
      Section {
        Button("Edit") {
          compose.draft = ComposeDraft(
            deployment: pending.deployment, args: pending.command.args, replacing: pending.id,
            photos: compose.photoFiles.read(pending.id))
        }
        .accessibilityIdentifier("pending-edit")
        if again {
          Button("Send again") { act { await resend(pending) } }
            .accessibilityIdentifier("pending-resend")
        }
        if cancellable {
          Button("Cancel it", role: .destructive) { act { await compose.cancel(id) } }
            .accessibilityIdentifier("pending-cancel")
        }
      } footer: {
        if let refusal, !refusal.isEmpty {
          Text(refusal).foregroundStyle(Palette.problem).accessibilityIdentifier("pending-refusal")
        }
      }
      .disabled(busy)
    }
  }

  /// The same words sent again, behind Face ID as every send is.
  private func resend(_ pending: PendingCompose) async -> String? {
    let name = MacName.text(pending.deployment, macs: model.macs)
    let reason = CommandText.sentence(pending.command, mac: name, updateVersion: nil)
    if !AppMode.demo, let refused = await FaceID.confirm(reason: reason) { return refused }
    return await compose.resend(id, macName: name, model: model)
  }

  /// Runs a step; nil from it means it is done, and the page goes back (an empty refusal: Face ID cancelled).
  private func act(_ step: @escaping () async -> String?) {
    Task {
      busy = true
      defer { busy = false }
      refusal = await step()
      if refusal == nil { dismiss() }
    }
  }
}
