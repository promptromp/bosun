// A choice ask's option list (build 10): every option as a button, the recommended one
// marked, and voice. Opened by "Choose…" on a notification or the card, and from Asks.
import SwiftUI

struct ChoiceView: View {
    @EnvironmentObject var model: PhoneModel
    @Environment(\.dismiss) private var dismiss
    let ask: Ask
    /// True in a sheet (Choose…): close after answering.
    var closesWhenDone = true
    @State private var sent: String?

    var body: some View {
        // Back from the voice screen (or opened again): an answered ask offers nothing more.
        form.onAppear { if let earlier = AnsweredAsks.text(for: ask.askId) { sent = earlier } }
    }

    private var form: some View {
        Form {
            Section(SpokenName.sender(window: ask.window, deployment: ask.deployment)) {
                Text(ask.title).font(.headline)
                if !ask.body.isEmpty { Text(ask.body) }
            }
            Section("Options") {
                ForEach(Array(ask.options.enumerated()), id: \.offset) { i, label in
                    Button {
                        // Recorded before the first await; the upload goes on after the sheet is gone.
                        let model = model, ask = ask
                        Task { await model.answerOption(ask, index: i + 1) }
                        sent = label
                        if closesWhenDone { dismiss() }
                    } label: {
                        HStack {
                            Text("\(i + 1). \(label)")
                            Spacer()
                            if ask.recommended == i + 1 {
                                Label("Recommended", systemImage: "star.fill").font(.caption).labelStyle(.titleAndIcon)
                            }
                        }
                    }
                    .disabled(sent != nil)
                    .accessibilityIdentifier("choice-option-\(i + 1)")
                }
            }
            if sent == nil {
                Section {
                    NavigationLink("Answer by voice") { VoiceAnswerView(ask: ask) }
                }
            }
            if let sent { Text("Answered: \(sent)").font(.caption) }
        }
        .navigationTitle("Choose")
    }
}
