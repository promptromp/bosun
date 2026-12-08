// Compose by voice (docs/phone-app.md, "Compose by voice"): "Tell bosun", Siri asks what bosun should do, then Face ID,
// then the words go as the compose sheet's Send sends them, to the Mac the sheet would pick, through the one
// `ComposeModel`. Behind the same unlock as Answer in bosun (`.requiresAuthentication`), and Face ID on top every time,
// as the sheet asks: bosun files a composed task as accepted on the strength of it. The decisions are the codec's
// (`VoiceCompose`); this is the I/O around them.
import AppIntents
import Foundation

struct ComposeBosunIntent: AppIntent {
  static let title: LocalizedStringResource = "New for bosun"
  static let description = IntentDescription(
    "Send bosun new work in your own words, after Face ID, as the compose sheet's Send does.")
  static let openAppWhenRun: Bool = false
  /// In the background; in front only when Face ID could not ask from there.
  @available(iOS 26.0, *)
  static var supportedModes: IntentModes { [.background, .foreground(.dynamic)] }
  static let authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication

  @Parameter(title: "What to do", requestValueDialog: IntentDialog("What should bosun do?"))
  var text: String

  /// iCloud's Mac records within this, as the other phrases wait for the asks.
  private static let macsTimeout = 4.0
  /// The upload within this; past it the send goes on, the phone keeps the compose and From you follows it.
  private static let sendTimeout = 8.0

  func perform() async throws -> some IntentResult & ProvidesDialog {
    let (_, started) = await IntentSupport.begin("ComposeBosunIntent")
    var events = [started]
    // The words and the Mac first, nothing sent: perform() may run again from the top.
    let macs = ComposeRules.textProblem(text) == nil ? await Self.macs() : []
    let command: Command
    let mac: String
    switch VoiceCompose.plan(text: text, macs: macs) {
    case .refuse(let line):
      events.append(Self.event("refused", line))
      Self.upload(events)
      return .result(dialog: IntentDialog(stringLiteral: line))
    case .send(let planned, let name):
      (command, mac) = (planned, name)
    }
    let reason = CommandText.sentence(command, mac: mac, updateVersion: nil)
    let (step, path) = try await confirm(reason: reason)
    guard step == .send else {
      let line = if case .stop(let said) = step { said } else { VoiceCompose.openTheApp }
      events.append(Self.event("not-sent", "faceid=\(path) \(line)"))
      Self.upload(events)
      return .result(dialog: IntentDialog(stringLiteral: line))
    }
    // Confirmed: sent last, as the sheet sends, and waited for only so long; the send goes on past the wait.
    let sending = Task { @MainActor in
      await ComposeModel.shared.send(command, macName: mac, model: nil, announce: false)
    }
    let toast = await withTimeout(Self.sendTimeout) { await sending.value }
    let state = toast.map { $0.waiting ? "held" : "sent" } ?? "slow"
    events.append(Self.event(state, "faceid=\(path) command=\(command.commandId) mac=\(command.deployment)"))
    Self.upload(events)
    return .result(dialog: IntentDialog(stringLiteral: VoiceCompose.said(toast, mac: mac)))
  }

  /// Face ID (demo mode skips it), once more with the app in front when it could not ask from Siri. Returns what
  /// comes next and the path it took, for the log (`faceid=`), so a device run tells which one works.
  private func confirm(reason: String) async throws -> (VoiceCompose.Step, String) {
    if AppMode.demo { return (.send, "demo") }
    let first = await FaceID.check(reason: reason)
    let step = VoiceCompose.next(after: first, canForeground: canForeground)
    guard step == .foreground, #available(iOS 26.0, *) else { return (step, "\(first)") }
    try await continueInForeground(IntentDialog("Open bosun to confirm with Face ID?"), alwaysConfirm: false)
    let second = await FaceID.check(reason: reason)
    return (VoiceCompose.next(after: second, canForeground: false), "\(first),foreground:\(second)")
  }

  private var canForeground: Bool {
    if #available(iOS 26.0, *) { return systemContext.currentMode.canContinueInForeground }
    return false
  }

  /// The Macs not forgotten, nil when iCloud did not answer in time. Demo mode: the demo's Macs that take compose.
  private static func macs() async -> [MacRecord]? {
    let now = Date()
    let forgotten = MacForget.loaded(ForgottenMacsStore.load(), now: now)
    if AppMode.demo {
      return MacForget.visible(DemoData.withCompose(DemoData.macs(now: now), now: now), forgotten: forgotten)
    }
    let fetched: [MacRecord]? = await withTimeout(macsTimeout) { try? await PhoneCloud.fetchMacs() }
    return fetched.map { MacForget.visible($0, forgotten: forgotten) }
  }

  /// The log's upload not waited for, so that Siri speaks at once (the outbox keeps what does not go now).
  private static func upload(_ events: [Outgoing]) {
    Task.detached { await Recorder.upload(events, source: Source.app) }
  }

  private static func event(_ result: String, _ detail: String) -> Outgoing {
    Recorder.event("compose-voice", "result=\(result) \(detail)", source: Source.app)
  }
}
