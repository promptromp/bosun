// The part of a command sheet that sends: the Face ID button, then where the command stands once sent (polled
// every 2 seconds while the sheet is open). `CommandSheet` and `MessageSheet` both end with it.
import SwiftUI

struct CommandSendSection: View {
  @EnvironmentObject var model: PhoneModel
  let command: Command
  let updateVersion: String?
  /// The command as the Mac's record last showed it; nil until it is sent. The sheet reads it to show what was
  /// sent.
  @Binding var sent: Command?
  /// True from the press of the button until Face ID and the write are over (the command is then in `sent`,
  /// or `error` says why not). The sheet locks what it asks for meanwhile, so that what is sent is what it
  /// shows.
  @Binding var busy: Bool
  @State private var error: String?
  /// Reads of the command's record that failed in a row.
  @State private var failures = 0

  private var mac: String { MacName.text(command.deployment, macs: model.macs) }
  private var problem: String? { CommandText.problem(command) }
  private var macFresh: Bool {
    model.macs.first { Deployment.clean($0.deployment) == command.deployment }
      .map { MacFreshness.fresh(reportedAt: $0.reportedAt, now: Date()) } ?? false
  }

  var body: some View {
    Section {
      if let sent {
        HStack(spacing: 10) {
          if !CommandText.isFinal(sent.state) { ProgressView() }
          Text(CommandText.stateLine(sent.state, result: sent.result, mac: mac, macFresh: macFresh))
            .accessibilityIdentifier("command-state")
        }
        // Runs while the command is sent and not final; the sheet closing cancels it.
        .task(id: sent.commandId) { await poll() }
        if let note = CommandText.pollNote(failures: failures) {
          Text(note).font(.footnote).foregroundStyle(.secondary)
            .accessibilityIdentifier("command-poll-note")
        }
      } else {
        Button {
          Task { await confirmAndSend() }
        } label: {
          Text(CommandText.buttonTitle(command.action)).frame(maxWidth: .infinity)
            .foregroundStyle(Palette.onAction)
        }
        .buttonStyle(.borderedProminent)
        .disabled(busy || problem != nil)
        .accessibilityIdentifier("command-confirm")
        if let error, !error.isEmpty {
          Text(error).font(.footnote).foregroundStyle(.red).accessibilityIdentifier("command-error")
        }
      }
    }
  }

  /// Face ID (the passcode if it is not available), then the write. Demo mode sends nothing, so it
  /// skips the check and shows the refusal.
  private func confirmAndSend() async {
    busy = true
    defer { busy = false }
    error = nil
    if let problem {
      error = problem
      return
    }
    let reason = CommandText.sentence(command, mac: mac, updateVersion: updateVersion)
    if !AppMode.demo, let refused = await FaceID.confirm(reason: reason) {
      error = refused
      return
    }
    var sending = command
    sending.requestedAt = Date()
    do {
      sent = try await PhoneCloud.send(sending)
    } catch let unavailable as CommandUnavailable {
      error = unavailable.reason
    } catch let failure {
      error = CommandText.sendFailed
      Recorder.note(
        "command-send-failed", "\(sending.action.rawValue) \(PhoneCloud.short(failure))", source: Source.app)
    }
  }

  /// Reads the command's record every 2 seconds until it is final or the sheet closes (which cancels
  /// the task). While it waits for a sleeping Mac, the Macs' reports are read again now and then.
  private func poll() async {
    var ticks = 0
    while let current = sent, !CommandText.isFinal(current.state), !Task.isCancelled {
      try? await Task.sleep(for: .seconds(2))
      if Task.isCancelled { return }
      ticks += 1
      do {
        if let fresh = try await PhoneCloud.fetchCommand(id: current.commandId) { sent = fresh }
        failures = 0
      } catch {
        failures += 1
        if failures == CommandText.pollFailureLimit {
          Recorder.note("command-poll-failed", PhoneCloud.short(error), source: Source.app)
        }
      }
      if sent?.state == .requested, ticks % 5 == 0 { await model.loadMacs() }
    }
  }
}
