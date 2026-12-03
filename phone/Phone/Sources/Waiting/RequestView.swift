// One request: who asked, the title and full body, every way to answer, and a typed answer.
import SwiftUI

struct RequestView: View {
    @EnvironmentObject var model: PhoneModel
    @Environment(\.dismiss) private var dismiss
    let ask: Ask
    @State private var typed = ""
    @State private var voiceOpen = false

    var body: some View {
        Form {
            Section {
                Text("\(MacName.text(ask.deployment)) · \(SpokenName.words(ask.window).isEmpty ? "bosun" : SpokenName.words(ask.window)) · \(Ages.text(ask.sentAt))")
                    .font(.subheadline).foregroundStyle(.secondary)
                Text(ask.title).font(.headline)
                if !ask.body.isEmpty { Text(ask.body) }
            }
            Section(ask.isChoice ? "Options" : "Answer") {
                if ask.isChoice {
                    ForEach(Array(ask.options.enumerated()), id: \.offset) { i, label in
                        Button { send(label, via: ChoiceVia.inApp(i + 1)) } label: {
                            HStack {
                                if ask.recommended == i + 1 { Image(systemName: "star.fill").foregroundStyle(.blue) }
                                Text(label)
                            }
                        }
                        .accessibilityIdentifier("option-\(i + 1)")
                    }
                } else {
                    Button { send("approve", via: "in-app") } label: {
                        Label("Approve", systemImage: "checkmark")
                    }
                    .accessibilityIdentifier("request-approve")
                    .tint(.green)
                    Button { send("deny", via: "in-app") } label: {
                        Label("Deny", systemImage: "xmark")
                    }
                    .accessibilityIdentifier("request-deny")
                    .tint(.gray)
                }
            }
            Section {
                Button { voiceOpen = true } label: {
                    VStack(spacing: 6) {
                        Image(systemName: "mic.fill").font(.largeTitle)
                        Text("Hold to answer by voice").font(.subheadline)
                    }
                    .frame(maxWidth: .infinity, minHeight: 88)
                }
                .accessibilityIdentifier("request-voice")
                .buttonStyle(.borderedProminent)
                .listRowInsets(EdgeInsets())
                .listRowBackground(Color.clear)
            }
            Section("Type an answer") {
                TextField("Your answer", text: $typed, axis: .vertical)
                    .accessibilityIdentifier("request-text")
                Button("Send") { send(typed.trimmingCharacters(in: .whitespacesAndNewlines), via: "in-app") }
                    .disabled(typed.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .accessibilityIdentifier("request-send")
            }
        }
        .navigationTitle("Request")
        .navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $voiceOpen, onDismiss: { model.recompute(); if !model.waiting.contains(ask) { dismiss() } }) {
            NavigationStack { VoiceAnswerView(ask: ask) }
        }
    }

    private func send(_ text: String, via: String) {
        // Recorded and out of Waiting before the first await; the upload goes on after the page is gone.
        let model = model, ask = ask
        Task { await model.answer(ask, text: text, via: via) }
        dismiss()
    }
}
