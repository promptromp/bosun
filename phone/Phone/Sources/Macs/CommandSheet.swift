// The sheet a control opens: what will happen, the one command line it names, then `CommandSendSection`
// (the Face ID button, and where the command stands once sent).
import LocalAuthentication
import SwiftUI

struct CommandSheet: View {
  @EnvironmentObject var model: PhoneModel
  @Environment(\.dismiss) private var dismiss
  let command: Command
  let updateVersion: String?
  /// What Close does instead of closing this sheet: the Schedule editor, which pushed it, closes itself whole.
  var onClose: (() -> Void)?
  @State private var sent: Command?
  @State private var busy = false

  private var mac: String { MacName.text(command.deployment, macs: model.macs) }

  var body: some View {
    BosunForm {
      Section {
        Text(CommandText.sentence(command, mac: mac, updateVersion: updateVersion))
          .accessibilityIdentifier("command-sentence")
        Text(.init(CommandText.runsLine(command, mac: mac)))
          .font(.footnote).foregroundStyle(.secondary)
          .accessibilityIdentifier("command-runs")
      }
      CommandSendSection(command: command, updateVersion: updateVersion, sent: $sent, busy: $busy)
    }
    .navigationTitle("Run on \(mac)")
    .navigationBarTitleDisplayMode(.inline)
    .toolbar {
      ToolbarItem(placement: .cancellationAction) { Button("Close") { (onClose ?? { dismiss() })() } }
    }
  }
}

enum FaceID {
  /// nil when the owner is confirmed; else the one line to show (empty when they cancelled).
  static func confirm(reason: String) async -> String? {
    let context = LAContext()
    var problem: NSError?
    guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &problem) else {
      return "This phone can't ask for Face ID or a passcode, so it won't send the command."
    }
    do {
      let ok = try await context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason)
      return ok ? nil : "Face ID didn't confirm it."
    } catch let laError as LAError where [.userCancel, .systemCancel, .appCancel].contains(laError.code) {
      return ""
    } catch {
      return "Face ID didn't confirm it."
    }
  }
}
