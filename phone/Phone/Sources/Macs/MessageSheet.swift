// "Tell a window": the sheet that writes a short message for one of a Mac's agent windows. It builds the
// `message` command, asks the codec whether it is allowed (`CommandTable.argv`), and ends with the same Face ID
// button and progress as every command sheet (`CommandSendSection`).
import SwiftUI

/// What opens the sheet: a Mac and the windows it reported, and the one to start on.
struct TellTarget: Identifiable {
  let deployment: String
  let windows: [String]
  let window: String
  var id: String { "\(deployment)/\(window)" }

  /// The target for a Mac's record, starting on `window` (the first window when nil). nil when the Mac
  /// reports no windows, or not that one: a message must never go to a window the Mac did not name.
  init?(record: MacRecord?, window: String? = nil) {
    let windows = record?.status.windows ?? []
    guard let record, let first = windows.first, window.map(windows.contains) ?? true else { return nil }
    deployment = Deployment.clean(record.deployment)
    self.windows = windows
    self.window = window ?? first
  }
}

struct MessageSheet: View {
  @EnvironmentObject var model: PhoneModel
  @Environment(\.dismiss) private var dismiss
  let target: TellTarget
  @State private var window: String
  @State private var text = ""
  @State private var sent: Command?
  @State private var busy = false

  init(target: TellTarget) {
    self.target = target
    _window = State(initialValue: target.window)
  }

  private var command: Command {
    Command.draft(deployment: target.deployment, action: .message, args: ["window": window, "text": text])
  }

  /// What the sheet shows: the draft until the command is sent, then the command that was sent.
  private var shownWindow: String { sent?.args["window"] ?? window }
  private var shownText: String { sent?.args["text"] ?? text }
  /// From the press of the send button on, the draft cannot change under the command. A failed send
  /// unlocks it again.
  private var locked: Bool { busy || sent != nil }

  /// The codec's refusal, once there is something to refuse (an empty field only leaves the button off).
  private var refusal: String? { text.isEmpty || sent != nil ? nil : CommandText.problem(command) }
  private var over: Bool { shownText.count > CommandTable.messageLimit }

  var body: some View {
    BosunForm {
      Section {
        Picker("Window", selection: Binding(get: { shownWindow }, set: { window = $0 })) {
          ForEach(target.windows, id: \.self) { Text(WindowLabel.text($0)).tag($0) }
        }
        .accessibilityIdentifier("message-window")
        TextField("Message", text: Binding(get: { shownText }, set: { text = $0 }), axis: .vertical)
          .lineLimit(3...10)
          .accessibilityIdentifier("message-text")
      } footer: {
        HStack(alignment: .top) {
          if let refusal {
            Text(refusal).foregroundStyle(.red).accessibilityIdentifier("message-refusal")
          }
          Spacer()
          Text("\(shownText.count.formatted()) / \(CommandTable.messageLimit.formatted())")
            .monospacedDigit().foregroundStyle(over ? Color.red : Color.secondary)
            .accessibilityIdentifier("message-count")
        }
      }
      .disabled(locked)
      CommandSendSection(command: command, updateVersion: nil, sent: $sent, busy: $busy)
    }
    .navigationTitle("Tell a window")
    .navigationBarTitleDisplayMode(.inline)
    .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } } }
  }
}
