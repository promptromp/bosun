// One request: who asked, the title and full body, every way to answer, and a typed answer.
import SwiftUI

struct RequestView: View {
  @EnvironmentObject var model: PhoneModel
  @Environment(\.dismiss) private var dismiss
  let ask: Ask
  @State private var typed = ""
  @State private var voiceOpen = false
  @State private var otherOpen = false
  @State private var noteVoiceOpen = false
  @State private var noteSent = false
  /// The Other… field, focused when the page opens with the box open.
  @FocusState private var otherFocused: Bool

  /// `startsOther`: opened from a card's Other…, with the box already open and its field focused.
  init(ask: Ask, startsOther: Bool = false) {
    self.ask = ask
    _otherOpen = State(initialValue: startsOther && ask.isProposal)
  }

  private var header: String {
    let window = SpokenName.words(ask.window)
    let mac = MacName.text(ask.deployment, macs: model.macs)
    return "\(mac) · \(window.isEmpty ? "bosun" : window) · \(Ages.text(ask.sentAt))"
  }

  var body: some View {
    BosunForm {
      Section {
        Text(header)
          .font(.subheadline).foregroundStyle(.secondary)
        Text(ask.title).font(.headline)
        if !ask.subtitle.isEmpty {
          Text(ask.subtitle).font(.subheadline).foregroundStyle(.secondary)
            .accessibilityIdentifier("request-subtitle")
        }
        // A long command's body is the command cut short: the whole command is below.
        if !ask.body.isEmpty, !ask.isCommand { Text(ask.body) }
        if ask.isCommand, !ask.effect.isEmpty {
          Text(ask.effect).foregroundStyle(.secondary).accessibilityIdentifier("request-effect")
        }
      }
      if ask.isCommand {
        CommandReview(ask: ask)
      } else if ask.needsMac {
        atMacSection
      } else {
        answerSections
      }
      if ask.isProposal { otherSections }
    }
    .navigationTitle("Request")
    .navigationBarTitleDisplayMode(.inline)
    .sheet(
      isPresented: $voiceOpen,
      onDismiss: {
        model.recompute()
        if !model.waiting.contains(ask) { dismiss() }
      },
      content: { NavigationStack { VoiceAnswerView(ask: ask) } }
    )
    .sheet(
      isPresented: $noteVoiceOpen,
      onDismiss: { if noteSent { dismiss() } },
      content: {
        NavigationStack {
          VoiceAnswerView(ask: ask) { words in
            noteSent = await model.noteProposal(ask, text: words)  // the page closes once the sheet has
          }
        }
      }
    )
  }

  /// Other… (like "chat about this"): my own words about the proposal, typed or dictated, sent to the orchestrator
  /// through bosun. Never an approval: the request stays in Waiting for Approve or Reject; at the Mac too.
  @ViewBuilder private var otherSections: some View {
    if otherOpen {
      Section {
        Button {
          noteVoiceOpen = true
        } label: {
          Label("Say it", systemImage: "mic.fill")
        }
        .accessibilityIdentifier("request-other-voice")
        TextField("Approve but…, reject because…, a question", text: $typed, axis: .vertical)
          .focused($otherFocused)
          .accessibilityIdentifier("request-other-text")
        Button("Send to the orchestrator") { sendNote() }
          .disabled(ProposalNote.words(typed) == nil)
          .accessibilityIdentifier("request-other-send")
      } header: {
        Text(CardActions.otherLabel)
      } footer: {
        Text(WhatHappens.proposalNote)
      }
      // Opened for my words, so the keyboard comes up: from the card's Other… or the page's own button. The pause
      // lets the push finish; a focus set while the page slides in is dropped.
      .task {
        try? await Task.sleep(for: .milliseconds(450))
        otherFocused = true
      }
    } else {
      Section {
        Button(CardActions.otherLabel) { otherOpen = true }
          .accessibilityIdentifier("request-other")
      } footer: {
        if let note = model.proposalNotes[ask.askId] { Text(ProposalNote.wroteLine(note)) }
      }
    }
  }

  private func sendNote() {
    let words = typed
    Task { if await model.noteProposal(ask, text: words) { dismiss() } }
  }

  /// The agent's own dialog (Claude Code's, Codex's or agy's): no way to answer it here, only where to.
  private var atMacSection: some View {
    Section {
      Label(CardActions.atMacLabel, systemImage: "desktopcomputer")
        .font(.headline)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(CardActions.atMacLabel)
        .accessibilityIdentifier("request-at-mac")
      Text(ask.missed.map(AnswerMiss.line) ?? WhatHappens.atMac).foregroundStyle(.secondary)
        .accessibilityIdentifier("request-at-mac-line")
    }
  }

  @ViewBuilder private var answerSections: some View {
    Group {
      Section(ask.isChoice ? "Options" : "Answer") {
        if ask.isChoice {
          ForEach(Array(ask.options.enumerated()), id: \.offset) { index, label in
            Button {
              send(label, via: ChoiceVia.inApp(index + 1))
            } label: {
              HStack {
                if ask.recommended == index + 1 {
                  Image(systemName: "star.fill").foregroundStyle(Palette.amber)
                }
                Text(label)
              }
            }
            .accessibilityIdentifier("option-\(index + 1)")
          }
        } else {
          Button {
            send("approve", via: "in-app")
          } label: {
            // The tick and the word in one colour, the action's (navy, light in dark mode), as Approve on Waiting.
            Label("Approve", systemImage: "checkmark").fontWeight(.semibold).foregroundStyle(Palette.action)
          }
          .accessibilityIdentifier("request-approve")
          Button {
            send("deny", via: "in-app")
          } label: {
            Label(CardActions.denyLabel(ask), systemImage: "xmark").foregroundStyle(Palette.muted)
          }
          .accessibilityIdentifier("request-deny")
        }
      }
      // bosun takes only Approve or Reject for a proposal, never words: no voice or typed answer.
      if !ask.isProposal { ownWords }
    }
  }

  @ViewBuilder private var ownWords: some View {
    Group {
      Section {
        Button {
          voiceOpen = true
        } label: {
          VStack(spacing: 6) {
            Image(systemName: "mic.fill").font(.largeTitle)
            Text("Hold to answer by voice").font(.subheadline)
          }
          .frame(maxWidth: .infinity, minHeight: 88)
          // Its own colour on the action's ground: the prominent style keeps white words, hidden on dark mode's
          // near-white navy.
          .foregroundStyle(Palette.onAction)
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
  }

  private func send(_ text: String, via: String) {
    // Recorded and out of Waiting before the first await; the upload goes on after the page is gone.
    let model = model
    let ask = ask
    Task { await model.answer(ask, text: text, via: via) }
    dismiss()
  }
}
