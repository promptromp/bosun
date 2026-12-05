// "Answer by voice"'s screen.
import SwiftUI

struct VoiceAnswerView: View {
  @StateObject private var voice: VoiceModel
  @Environment(\.dismiss) private var dismiss
  @FocusState private var typing: Bool
  /// Other… on a proposal: Send hands the words to this instead of answering (never an answer to the request).
  private let onNote: ((String) async -> Void)?

  init(ask: Ask, onNote: ((String) async -> Void)? = nil) {
    _voice = StateObject(wrappedValue: VoiceModel(ask: ask))
    self.onNote = onNote
  }

  var body: some View {
    BosunForm {
      Section(
        voice.ask.deployment == Deployment.fallback
          ? (voice.ask.title.isEmpty ? "bosun" : voice.ask.title)
          : "\(voice.ask.deployment) · \(voice.ask.title)"
      ) {
        if !voice.ask.body.isEmpty { Text(voice.ask.body) }
        if let earlier = AnsweredAsks.text(for: voice.ask.askId) {
          Text("Already answered: \(earlier)").font(.caption).foregroundStyle(.orange)
        }
        if voice.ask.askId == "unknown" {
          Text("This notification did not say which ask it was; the answer is filed as unknown.")
            .font(.caption).foregroundStyle(.secondary)
        }
      }
      Section(header) {
        switch voice.phase {
        case .text:
          TextField("Type your answer", text: $voice.transcript, axis: .vertical)
            .focused($typing)
            .onAppear { typing = true }
        default:
          Text(voice.transcript.isEmpty ? "…" : voice.transcript)
            .frame(maxWidth: .infinity, minHeight: 80, alignment: .topLeading)
        }
      }
      if voice.ask.isChoice {
        Section("Options") {
          ForEach(Array(voice.ask.options.enumerated()), id: \.offset) { index, label in
            HStack {
              Text("\(index + 1). \(label)")
              if voice.ask.recommended == index + 1 {
                Text("recommended").font(.caption).foregroundStyle(.secondary)
              }
              Spacer()
              if voice.matched?.index == index + 1 {
                Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
              }
            }
          }
          Text(
            voice.matched.map { "Send will answer: \(voice.ask.options[$0.index - 1])" }
              ?? "No option matched: Send sends what you said."
          )
          .font(.caption)
        }
      }
      Section {
        Button("Send") {
          Task {
            if let onNote {
              await voice.stop()
              await onNote(voice.transcript)
            } else {
              await voice.send()
            }
            dismiss()
          }
        }
        .disabled(voice.transcript.trimmingCharacters(in: .whitespaces).isEmpty || voice.phase == .sent)
        if voice.ask.isChoice, voice.matched != nil {
          // The match can be wrong: send the words instead.
          Button("Send what I said") {
            Task {
              await voice.send(asSaid: true)
              dismiss()
            }
          }
          .disabled(voice.phase == .sent)
        }
        Button("Retry") { Task { await voice.retry() } }
        Button("Cancel", role: .cancel) {
          Task {
            await voice.cancel()
            dismiss()
          }
        }
      }
    }
    .navigationTitle(onNote == nil ? "Answer by voice" : "Other… by voice")
    // Not scenePhase: inside a sheet it is reported not to track reliably.
    .task { await voice.startWhenActive() }
    .onDisappear { Task { await voice.stop() } }
  }

  private var header: String {
    switch voice.phase {
    case .idle, .starting: return "Starting…"
    case .listening(let engine): return "Listening (\(engine))"
    case .stopped: return "Stopped"
    case .text(let why): return "Type it (\(why))"
    case .sent: return "Sent"
    }
  }
}
