// The demo's launch arguments (with `-bosunDemo`, a DEBUG build's: `BosunConfig.demo`), which the screenshots and the
// UI tests start from. PhoneModel reads them only in demo mode.
import Foundation

enum DemoLaunch {
  /// `-bosunDemoProposal`: an orchestrator proposal joins the requests (`DemoData.proposal`).
  static var proposal: Bool { arguments.contains("-bosunDemoProposal") }

  /// `-bosunDemoCommand`: a long command joins the requests (`DemoData.command`).
  static var command: Bool { arguments.contains("-bosunDemoCommand") }

  /// `-bosunDemoNotice`: bosun's notice of an approval in the wrong window joins the requests (`DemoData.notice`).
  static var notice: Bool { arguments.contains("-bosunDemoNotice") }

  /// `-bosunDemoCompose`: three demo Macs take compose, Home lists the items the phone sent, and a compose waits for
  /// Lab (`DemoData.withCompose`, `DemoData.pendingCompose`), with the Needs-you card of the item that waits on you.
  static var compose: Bool { arguments.contains("-bosunDemoCompose") }

  /// `BOSUN_DEMO_MAC_NAME` in the environment: Home reports that name (`MacStatus.name`), as a Mac with a long computer
  /// name does. An environment variable, not an argument: the UI tests' launch escapes spaces in an argument's value.
  static var macName: String? { ProcessInfo.processInfo.environment["BOSUN_DEMO_MAC_NAME"] }

  /// `BOSUN_DEMO_WINDOW`: Home's first composed item is with that window, its reply read (a long window name in
  /// From you).
  static var windowName: String? { ProcessInfo.processInfo.environment["BOSUN_DEMO_WINDOW"] }

  /// `-bosunDemoStress`: the demo with the longest names bosun sends (`DemoData.stressed`), for the layout checks and
  /// the gallery (docs/design/phone-layout.md).
  static var stress: Bool { arguments.contains("-bosunDemoStress") }

  /// `-bosunDemoEmpty`: nothing at all: no requests, no Macs, no History (the empty screens).
  static var empty: Bool { arguments.contains("-bosunDemoEmpty") }

  /// `-bosunDemoMiss <askId>`: that request's Mac lists its answer as missed once it is answered
  /// (`DemoData.withMiss`).
  static var miss: String? { value(after: "-bosunDemoMiss") }

  /// `-bosunDemoUnsent [<askId>]`: the demo's answers stay in the outbox, as on a phone that cannot reach iCloud, so
  /// a request answered stays in Waiting, "Not sent yet" (`Outbox.unsentAnswers` reads the argument itself). With
  /// an ask id, that request is answered "approve" at launch, for the layout checks' screens.
  static var unsentAsk: String? { value(after: "-bosunDemoUnsent").flatMap { $0.hasPrefix("-") ? nil : $0 } }
  // `-bosunDemoSendFailure`: with `-bosunDemoUnsent`, the last save timed out, so the unsent requests say why
  // (`LastSendFailureStore.load` reads the argument itself, as it is compiled into the extensions too).

  /// `-bosunDemoDiagnostics`: Diagnostics' Send diagnostics pressed once the Status page shows (the demo sends
  /// nothing, so it ends failed, with share and copy offered).
  static var pressDiagnostics: Bool { arguments.contains("-bosunDemoDiagnostics") }

  /// `-bosunDemoAlert <ask id>`: that request's notification, once the app goes to the background (`DemoAlert`).
  static var alert: String? { value(after: "-bosunDemoAlert") }

  /// `-bosunUnfold`: Waiting starts with every request shown, not the first few and "Show N more".
  static var unfold: Bool { arguments.contains("-bosunUnfold") }

  /// `-bosunAppearance <system|light|dark>`: that Appearance chosen before the launch.
  static var appearance: Appearance? { value(after: "-bosunAppearance").map { Appearance(stored: $0) } }

  /// `-bosunDiagnosticsPage <name>`: Diagnostics opens on that page (its segment's title, such as `Card`).
  static var diagnosticsPage: String? { value(after: "-bosunDiagnosticsPage") }

  private static var arguments: [String] { ProcessInfo.processInfo.arguments }

  private static func value(after flag: String) -> String? {
    guard let index = arguments.firstIndex(of: flag), index + 1 < arguments.count else { return nil }
    return arguments[index + 1]
  }
}
