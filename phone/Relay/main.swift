// BosunRelay: the Mac side of bosun's iPhone app. A command line inside an app bundle (CloudKit
// needs the bundle's entitlements and provisioning profile).
//
//   BosunRelay.app/Contents/MacOS/BosunRelay run --bosun <path> [--state <dir>] [--deployment <name>]
//       [--label <job label>]
//   ... status --json [--state <dir>]
//
// run and status --json are the relay itself (Relay/RelayMain.swift). The rest are test commands, the
// stand-in's (Relay/StandInCommands.swift), and print JSON lines:
//
//   ... status
//   ... send --variant communication --title T --body B [--window W] [--category ASK_DECIDE_AUTH] [--zone asks]
//   ... watch [--since <ISO8601>] [--interval 5] [--timeout <sec>] [--all]
//   ... asks [--limit N]
//   ... subscribe --kind query|database|zone|silent|silentAsks|closes
//   ... send ... --variant communication --donation v1|me|group|email   (Siri Reply variants)
//   ... send ... --option "Retry in the client" --option "Retry in the queue" --option "Wait" [--recommend 2]
//   ... send ... --effect "Pushes 3 commits. Nothing is merged."   (what answering sets off, at most 300 characters)
//
// mac-report, command and serve-commands: the stand-in Mac (Relay/MacStandIn.swift).
//
// Every test command takes --deployment <name>: which bosun this Mac is (a work laptop, a
// personal Mac; several can share one iCloud account). Default: $BOSUN_DEPLOYMENT, else
// "default" (opt-in, so the working path's notifications stay as they were).
import CloudKit
import Foundation

setvbuf(stdout, nil, _IOLBF, 0)  // line-buffered: `watch` is read through pipes

let usage = """
  usage: BosunRelay <command> [options]
    run --bosun PATH [--state DIR] [--deployment NAME] [--label JOB_LABEL]
         (the relay's loop, which launchd keeps running; DIR: ~/Library/Application Support/BosunRelay)
    status --json [--state DIR]          (what the running relay last wrote, and whether it runs)

  Test commands (the stand-in), each with [--deployment NAME]:
    status                               (the container, environment and iCloud account)
    send --variant <active|timeSensitive|communication|passive|unknown> --title T --body B [--window W]
         [--category ASK_DECIDE|ASK_DECIDE_AUTH] [--zone asks|default] [--default-zone]
         [--donation v1|me|group|email] [--option LABEL ... (2-6, repeatable) [--recommend N]]
         [--effect TEXT]
         (--effect: what answering sets off, at most 300 characters (a new field: deploy the schema first,
          docs/design/phone-waiting.md))
         (--zone asks, the default since build 11: the database/zone subscription's plain-alert path;
          --zone default: the retired query subscription's, whose localization-key alert iOS shows raw;
          --variant unknown: as a newer Mac's variant reads, shown as active but never quietened by card mode;
          --donation: how a communication notification donates it, carried in meta, default v1;
          --option: a choice ask, labels of at most 40 characters; --recommend: the recommended one, 1-based;
          the category follows: ASK_CHOICE with a recommendation, ASK_CHOICE_NOREC without)
    watch [--since <ISO8601>] [--interval 5] [--timeout <sec>] [--all]
         (Answers for this deployment, or with none recorded; --all: every deployment's)
    asks [--limit N]                     (both zones, newest first)
    subscribe --kind database|zone|silent|silentAsks|closes|query (creates that subscription in this build's
         environment; Production refuses a new kind until a Development build has made it and the schema is deployed;
         silentAsks: the silent one scoped to the Asks zone;
         closes: a content-available push when a Mac's Closes record changes, to take closed requests off the card;
         query: retired, iOS ignores the NSE's changes to its localization-key alert;
         silent: a content-available push on Ask creation, for the Live Activity card)
    unsubscribe --kind query|database|zone|silent|silentAsks|closes   (deletes it; a missing one counts as deleted)
    mac-report [--scenario current|outdated|update|stopped|password|working] [--close <askId>,<askId>]
         (a stand-in Mac: saves this deployment's Mac record, overwriting it; with --close, its Closes record too,
          which needs the Closes record type deployed)
    command --action schedule|refresh|update|start|stop [--arg K=V ...]
         (saves a requested Command, to test without the phone)
    serve-commands --dry-run [--interval 5] [--timeout 600]
         (answers this deployment's requested commands with "would run: ..."; starts nothing)
  --deployment NAME   which bosun this is (default: $BOSUN_DEPLOYMENT, else "default"; for run, "default"
                      until bosun's report names the Mac)
  """

