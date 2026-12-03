// "Answer by voice": the notification action opens the app on the ask's answer screen,
// listening at once. Engines, in order: SpeechAnalyzer + SpeechTranscriber (iOS 26+,
// with its on-device assets installed), SFSpeechRecognizer + AVAudioEngine, and last a
// focused text field (no audio: busy, refused, or no usable input).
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

    /// The card's links: "Answer by voice" (the answer screen, listening) and "Choose…"
    /// (the option list), for the ask the card shows (or the cached latest, if the same).
    func openCardLink(_ url: URL) {
        guard let (target, askId) = CardLink.parse(url) else { return }
        let fromCard = CardControl.liveState()?.ask
        let ask = [fromCard, LatestAsk.load()].compactMap { $0 }.first { $0.askId == askId }
            ?? Ask(askId: askId.isEmpty ? "unknown" : askId, title: "bosun", body: "", variant: .active,
                   window: "bosun", category: AskCategory.decide, sentAt: Date())
        Recorder.note("la-\(target.rawValue)-open", "askId=\(ask.askId) found=\(fromCard?.askId == askId) "
                          + "options=\(ask.options.count)", source: Source.app)
        switch target {
        case .voice: voiceAsk = ask
        case .choose: chooseAsk = ask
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

// MARK: - The listener (nonisolated: the audio tap and recognizer callbacks run off main)

final class VoiceListener: @unchecked Sendable {
    typealias Update = @Sendable (String) -> Void
    typealias Failure = @Sendable (String) -> Void

    private let engine = AVAudioEngine()
    private var stopWork: (@Sendable () async -> Void)?
    private var tapInstalled = false

    /// Starts listening with the first engine `choice` allows that works. Returns the
    /// engine's name, or why none could start (the caller falls back to text). `notes`
    /// collects why earlier engines were skipped.
    func start(choice: VoiceEngineChoice, onUpdate: @escaping Update, onError: @escaping Failure)
        async -> (engine: String?, notes: [String])
    {
        var notes: [String] = []
        if choice == .text { return (nil, ["text chosen"]) }
        let format: AVAudioFormat
        do {
            format = try prepareAudio()
        } catch {
            return (nil, ["audio: \(error)"])
        }
        if choice == .auto || choice == .analyzer {
            if #available(iOS 26.0, *) {
                do {
                    try await startAnalyzer(format: format, onUpdate: onUpdate, onError: onError)
                    return ("analyzer", notes)
                } catch {
                    notes.append("analyzer: \(error)")
                    teardownAudio(deactivate: false)
                }
            } else {
                notes.append("analyzer: needs iOS 26")
            }
        }
        if choice == .auto || choice == .sfspeech {
            do {
                try startSFSpeech(format: format, onUpdate: onUpdate, onError: onError)
                return ("sfspeech", notes)
            } catch {
                notes.append("sfspeech: \(error)")
                teardownAudio(deactivate: false)
            }
        }
        teardownAudio(deactivate: true)
        return (nil, notes)
    }

    func stop() async {
        let work = stopWork
        stopWork = nil
        await work?()
        teardownAudio(deactivate: true)
    }

    /// The session first, then the input format: a 0 Hz or 0-channel format (no input, or
    /// the session refused) would make installTap raise, which cannot be caught.
    private func prepareAudio() throws -> AVAudioFormat {
        let session = AVAudioSession.sharedInstance()
        // .allowBluetoothHFP: the AirPods' microphone when they are in; without it .record
        // uses the phone's own microphone. (No .duckOthers: it is invalid with .record,
        // and setCategory would throw.)
        try session.setCategory(.record, mode: .measurement, options: [.allowBluetoothHFP])
        try session.setActive(true, options: .notifyOthersOnDeactivation)
        let format = engine.inputNode.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else {
            throw VoiceFailure(description: "no usable input (\(format.sampleRate) Hz, \(format.channelCount) ch)")
        }
        return format
    }

    private func teardownAudio(deactivate: Bool) {
        engine.stop()
        if tapInstalled {
            engine.inputNode.removeTap(onBus: 0)
            tapInstalled = false
        }
        if deactivate {
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        }
    }

    private func installTap(format: AVAudioFormat, _ block: @escaping AVAudioNodeTapBlock) throws {
        engine.inputNode.installTap(onBus: 0, bufferSize: 4096, format: format, block: block)
        tapInstalled = true
        engine.prepare()
        try engine.start()
    }

    @available(iOS 26.0, *)
    private func startAnalyzer(format: AVAudioFormat, onUpdate: @escaping Update, onError: @escaping Failure) async throws {
        guard let locale = await SpeechTranscriber.supportedLocale(equivalentTo: Locale.current) else {
            throw VoiceFailure(description: "locale \(Locale.current.identifier) unsupported")
        }
        let transcriber = SpeechTranscriber(locale: locale, preset: .progressiveTranscription)
        let status = await AssetInventory.status(forModules: [transcriber])
        if status != .installed {
            // Start the download for next time; this answer uses the next engine.
            if let request = try? await AssetInventory.assetInstallationRequest(supporting: [transcriber]) {
                Task.detached { try? await request.downloadAndInstall() }
            }
            throw VoiceFailure(description: "assets \(status), download requested")
        }
        guard let target = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber]) else {
            throw VoiceFailure(description: "no compatible audio format")
        }
        guard let converter = AVAudioConverter(from: format, to: target) else {
            throw VoiceFailure(description: "no converter \(format) -> \(target)")
        }
        let analyzer = SpeechAnalyzer(modules: [transcriber])
        try await analyzer.prepareToAnalyze(in: target)
        let (stream, input) = AsyncStream<AnalyzerInput>.makeStream()
        let results = Task {
            var finalized = ""
            do {
                for try await r in transcriber.results {
                    let text = String(r.text.characters)
                    if r.isFinal {
                        finalized += text
                        onUpdate(finalized)
                    } else {
                        onUpdate(finalized + text)
                    }
                }
            } catch {
                onError("analyzer results: \(error)")
            }
        }
        let box = ConverterBox(converter: converter, target: target)
        try installTap(format: format) { buffer, _ in
            if let converted = box.convert(buffer) { input.yield(AnalyzerInput(buffer: converted)) }
        }
        do {
            try await analyzer.start(inputSequence: stream)
        } catch {
            input.finish()
            results.cancel()
            throw error
        }
        stopWork = {
            input.finish()
            try? await analyzer.finalizeAndFinishThroughEndOfInput()
            _ = await withTimeout(2) { () -> Bool? in
                await results.value
                return true
            }
        }
    }

    private func startSFSpeech(format: AVAudioFormat, onUpdate: @escaping Update, onError: @escaping Failure) throws {
        guard SFSpeechRecognizer.authorizationStatus() == .authorized else {
            throw VoiceFailure(description: "speech recognition not authorized")
        }
        guard let recognizer = SFSpeechRecognizer(locale: Locale.current) ?? SFSpeechRecognizer(),
              recognizer.isAvailable
        else {
            throw VoiceFailure(description: "recognizer unavailable for \(Locale.current.identifier)")
        }
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.shouldReportPartialResults = true
        request.addsPunctuation = true
        if recognizer.supportsOnDeviceRecognition { request.requiresOnDeviceRecognition = true }
        let task = recognizer.recognitionTask(with: request) { result, error in
            if let result { onUpdate(result.bestTranscription.formattedString) }
            if let error, result?.isFinal != true { onError("sfspeech: \(error.localizedDescription)") }
        }
        try installTap(format: format) { buffer, _ in request.append(buffer) }
        let taskBox = UncheckedBox(task)
        let requestBox = UncheckedBox(request)
        stopWork = {
            requestBox.value.endAudio()
            try? await Task.sleep(nanoseconds: 600_000_000)  // let the last partial land
            taskBox.value.finish()
        }
    }
}

