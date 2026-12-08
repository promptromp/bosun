// Compose by voice (docs/phone-app.md, "Compose by voice"): "Tell bosun", Siri asks what bosun should do, then Face ID,
// then the words go as the compose sheet's Send sends them. What the shortcut decides, pure: which Mac, what it
// refuses, what Face ID's outcome leads to, and what Siri says.
import Foundation

/// What Face ID answered. Kept apart from the words, so that the shortcut can tell "it could not ask here" (and ask
/// again from the app) from a no.
enum FaceIDOutcome: Equatable, Sendable {
  case confirmed
  /// The owner cancelled.
  case cancelled
  /// The system or the app ended the request (another app came forward, the phone locked).
  case interrupted
  /// Face ID could not show from where it was asked (LAError.notInteractive): not a no.
  case cannotAskHere
  /// No Face ID, Touch ID or passcode set on this phone.
  case unavailable
  /// Asked, and not the owner.
  case refused

  /// The compose sheet's and the other sends' line under the button: nil when confirmed, empty when the owner or the
  /// system cancelled (nothing to say), else why it was not sent.
  var sheetLine: String? {
    switch self {
    case .confirmed: nil
    case .cancelled, .interrupted: ""
    case .unavailable: "This phone can't ask for Face ID or a passcode, so it won't send the command."
    case .cannotAskHere, .refused: "Face ID didn't confirm it."
    }
  }
}

enum VoiceCompose {
  /// What the shortcut does with the words and the Macs it read: send the command to the Mac named, or say why not.
  enum Plan: Sendable {
    case send(Command, mac: String)
    case refuse(String)
  }

  /// After Face ID: send, ask again with the app in front, or stop with what Siri says.
  enum Step: Equatable, Sendable {
    case send
    case foreground
    case stop(String)
  }

  static let cloudDown = "Not sent: iCloud didn't answer, so I couldn't find your Mac. Try again in a moment."
  static let noMacs = "Not sent: no Mac has reported to this phone yet."
  static let noCompose = "Not sent: none of your Macs takes new work from the phone. Update bosun on the Mac."
  static let cancelled = "Not sent."
  static let openTheApp = "Not sent: Face ID couldn't ask from here. Open bosun and send it from compose."

  /// The words checked first (bosun's rules, as the sheet's), then the Mac: the one that reported last of those that
  /// take compose (the sheet's To). `macs` is nil when iCloud did not answer, and holds only the Macs not forgotten.
  static func plan(text: String, macs: [MacRecord]?, now: Date = Date()) -> Plan {
    if let problem = ComposeRules.textProblem(text) { return .refuse("Not sent: \(problem).") }
    guard let macs else { return .refuse(cloudDown) }
    guard let mac = FromYou.targets(macs).first else { return .refuse(macs.isEmpty ? noMacs : noCompose) }
    let command = Command.draft(deployment: mac.deployment, action: .compose, args: ["text": text], now: now)
    if let problem = CommandText.problem(command) { return .refuse("Not sent: \(problem).") }
    return .send(command, mac: MacTitle.text(deployment: mac.deployment, macs: macs))
  }

  /// What Face ID's outcome leads to. Nothing is sent without `confirmed` in this run. A request Face ID could not
  /// show, or one the system ended, is asked once more with the app in front when Siri can bring it there
  /// (`canForeground`, false once it has); else Siri says to send it from the app.
  static func next(after outcome: FaceIDOutcome, canForeground: Bool) -> Step {
    switch outcome {
    case .confirmed: .send
    case .cancelled: .stop(cancelled)
    case .cannotAskHere, .interrupted: canForeground ? .foreground : .stop(openTheApp)
    case .unavailable: .stop("Not sent: this phone can't ask for Face ID or a passcode.")
    case .refused: .stop("Not sent: Face ID didn't confirm it.")
    }
  }

  /// What Siri says after the send: the toast's words ("Sent to Home. bosun files it as a task."), or that it is on
  /// its way when the upload had not answered in time (the phone keeps it and From you shows it).
  static func said(_ toast: ComposeToast?, mac: String) -> String {
    guard let toast else { return "Sending to \(mac). From you in bosun shows when it lands." }
    return "\(toast.title). \(toast.detail)."
  }
}

/// The line after a send, the toast in the app and Siri's answer: "Sent to Home", "bosun files it as a task".
struct ComposeToast: Equatable, Identifiable, Sendable {
  let mac: String
  let reply: Bool
  /// Not in iCloud yet: it goes when the network is back.
  let waiting: Bool
  let id = UUID()

  var title: String { waiting ? "Saved on this phone" : "Sent to \(mac)" }
  var detail: String {
    if waiting { return "It goes to \(mac) when the network is back" }
    return reply ? "bosun adds it to the thread" : "bosun files it as a task"
  }
}
