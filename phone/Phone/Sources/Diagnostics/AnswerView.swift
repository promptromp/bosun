import SwiftUI

struct AnswerView: View {
    @EnvironmentObject var model: PhoneModel
    let ask: Ask
    @State private var text = ""

    var body: some View {
        if ask.isChoice {
            ChoiceView(ask: ask, closesWhenDone: false)
        } else {
            approval
        }
    }

    private var approval: some View {
        Form {
            Section("\(ask.deployment) · \(ask.title)") { Text(ask.body) }
            Section {
                Button("Approve") { Task { await model.answer(ask, text: "approve") } }
                Button("Deny", role: .destructive) { Task { await model.answer(ask, text: "deny") } }
            }
            Section("Free text") {
                TextField("Answer", text: $text)
                Button("Send") { Task { await model.answer(ask, text: text) } }.disabled(text.isEmpty)
            }
            if !model.lastAction.isEmpty { Text(model.lastAction).font(.caption) }
        }
        .navigationTitle(ask.askId)
    }
}
