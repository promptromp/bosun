// "Answer by voice": the notification action opens the app on the ask's answer screen,
// listening at once. Engines, in order: SpeechAnalyzer + SpeechTranscriber (iOS 26+,
// with its on-device assets installed), SFSpeechRecognizer + AVAudioEngine, and last a
// focused text field (no audio: busy, refused, or no usable input). The listener is in
// VoiceListener.swift, the screen in VoiceAnswerView.swift.
import AVFAudio
import Speech
import SwiftUI

extension Ask: Identifiable {
  var id: String { askId }
}

/// Where a notification action sends the UI.
@MainActor
final class AppRouter: ObservableObject {
  static let shared = AppRouter()
  @Published var voiceAsk: Ask?
  /// A choice ask's option list (build 10): "Choose…" on a notification or the card.
  @Published var chooseAsk: Ask?
  /// A long command's page (`CommandAsk`), opened from the Lock Screen card: Waiting opens it by this id.
  @Published var reviewAskId: String?
  /// A proposal whose page the card opened with Other… open: Waiting opens it once the request is loaded.
  @Published var otherAskId: String?
  /// The Waiting list itself, asked for by a tap on a notice's notification (`Notice.opensWaiting`): RootView shows
  /// the tab and WaitingView goes back to its list.
  @Published var waitingListAsked = false
  /// Settings, opened from the header's gear as a sheet.
  @Published var settingsShown = false

  /// The card's links: "Answer by voice" (the answer screen, listening) and "Choose…"
  /// (the option list), for the ask the card shows (or the cached latest, if the same).
  func openCardLink(_ url: URL) {
    guard let (target, askId) = CardLink.parse(url) else { return }
    let fromCard = CardControl.liveState()?.ask
    let ask =
      [fromCard, LatestAsk.load()].compactMap { $0 }.first { $0.askId == askId }
      ?? Ask(
        askId: askId.isEmpty ? "unknown" : askId, title: "bosun", body: "", variant: .active,
        window: "bosun", category: AskCategory.decide, sentAt: Date())
    Recorder.note(
      "la-\(target.rawValue)-open",
      "askId=\(ask.askId) found=\(fromCard?.askId == askId) "
        + "options=\(ask.options.count)", source: Source.app)
    // A long command opens its page, from Waiting's own copy (the card carries no command).
    if target == .review {
      reviewAskId = askId
      return
    }
    // Other… on a proposal: its page, with the box open, from Waiting's own copy as a long command's.
    if target == .other {
      otherAskId = askId
      return
    }
    guard !ask.needsMac else { return }
    switch target {
    case .voice: voiceAsk = ask
    case .choose: chooseAsk = ask
    case .review, .other: break
    }
  }
}

/// A runtime override, so one build can test each engine (Local tab).
enum VoiceEngineChoice: String, CaseIterable, Sendable {
  case auto
  case analyzer
  case sfspeech
  case text

  static let defaultsKey = "voiceEngine"

  static var current: VoiceEngineChoice {
    VoiceEngineChoice(rawValue: UserDefaults.standard.string(forKey: defaultsKey) ?? "") ?? .auto
  }
}

struct VoiceFailure: Error, CustomStringConvertible {
  var description: String
}

// MARK: - The screen's model

@MainActor
final class VoiceModel: ObservableObject {
  enum Phase: Equatable {
    case idle
    case starting
    case listening(String)  // engine
    case stopped
    case text(String)  // why it fell back to typing
    case sent
  }

  @Published var phase: Phase = .idle
  @Published var transcript = ""
  let ask: Ask

  /// For a choice ask: the option what was said picks (build 10), shown before Send.
  var matched: OptionMatch.Result? {
    OptionMatch.match(transcript, options: ask.options, recommended: ask.recommended)
  }
  private let listener = VoiceListener()
  private var engineName = "text"

  init(ask: Ask) {
    self.ask = ask
  }

  /// Waits (up to 5 s) until the app is really active: from the lock screen a
  /// .foreground action opens it mid-unlock, and an audio session activated before then
  /// can fail. A watchdog drops to typing if starting takes over 8 s.
  func startWhenActive() async {
    for _ in 0..<50 where UIApplication.shared.applicationState != .active {
      try? await Task.sleep(nanoseconds: 100_000_000)
    }
    Task { [weak self] in
      try? await Task.sleep(nanoseconds: 8_000_000_000)
      self?.startTimedOut()
    }
    await start()
  }