/// Options that take no value.
let flags: Set<String> = ["default-zone", "all", "dry-run", "json"]

func emit(_ object: [String: Any]) {
  guard
    let data = try? JSONSerialization.data(
      withJSONObject: object, options: [.sortedKeys, .withoutEscapingSlashes]),
    let text = String(data: data, encoding: .utf8)
  else { return }
  print(text)
}

func fail(_ message: String, code: Int32 = 1) -> Never {
  emit(["error": message])
  exit(code)
}

func usageError(_ message: String) -> Never {
  FileHandle.standardError.write(Data((message + "\n" + usage + "\n").utf8))
  exit(2)
}

/// Joins the values of the one repeatable option, `--option`, in its dictionary entry.
let repeatSeparator = "\u{1F}"

/// The arguments without LaunchServices' own (-psn_, -NS... and its value).
func withoutLaunchServices(_ argv: [String]) -> [String] {
  let args = argv.filter { !$0.hasPrefix("-psn_") }
  var cleaned: [String] = []
  var index = 0
  while index < args.count {
    if args[index].hasPrefix("-NS") {
      index += 2
      continue
    }
    cleaned.append(args[index])
    index += 1
  }
  return cleaned
}

/// `--key value` pairs (and `--flag`s) after the command; a bad one is a usage error. `--option` may repeat: its
/// values are joined by `repeatSeparator`. Not for `run`, which never exits on its arguments (RelayRunArguments).
func parse(_ cleaned: [String]) -> (String, [String: String])? {
  guard let cmd = cleaned.first else { return nil }
  var opts: [String: String] = [:]
  var rest = Array(cleaned.dropFirst())
  while !rest.isEmpty {
    let key = rest.removeFirst()
    guard key.hasPrefix("--") else { usageError("bad option: \(key)") }
    let name = String(key.dropFirst(2))
    if flags.contains(name) {
      opts[name] = "1"
      continue
    }
    guard !rest.isEmpty else { usageError("\(key) needs a value") }
    let value = rest.removeFirst()
    if name == "option" || name == "arg", let earlier = opts[name] {
      opts[name] = earlier + repeatSeparator + value
      continue
    }
    opts[name] = value
  }
  return (cmd, opts)
}

/// Opt-in: without --deployment or $BOSUN_DEPLOYMENT it is `default`, which adds nothing
/// to the notification (no subtitle, build 4's sender name).
func deployment(_ optionValues: [String: String]) -> String {
  if let explicit = optionValues["deployment"] { return Deployment.clean(explicit) }
  if let fromEnvironment = ProcessInfo.processInfo.environment["BOSUN_DEPLOYMENT"], !fromEnvironment.isEmpty {
    return Deployment.clean(fromEnvironment)
  }
  return Deployment.fallback
}

func database() -> CKDatabase {
  let id = BosunConfig.containerID
  guard !id.isEmpty else { fail("no BosunContainerID in Info.plist") }
  return CKContainer(identifier: id).privateCloudDatabase
}

let arguments = withoutLaunchServices(Array(CommandLine.arguments.dropFirst()))
// `run` is launchd's: it reads its arguments itself and never exits on one.
if arguments.first == "run" { await RelayMain.run(RelayRunArguments.parse(Array(arguments.dropFirst()))) }

guard let (command, options) = parse(arguments) else {
  // No arguments (double-clicked, or run from Xcode): there is no window in this spike.
  print(usage)
  exit(0)
}

switch command {
case "status" where options["json"] != nil: RelayMain.status(options)
case "status": await status(options)
case "send": await send(options)
case "watch": await watch(options)
case "asks": await asks(options)
case "subscribe": await subscribe(options)
case "unsubscribe": await unsubscribe(options)
case "mac-report": await macReport(options)
case "command": await requestCommand(options)
case "serve-commands": await serveCommands(options)
case "help", "--help", "-h": print(usage)
default: usageError("unknown command: \(command)")
}
exit(0)
