// Send diagnostics (task:2026-12-16/jwtfnb): the phone's state bundled (`DiagnosticsBundle`) and sent as a
// `diagnostics` command to the Mac that reported last of those whose relay takes it; the save within
// `SendFailure.timeout`, and the command followed until the Mac took it, failed it or `DiagnosticsSend.claimWait` ran
// out. Any ending but delivered offers the text to share or copy (StatusView), since the send path may be what is
// broken.
import CloudKit
import Foundation
import UIKit

extension PhoneModel {
  func sendDiagnostics() async {
    guard !DiagnosticsSend.busy(diagnostics.state) else { return }
    diagnostics.state = .saving
    diagnostics.text = await diagnosticsBundle().capped().json
    guard let target = DiagnosticsSend.target(macs) else {
      diagnostics.state = .failed(reason: DiagnosticsSend.noTarget(macs))
      return
    }
    let mac = MacName.text(target.deployment, macs: macs)
    let command = Command.draft(
      deployment: target.deployment, action: .diagnostics, args: ["bundle": diagnostics.text])
    switch await Self.save(command) {
    case .failed(let failure):
      diagnostics.state = .failed(reason: "Not sent: \(failure)")
      Recorder.note("diagnostics-send-failed", failure, source: Source.app)
    case .sent(let sent):
      diagnostics.state = DiagnosticsSend.state(of: sent, mac: mac, waited: 0)
      await follow(sent, mac: mac)
    }
  }

  /// The command's save, within `SendFailure.timeout`; a failure as one sentence (a CloudKit error by its code).
  private enum Saved: Sendable {
    case sent(Command)
    case failed(String)
  }

  private static func save(_ command: Command) async -> Saved {
    let outcome = await withTimeout(SendFailure.timeout) { () async -> Saved? in
      do {
        return .sent(try await PhoneCloud.send(command))
      } catch let unavailable as CommandUnavailable {
        return .failed(unavailable.reason)
      } catch let ckError as CKError {
        return .failed(
          SendFailure.from(code: ckError.code.rawValue, detail: PhoneCloud.short(ckError)).reason)
      } catch {
        return .failed(String(describing: error))
      }
    }
    return outcome ?? .failed(SendFailure.timedOut().reason)
  }

  /// Reads the command every 3 seconds until it is delivered or failed, or `claimWait` passes unclaimed.
  private func follow(_ sent: Command, mac: String) async {
    let started = Date()
    var current = sent
    var misses = 0
    while DiagnosticsSend.busy(diagnostics.state), !Task.isCancelled {
      try? await Task.sleep(for: .seconds(3))
      let read = await withTimeout(SendFailure.timeout) { () async -> Command?? in
        try? await PhoneCloud.fetchCommand(id: sent.commandId)
      }
      if let fresh = read ?? nil {
        current = fresh
        misses = 0
      } else {
        misses += 1
      }
      diagnostics.state = DiagnosticsSend.state(
        of: current, mac: mac, waited: Date().timeIntervalSince(started))
      if misses >= 5, DiagnosticsSend.busy(diagnostics.state) {
        diagnostics.state = .failed(reason: "Sent, but the phone can't read back whether \(mac) took them.")
      }
    }
  }

  /// What the Status pane shows, iCloud's account read again (within a timeout), and the rest of the phone's state.
  func diagnosticsBundle() async -> DiagnosticsBundle {
    let account =
      AppMode.demo
      ? "demo" : await withTimeout(10) { await PhoneCloud.accountStatus() } ?? "no answer within 10 s"
    var rows = status.map { DiagnosticsBundle.Row(name: $0.0, value: $0.1) }
    rows.removeAll { $0.name == "cloudKitAccount" }
    rows.insert(.init(name: "cloudKitAccount", value: account), at: 0)
    let info = Bundle.main.infoDictionary ?? [:]
    return DiagnosticsBundle(
      sentAt: Date(),
      versions: .init(
        app: info["CFBundleShortVersionString"] as? String ?? "?",
        build: info["CFBundleVersion"] as? String ?? "?", system: UIDevice.current.systemVersion),
      status: rows,
      outbox: DiagnosticsBundle.pending(Outbox.pending(), busy: Outbox.busy()),
      retryCaption: lastAction,
      lastSendFailure: LastSendFailureStore.load(),
      macs: macs.map {
        .init(deployment: $0.deployment, reportedAt: $0.reportedAt, actions: $0.status.actions)
      },
      log: DiagnosticsBundle.lines(EventLog.readAll()))
  }
}
