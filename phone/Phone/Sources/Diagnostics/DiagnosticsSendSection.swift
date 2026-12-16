// The Status page's last section (task:2026-12-16/jwtfnb): Send diagnostics, where it stands, and once it did not get
// through, the same text to share or copy, so that it still gets out when the phone's sends are what is broken.
import SwiftUI
import UIKit

struct DiagnosticsSendSection: View {
  @EnvironmentObject var model: PhoneModel
  @State private var copied = false
  /// Its id in the Status list, which the demo's press scrolls to.
  static let anchor = "diagnostics-send-section"

  var body: some View {
    Section {
      Button {
        copied = false
        Task { await model.sendDiagnostics() }
      } label: {
        HStack(spacing: 10) {
          if DiagnosticsSend.busy(model.diagnostics.state) { ProgressView() }
          Text(DiagnosticsSend.buttonTitle(model.diagnostics.state))
        }
      }
      .disabled(DiagnosticsSend.busy(model.diagnostics.state))
      .accessibilityIdentifier("send-diagnostics")
      .id(Self.anchor)
      if let line = DiagnosticsSend.line(model.diagnostics.state) {
        Text(line).font(.footnote)
          .foregroundStyle(
            DiagnosticsSend.offersFallback(model.diagnostics.state) ? Color.red : Color.secondary
          )
          .accessibilityIdentifier("diagnostics-line")
      }
      if DiagnosticsSend.offersFallback(model.diagnostics.state), !model.diagnostics.text.isEmpty {
        ShareLink(item: model.diagnostics.text) { Text(DiagnosticsSend.shareTitle) }
          .accessibilityIdentifier("share-diagnostics")
        Button(copied ? "Copied" : DiagnosticsSend.copyTitle) {
          UIPasteboard.general.string = model.diagnostics.text
          copied = true
        }
        .accessibilityIdentifier("copy-diagnostics")
      }
    } footer: {
      Text(DiagnosticsSend.subtext)
    }
  }
}
