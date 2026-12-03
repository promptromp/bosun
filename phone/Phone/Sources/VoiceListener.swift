// "Answer by voice"'s listener (nonisolated: the audio tap and recognizer callbacks run off main).
import AVFAudio
import Speech

final class VoiceListener: @unchecked Sendable {
  typealias Update = @Sendable (String) -> Void
  typealias Failure = @Sendable (String) -> Void

  private let engine = AVAudioEngine()
  private var stopWork: (@Sendable () async -> Void)?
  private var tapInstalled = false

  /// Starts listening with the first engine `choice` allows that works. Returns the
  /// engine's name, or why none could start (the caller falls back to text). `notes`
  /// collects why earlier engines were skipped.
  func start(
    choice: VoiceEngineChoice, onUpdate: @escaping Update, onError: @escaping Failure
  ) async -> (engine: String?, notes: [String]) {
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
  private func startAnalyzer(
    format: AVAudioFormat, onUpdate: @escaping Update, onError: @escaping Failure
  ) async throws {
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
        for try await result in transcriber.results {
          let text = String(result.text.characters)
          if result.isFinal {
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

  private func startSFSpeech(
    format: AVAudioFormat, onUpdate: @escaping Update, onError: @escaping Failure
  ) throws {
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
