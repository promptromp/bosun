// One request: who asked, the title and full body, every way to answer, and a typed answer.
import SwiftUI

struct RequestView: View {
  @EnvironmentObject var model: PhoneModel
  @Environment(\.dismiss) private var dismiss
  @Environment(\.scenePhase) private var scenePhase
  let ask: Ask
  /// Opened from an Other… (the card's, the Lock Screen card's, the Live Activity's): the box comes first.
  private let startsOther: Bool
  @State private var typed = ""
  @State private var voiceOpen = false
  @State private var otherOpen = false
  @State private var noteVoiceOpen = false
  @State private var noteSent = false
  /// The Other… field, focused when the page opens with the box open.
  @FocusState private var otherFocused: Bool
  /// The field has had the keyboard once: a later return to the app leaves a keyboard I put away down.
  @State private var otherFocusHeld = false
  /// Bumped once the keyboard is up, to scroll Send into sight above it.
  @State private var revealSend = 0
  /// Bumped before each try at the keyboard, to bring the field's row into the form (a lazy one builds a row, and
  /// runs its tasks, only once it is in sight: a long request or a large text size leaves the box below).
  @State private var revealField = 0

  /// `startsOther`: opened from a card's Other…, with the box already open and its field focused.
  init(ask: Ask, startsOther: Bool = false) {
    self.ask = ask
    self.startsOther = startsOther && ask.isProposal
    _otherOpen = State(initialValue: startsOther && ask.isProposal)
  }

  private var header: String {
    let window = SpokenName.words(ask.window)
    let mac = MacName.text(ask.deployment, macs: model.macs)
    return "\(mac) · \(window.isEmpty ? "bosun" : window) · \(Ages.text(ask.sentAt))"
  }

  var body: some View {
    ScrollViewReader { proxy in
      page
        .onChange(of: revealField) { _, _ in proxy.scrollTo(OtherFocus.fieldRow, anchor: .center) }
        .onChange(of: revealSend) { _, _ in
          withAnimation { proxy.scrollTo(OtherFocus.sendRow, anchor: .bottom) }
        }
        // The box grows as the words wrap (at a large text size, after a few): Send stays above the keyboard.
        .onChange(of: typed) { _, _ in
          if otherFocusHeld { proxy.scrollTo(OtherFocus.sendRow, anchor: .bottom) }
        }
        // Opened from an Other…: the page, not the box's row, drives the keyboard, so it comes up wherever the box
        // is.
        .task { if startsOther { await focusOther() } }
        .onChange(of: scenePhase) { _, phase in
          if phase == .active, otherOpen, !otherFocusHeld { Task { await focusOther() } }
        }
    }
  }

  private var page: some View {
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
      // Opened for my words: the box under the title, where the keyboard leaves it in sight.
      if startsOther { otherSections }
      if let unsent = ask.unsent {
        unsentSection(unsent)
      } else if ask.isNotice {
        NoticeSection()
      } else if ask.isCommand {
        CommandReview(ask: ask)
      } else if ask.needsMac {
        atMacSection
      } else {
        answerSections
      }
      if ask.isProposal, !startsOther { otherSections }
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
          .id(OtherFocus.fieldRow)
        Button {
          sendNote()
        } label: {
          // A filled button on the action's navy, so it reads as one (navy words alone read as plain text), with
          // its own words' colour: the prominent style's white is hidden on dark mode's near-white navy, and on the
          // pale grey it is while there are no words yet, which takes the muted ink instead.
          Text("Send to the orchestrator").fontWeight(.semibold)
            .foregroundStyle(ProposalNote.words(typed) == nil ? Palette.muted : Palette.onAction)
            .frame(maxWidth: .infinity)
        }
        .buttonStyle(.borderedProminent)
        // A rounded rectangle, not a capsule: at the largest text size the words take three lines.
        .buttonBorderShape(.roundedRectangle(radius: 12))
        .tint(Palette.action)
        .disabled(ProposalNote.words(typed) == nil)
        .accessibilityIdentifier("request-other-send")
        .id(OtherFocus.sendRow)
      } header: {
        Text(CardActions.otherLabel)
      } footer: {
        Text(WhatHappens.proposalNote)
      }
      // Opened by the page's own Other… (in sight, as just tapped): the keyboard comes up. From a card's, the page
      // does it.
      .task { if !startsOther { await focusOther() } }
    } else {
      Section {
        Button(CardActions.otherLabel) { otherOpen = true }
          .accessibilityIdentifier("request-other")
      } footer: {
        if let note = model.proposalNotes[ask.askId] { Text(ProposalNote.wroteLine(note)) }
      }
    }
  }

  /// Gives the field the keyboard, again until it holds: a focus set while the page slides in, or while the app is
  /// still coming up from the Lock Screen or the background, is dropped.
  private func focusOther() async {
    for _ in 0..<OtherFocus.tries {
      try? await Task.sleep(for: OtherFocus.pause)
      if Task.isCancelled || otherFocusHeld { return }
      guard scenePhase == .active else { continue }
      revealField += 1
      try? await Task.sleep(for: OtherFocus.settle)
      otherFocused = true
      try? await Task.sleep(for: OtherFocus.settle)
      if otherFocused {
        otherFocusHeld = true
        // Once the keyboard has slid up: the form keeps the field in sight, but Send, under it, behind the keys.
        try? await Task.sleep(for: OtherFocus.keyboard)
        revealSend += 1
        return
      }
    }
  }

  private func sendNote() {
    let words = typed
    Task { if await model.noteProposal(ask, text: words) { dismiss() } }
  }

  /// Answered on this phone, the answer not sent yet (`Ask.unsent`): what was answered, and Send now; never a second
  /// answer.
  private func unsentSection(_ text: String) -> some View {
    Section {
      Label(AnswerUnsent.label, systemImage: "icloud.slash")
        .font(.headline)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(AnswerUnsent.label)
        .accessibilityIdentifier("request-unsent")
      Text(AnswerUnsent.line(text, attempt: ask.unsentTry)).foregroundStyle(.secondary)
        .accessibilityIdentifier("request-unsent-line")
      Button(ask.unsentTry == .sending ? AnswerUnsent.sending : AnswerUnsent.sendNow) {
        Task { await model.flushOutbox() }
      }
      .disabled(ask.unsentTry == .sending)
      .accessibilityIdentifier("request-send-now")
    }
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

/// How the Other… field gets the keyboard: a try after each pause, the focus read back after it settles.
enum OtherFocus {
  static let tries = 12
  static let pause = Duration.milliseconds(350)
  static let settle = Duration.milliseconds(150)
  static let keyboard = Duration.milliseconds(400)
  /// The row Send is in, scrolled to above the keyboard.
  static let sendRow = "request-other-send-row"
  /// The field's row, scrolled into the form before it is focused.
  static let fieldRow = "request-other-field-row"
}
