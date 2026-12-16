import SwiftUI

struct StatusView: View {
  @EnvironmentObject var model: PhoneModel

  var body: some View {
    ScrollViewReader { proxy in
      list
        .task {
          await model.refresh()
          // The demo's press (the gallery's and layout's diagnostics-send-failed): the section in view, since the
          // UI tests cannot scroll this page (its rows carry no identifiers to see it move).
          if AppMode.demo, DemoLaunch.pressDiagnostics, model.diagnostics.state == .idle {
            await model.sendDiagnostics()
            proxy.scrollTo(DiagnosticsSendSection.anchor, anchor: .top)
          }
        }
    }
    .navigationTitle("bosun POC")
  }

  private var list: some View {
    BosunList {
      Section {
        Button("Request permissions") { Task { await model.requestPermissions() } }
        Button("Register CloudKit subscription") { Task { await model.registerSubscription() } }
        Button("Register silent subscription (card updates)") { Task { await model.registerSilent() } }
        Button("Register silent subscription, Asks zone") { Task { await model.registerSilentAsks() } }
        Button("Retry outbox") { Task { await model.flushOutbox() } }
        Button("Refresh") { Task { await model.refresh() } }
        if !model.lastAction.isEmpty { Text(model.lastAction).font(.caption) }
      }
      Section("Live Activity card") {
        Button("Start bosun card") { Task { await model.startCard() } }
        Button("End card", role: .destructive) { Task { await model.endCard() } }
        // Each flips one switch and keeps the others (card mode's included).
        Toggle(
          "Update from the NSE",
          isOn: Binding(
            get: { model.cardSwitches.nse },
            set: { on in
              var switches = model.cardSwitches
              switches.nse = on
              model.setCardSwitches(switches)
            }))
        Toggle(
          "Update from silent pushes",
          isOn: Binding(
            get: { model.cardSwitches.bg },
            set: { on in
              var switches = model.cardSwitches
              switches.bg = on
              model.setCardSwitches(switches)
            }))
      }
      Section("Status") {
        ForEach(model.status, id: \.0) { row in
          HStack {
            Text(row.0)
            Spacer()
            Text(row.1).foregroundStyle(.secondary).font(.caption.monospaced())
          }
        }
      }
      DiagnosticsSendSection()
    }
  }
}