/// The audio tap's converter, used only from the tap's thread.
private final class ConverterBox: @unchecked Sendable {
    let converter: AVAudioConverter
    let target: AVAudioFormat

    init(converter: AVAudioConverter, target: AVAudioFormat) {
        self.converter = converter
        self.target = target
    }

    func convert(_ buffer: AVAudioPCMBuffer) -> AVAudioPCMBuffer? {
        let ratio = target.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 1
        guard let out = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: capacity) else { return nil }
        var fed = false
        var error: NSError?
        let status = converter.convert(to: out, error: &error) { _, inputStatus in
            if fed {
                inputStatus.pointee = .noDataNow
                return nil
            }
            fed = true
            inputStatus.pointee = .haveData
            return buffer
        }
        return status == .error || out.frameLength == 0 ? nil : out
    }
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
        Recorder.note("voice-error", "askId=\(ask.askId) fallback=text reason=start timed out (8 s)", source: Source.app)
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
            let mic = AVAudioSession.sharedInstance().currentRoute.inputs.first.map { "\($0.portType.rawValue)" } ?? "none"
            Recorder.note("voice-start",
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
        // One answer per ask in the app.
        if let earlier = AnsweredAsks.text(for: ask.askId) {
            phase = .sent
            Recorder.note("answer-refused", "askId=\(ask.askId) via=in-app-voice earlier=\"\(earlier)\"", source: Source.app)
            return
        }
        let said = transcript.trimmingCharacters(in: .whitespacesAndNewlines)
        // A choice ask: the matched option's label, else what was said, as free text.
        let match = asSaid ? nil : matched
        let text = match.map { ask.options[$0.index - 1] } ?? said
        let locked = !UIApplication.shared.isProtectedDataAvailable
        let choice = ask.isChoice
            ? " option=\(match.map { "\($0.index) how=\($0.how)" } ?? (asSaid ? "as-said" : "none")) said=\"\(said)\"" : ""
        let e = Recorder.event("voice-final",
                               "askId=\(ask.askId) deployment=\(ask.deployment) engine=\(engineName) chars=\(said.count)"
                                   + choice,
                               source: Source.app, locked: locked)
        let a = Recorder.answer(askId: ask.askId, text: text, via: "in-app-voice", source: Source.app, locked: locked,
                                deployment: ask.deployment, title: ask.title, window: ask.window)
        phase = .sent
        _ = await CardControl.markAnswered(askId: ask.askId, text: text, by: "voice")
        if !BosunConfig.demo { await Recorder.upload([e, a], source: Source.app) }
    }

    func cancel() async {
        await stop()
        Recorder.note("voice-cancel", "askId=\(ask.askId) engine=\(engineName)", source: Source.app)
    }
}