  private func startTimedOut() {
    guard phase == .starting || phase == .idle else { return }
    phase = .text("start timed out")
    Recorder.note(
      "voice-error", "askId=\(ask.askId) fallback=text reason=start timed out (8 s)", source: Source.app)
  }

  func start() async {
    guard phase == .idle || phase == .stopped else { return }
    phase = .starting
    transcript = ""
    let (engine, notes) = await listener.start(
      choice: VoiceEngineChoice.current,
      onUpdate: { [weak self] text in Task { @MainActor in self?.transcript = text } },
      onError: { [weak self] message in
        Task { @MainActor in self?.listeningFailed(message) }
      })
    let skipped = notes.joined(separator: "; ")
    guard phase == .starting else {
      // The watchdog already switched to typing.
      if engine != nil { await listener.stop() }
      return
    }
    if let engine {
      engineName = engine
      phase = .listening(engine)
      let mic =
        AVAudioSession.sharedInstance().currentRoute.inputs.first.map { "\($0.portType.rawValue)" } ?? "none"
      Recorder.note(
        "voice-start",
        "askId=\(ask.askId) engine=\(engine) input=\(mic)" + (skipped.isEmpty ? "" : " skipped=\(skipped)"),
        source: Source.app)
    } else {
      engineName = "text"
      phase = .text(skipped)
      Recorder.note("voice-error", "askId=\(ask.askId) fallback=text reason=\(skipped)", source: Source.app)
    }
  }

  private func listeningFailed(_ message: String) {
    Recorder.note("voice-error", "askId=\(ask.askId) engine=\(engineName) \(message)", source: Source.app)
    if case .listening = phase { phase = .stopped }
  }

  func stop() async {
    if case .listening = phase {
      await listener.stop()
      phase = .stopped
    }
  }

  func retry() async {
    await stop()
    phase = .idle
    await start()
  }

  /// `asSaid`: send the transcript even when it matched an option.
  func send(asSaid: Bool = false) async {
    await stop()
    // An ask at the Mac takes no answer from the phone; the screen never opens for one, but a stale card could.
    guard !ask.needsMac else {
      Recorder.note("answer-refused", "askId=\(ask.askId) via=in-app-voice at-mac", source: Source.app)
      return
    }
    // One answer per ask in the app.
    if let earlier = AnsweredAsks.text(for: ask.askId) {
      phase = .sent
      Recorder.note(
        "answer-refused", "askId=\(ask.askId) via=in-app-voice earlier=\"\(earlier)\"", source: Source.app)
      return
    }
    let said = transcript.trimmingCharacters(in: .whitespacesAndNewlines)
    // A choice ask: the matched option's label, else what was said, as free text.
    let match = asSaid ? nil : matched
    let text = match.map { ask.options[$0.index - 1] } ?? said
    let locked = !UIApplication.shared.isProtectedDataAvailable
    let choice =
      ask.isChoice
      ? " option=\(match.map { "\($0.index) how=\($0.how)" } ?? (asSaid ? "as-said" : "none")) said=\"\(said)\""
      : ""
    let event = Recorder.event(
      "voice-final",
      "askId=\(ask.askId) deployment=\(ask.deployment) engine=\(engineName) chars=\(said.count)"
        + choice,
      source: Source.app, locked: locked)
    let answer = Recorder.answer(
      askId: ask.askId, text: text, via: "in-app-voice", source: Source.app, locked: locked,
      deployment: ask.deployment, title: ask.title, window: ask.window)
    phase = .sent
    _ = await CardControl.markAnswered(askId: ask.askId, text: text, by: "voice")
    if !BosunConfig.demo {
      await Recorder.upload([event, answer], source: Source.app)
      await CardControl.markSent(askId: ask.askId, by: "voice")
    }
  }

  func cancel() async {
    await stop()
    Recorder.note("voice-cancel", "askId=\(ask.askId) engine=\(engineName)", source: Source.app)
  }
}
