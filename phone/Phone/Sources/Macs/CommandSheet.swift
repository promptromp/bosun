// The sheet a control opens: what will happen, the one command line it names, a Face ID button, and where
// the command stands once sent (polled every 2 seconds while the sheet is open).
import LocalAuthentication
import SwiftUI

struct CommandSheet: View {
    @EnvironmentObject var model: PhoneModel
    @Environment(\.dismiss) private var dismiss
    let command: Command
    let updateVersion: String?
    @State private var sent: Command?
    @State private var busy = false
    @State private var error: String?
    /// Reads of the command's record that failed in a row.
    @State private var failures = 0

    private var mac: String { MacName.text(command.deployment) }
    private var problem: String? { CommandText.problem(command) }
    private var macFresh: Bool {
        model.macs.first { Deployment.clean($0.deployment) == command.deployment }
            .map { MacFreshness.fresh(reportedAt: $0.reportedAt, now: Date()) } ?? false
    }

    var body: some View {
        Form {
            Section {
                Text(CommandText.sentence(command, mac: mac, updateVersion: updateVersion))
                    .accessibilityIdentifier("command-sentence")
                Text(.init(CommandText.runsLine(command, mac: mac)))
                    .font(.footnote).foregroundStyle(.secondary)
                    .accessibilityIdentifier("command-runs")
            }
            Section {
                if let sent {
                    HStack(spacing: 10) {
                        if !CommandText.isFinal(sent.state) { ProgressView() }
                        Text(CommandText.stateLine(sent.state, result: sent.result, mac: mac, macFresh: macFresh))
                            .accessibilityIdentifier("command-state")
                    }
                    if let note = CommandText.pollNote(failures: failures) {
                        Text(note).font(.footnote).foregroundStyle(.secondary)
                            .accessibilityIdentifier("command-poll-note")
                    }
                } else {
                    Button { Task { await confirmAndSend() } } label: {
                        Text(CommandText.buttonTitle(command.action)).frame(maxWidth: .infinity)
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
        .navigationTitle("Run on \(mac)")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } } }
        .task(id: sent?.commandId) { await poll() }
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
        if !AppMode.demo, let refused = await FaceID.confirm(reason: CommandText.sentence(command, mac: mac, updateVersion: updateVersion)) {
            error = refused
            return
        }
        var c = command
        c.requestedAt = Date()
        do {
            sent = try await PhoneCloud.send(c)
        } catch let e as CommandUnavailable {
            error = e.reason
        } catch let failure {
            error = CommandText.sendFailed
            Recorder.note("command-send-failed", "\(c.action.rawValue) \(PhoneCloud.short(failure))", source: Source.app)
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
        } catch let e as LAError where e.code == .userCancel || e.code == .systemCancel || e.code == .appCancel {
            return ""
        } catch {
            return "Face ID didn't confirm it."
        }
    }
}
