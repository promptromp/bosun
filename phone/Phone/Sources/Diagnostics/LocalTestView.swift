import SwiftUI

struct LocalTestView: View {
    @EnvironmentObject var model: PhoneModel
    @AppStorage(VoiceEngineChoice.defaultsKey) private var voiceEngine = VoiceEngineChoice.auto.rawValue

    var body: some View {
        Form {
            Section("Timing") {
                Stepper("Delay: \(Int(model.delay)) s", value: $model.delay, in: 1...120, step: 5)
                Toggle("Approve needs auth (ASK_DECIDE_AUTH)", isOn: $model.authApprove)
                TextField("Window", text: $model.window)
                TextField("Deployment (which bosun)", text: $model.deployment)
            }
            Section("Answer by voice") {
                Picker("Engine", selection: $voiceEngine) {
                    ForEach(VoiceEngineChoice.allCases, id: \.rawValue) { Text($0.rawValue).tag($0.rawValue) }
                }
            }
            Section("Schedule, then lock the phone") {
                ForEach(Variant.allCases, id: \.self) { v in
                    Button(v.rawValue) { Task { await model.scheduleLocal(v) } }
                }
            }
            Section("Choice asks (build 10)") {
                Button("Choice, option 2 recommended") { Task { await model.scheduleChoice(recommended: 2) } }
                Button("Choice, no recommendation") { Task { await model.scheduleChoice(recommended: nil) } }
            }
            Section("Siri Reply variants (communication; set aside)") {
                ForEach(DonationVariant.allCases, id: \.self) { d in
                    Button("communication · \(d.rawValue)") { Task { await model.scheduleLocal(.communication, donation: d) } }
                }
                Toggle("Siri contact names (bosun, orchestrator, windows)", isOn: Binding(
                    get: { model.vocabularySet }, set: { model.setVocabulary($0) }))
            }
            if !model.lastAction.isEmpty { Text(model.lastAction).font(.caption) }
        }
        .navigationTitle("Local notifications")
    }
}