// MARK: - The screen

struct VoiceAnswerView: View {
    @StateObject private var voice: VoiceModel
    @Environment(\.dismiss) private var dismiss
    @FocusState private var typing: Bool

    init(ask: Ask) {
        _voice = StateObject(wrappedValue: VoiceModel(ask: ask))
    }

    var body: some View {
        Form {
            Section(voice.ask.deployment == Deployment.fallback ? (voice.ask.title.isEmpty ? "bosun" : voice.ask.title)
                    : "\(voice.ask.deployment) · \(voice.ask.title)") {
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
                    ForEach(Array(voice.ask.options.enumerated()), id: \.offset) { i, label in
                        HStack {
                            Text("\(i + 1). \(label)")
                            if voice.ask.recommended == i + 1 { Text("recommended").font(.caption).foregroundStyle(.secondary) }
                            Spacer()
                            if voice.matched?.index == i + 1 { Image(systemName: "checkmark.circle.fill").foregroundStyle(.green) }
                        }
                    }
                    Text(voice.matched.map { "Send will answer: \(voice.ask.options[$0.index - 1])" }
                         ?? "No option matched: Send sends what you said.")
                        .font(.caption)
                }
            }
            Section {
                Button("Send") {
                    Task {
                        await voice.send()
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
        .navigationTitle("Answer by voice")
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
