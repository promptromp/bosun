# The phone relay, the phone's side: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The stand-in Mac becomes the relay. It is a signed helper that sends a waiting window's prompt to the phone,
brings the phone's answer back through `bosun phone answer`, and runs the phone's commands, `message` included. The
phone requires unlocking before an answer, shows Claude Code's own dialogs without buttons, and can send a window a
message.

**Architecture:**

- **The pure core.** What the relay decides goes in the shared codec (`phone/Shared/Codec`), tested by `swift test`:
  - the contract's types, and how its asks become `Ask` records;
  - the relay's persisted state, and what is due when;
  - which Answer wins and what it becomes;
  - backoff and throttles;
  - `RelayEngine`, which runs one pass over three protocols (`RecordStore`, `BosunRunner`, `RelayClock`).
- **The macOS pieces.** The process runner is in the codec under `#if os(macOS)`, so the iPhone targets compile it
  away. It is tested against a fake `bosun` script.
- **`phone/Relay`** holds only what touches the system: the CloudKit store, the run loop and its notifications, the
  lock and `main.swift`.
- **This plan builds only the phone's side.** bosun's side (`bosun phone report|answer|relay`, the launchd job, the
  signals and the answer keys) is the `bosun` window's. This plan meets it at a hand-written sample of the contract.
  `tools/contract_samples.py` replaces that sample once bosun prints it.

**Tech Stack:** Swift 6 (strict concurrency), SwiftUI, CloudKit, Foundation `Process`, XCTest, xcodegen.

**Spec:** [`docs/design/phone-relay.md`](../design/phone-relay.md). The app's own design:
[`docs/design/phone.md`](../design/phone.md).

## Global Constraints

- **Language and limits:**
  - Swift 6 language mode; floors iOS 18 and macOS 15; no new package dependencies.
  - SwiftLint (`app/.swiftlint.yml`, inherited): cyclomatic complexity 10, function body 60 lines, type body 300,
    file 400. No `force_unwrapping`, `force_try`, `force_cast` or `print` in Sources (the relay writes its JSON
    lines with `FileHandle.standardOutput`, as the stand-in's `emit` does). `swift format lint --strict`.
  - When a limit trips, split the function or the file; never raise a limit.
- **Commits:** the commit hooks run (never `--no-verify`, never `SKIP=`), and each commit ends with the committing
  model's `Co-Authored-By:` line.
- **Data:** fictional data only (the acme invoice-exporter world). No real names, ids, emails, Team IDs, bundle ids
  or tokens anywhere, including tests, fixtures and commit messages.
- **What workers never do:**
  - sign, archive, export or upload;
  - load a launchd job;
  - touch the CloudKit Console, accounts or iCloud;
  - run `bosun` against the real home folder.

  The signed build and the run on the owner's Mac are the controller's.

- **Unchanged formats:**
  - the relay's bundle id stays the stand-in's (`$(BUNDLE_PREFIX).probe`);
  - `AskMeta`'s packed format is unchanged;
  - `MacStatus.currentVersion` stays 1;
  - no schema change, so nothing has to be deployed.
- **The contract:** `bosun phone report --json` carries `"contract": 1`, and its fields only grow. The relay ignores
  fields it doesn't know, and keeps the fields of `mac.status` it doesn't know when it saves the Mac record.
- **`bosun phone answer` exit codes:** 0 typed; 1 typed nothing; 3 the ask is gone or changed; 4 refused. Anything
  else, a crash or a timeout is "unknown".
- **Cadence:**

  | What | When |
  |---|---|
  | The report | when a `watch` folder changes; every 10 s while an ask is held; every 30 s otherwise |
  | The Mac record | when `mac` changes, no more than once every 2 s; at least every 300 s |
  | Answers | every 5 s, only while an ask is open |
  | Commands | every 10 s |
  | Housekeeping | once a day |

  The timer's leeway is 0.5 s. A gap longer than twice an interval, or a wake, makes everything due at once.

- **Failures:**
  - a throttle error pauses every request until its retry-after;
  - network errors back off 5, 10, 20, 40, then 60 s;
  - the relay never exits on purpose, and never in its first 10 s.
- **Records:**
  - the closed list keeps an id for 24 h;
  - housekeeping deletes in batches of at most 200, records older than 7 days: Answer and Event by `at`, finished
    Commands (done, failed, expired) by `requestedAt`;
  - housekeeping never deletes an `Ask`.
- **Answers:**
  - the earliest Answer by iCloud's creation date wins;
  - after exit 0, 3 or 4 the ask is done;
  - after exit 1 a later Answer may try again;
  - an unknown result is done and never retried.

  The relay records "answering <ask id>" in its state file before it runs bosun.

- **`message`:**
  - it runs `["bosun", "send", "--no-item", <window>, "-"]`, with the text on standard input;
  - the text is at most 2,000 characters, not empty, and doesn't start with `/` after leading white space;
  - its only arguments are `window` and `text`.
- **`update`** is started detached, in its own session, and its result is `update started`.
- **Tests make no timing assumptions.** Times come from `RelayClock` fakes and fixed `Date`s; process tests wait on
  the fake's log file or exit, with timeouts only as failsafes.
- **Commands and how long they take:**
  - `(cd phone && swift test --filter <Suite>)`: seconds; the whole `swift test`: under a minute;
  - `phone/build.sh ci`: a few minutes from cold;
  - `phone/build.sh mac`: about a minute.

  Check at about twice that before waiting longer.

## Review Focus

1. **A bosun without `bosun phone`** (an older version, or after `update --back`): the report exits 2 or 127. The
   relay reports `bosunTooOld`, keeps polling commands so Start works, and closes no ask. Test: Task 8,
   `testOldBosunKeepsCommandsAndClosesNothing`.
2. **A report that fails or doesn't parse** (a crash, JSON cut off, `contract` 2 with new fields): a failure changes
   nothing, so no open ask is closed. A higher contract with unknown fields is read for the fields it knows. Test:
   Task 3, `testUnknownFieldsAndHigherContractAreRead`; Task 8, `testFailedReportClosesNothing`.
3. **No iCloud account at start, or signed out later:** the state is `noAccount`, polling keeps going with backoff,
   and nothing exits. Test: Task 8, `testNoAccountIsAStateNotAnExit`.
4. **An Answer for an ask that is already closed or done** (a second device, a late outbox upload): ignored, and
   recorded as handled so it isn't looked at again. Test: Task 5, `testAnswerForClosedAskIsHandledNotRun`.
5. **The relay dies while `bosun phone answer` runs:** the state file already says "answering", so after the restart
   that ask is done and never answered again. Test: Task 8, `testStateIsWrittenBeforeAnswering`.

---

### Task 1: The stand-in becomes the relay (a rename)

**Files:**

- Move: `phone/Probe/` to `phone/Relay/`, with `BosunProbe.entitlements` becoming `BosunRelay.entitlements`
- Modify: `phone/project.yml`. The target and scheme `BosunProbe` become `BosunRelay`, with `PRODUCT_NAME:
  BosunRelay`, `INFOPLIST_FILE: Relay/Info.plist`, `CODE_SIGN_ENTITLEMENTS: Relay/BosunRelay.entitlements` and
  `PRODUCT_BUNDLE_IDENTIFIER: "$(RELAY_BUNDLE_ID)"`.
- Modify: `phone/Config/Base.xcconfig`. `PROBE_BUNDLE_ID` becomes `RELAY_BUNDLE_ID`, with the value unchanged
  (`$(BUNDLE_PREFIX).probe`). Its comment's "Mac probe" becomes "relay".
- Modify: `phone/build.sh`. `mac` builds `BosunRelay` (`Debug/BosunRelay.app`). The header names "the relay (the
  stand-in Mac until bosun's side exists)".
- Modify: `phone/.swiftlint.yml` (`Probe` becomes `Relay`), and `tools/phone_identity.py` and its test, if either
  names the variable.
- Modify: `phone/Relay/main.swift`'s header comment and `usage` (`BosunProbe` becomes `BosunRelay`). The commands are
  unchanged in this task.

- [ ] **Step 1:** Make the move with `git mv` and the edits above. Then `git grep -n -i "BosunProbe\|PROBE_BUNDLE_ID\|phone/Probe"` should list only docs, which Task 14 updates.
- [ ] **Step 2:** Run `phone/build.sh ci` (both unsigned builds) and `(cd phone && swift test)`. Both should pass.
- [ ] **Step 3:** Commit `phone: the stand-in Mac becomes the relay (BosunRelay), a rename`.

### Task 2: `phone/build.sh relay`, a Developer ID export that works

The automatic export fails: the App Store Connect key can't use Apple's cloud-managed Developer ID certificate. What
works is a manual export with the local Developer ID Application certificate and a named profile.

**Files:**

- Modify: `tools/phone_identity.py`. `export_options_text(p, "developer-id", profile=<name>)` writes `signingStyle`
  `manual`, `signingCertificate` `Developer ID Application`, and `provisioningProfiles` `{<relay bundle id>:
  <name>}`, beside `method` and `teamID`. The CLI is `export-options --method developer-id --profile <name>`, and
  `--profile` is required for that method only. `app-store-connect` is unchanged.
- Modify: `phone/build.sh`:
  - `probe-signed` becomes `relay`, exporting to `.build/export-relay/BosunRelay.app`;
  - it reads the profile's name from `BOSUN_RELAY_PROFILE`, and without it exits 2 naming the variable, never a
    value;
  - the archive step is unchanged;
  - the export passes `--profile`, with no `-allowProvisioningUpdates`;
  - update the `# Usage:` header and the usage line.
- Test: `tests/unit/test_phone_identity.py`.

- [ ] **Step 1: The failing tests.**
  - `test_developer_id_export_is_manual_with_the_named_profile`: the plist's `signingStyle == "manual"`,
    `signingCertificate == "Developer ID Application"`, and `provisioningProfiles == {"<prefix>.probe": "a
    profile"}`, from a fictional publisher;
  - `test_developer_id_needs_a_profile`: the CLI without `--profile` exits 2;
  - `test_app_store_connect_is_unchanged`.
- [ ] **Step 2:** `uv run pytest tests/unit/test_phone_identity.py -q` should fail.
- [ ] **Step 3:** Implement the two edits above.
- [ ] **Step 4:** The tests pass, and `bash -n phone/build.sh` and shellcheck pass. (The signed run itself is the
  controller's.)
- [ ] **Step 5:** Commit `phone: build.sh relay exports Developer ID by hand, with a named profile`.

### Task 3: The contract: `bosun phone report --json` and its asks as records

**Files:**

- Create: `phone/Shared/Codec/RelayReport.swift`
- Create: `phone/Tests/CodecTests/Fixtures/phone-report.json`, the hand-written sample: contract 1, a Mac named
  `acme-laptop`, three asks (a `permission` with `yes` "Yes" and `no` "No", an unheld `question` with three options
  and a recommendation, and a held `dialog`), and one `watch` folder.
- Modify: `phone/Shared/Codec/Records.swift`. `AskCategory.atMac = "ASK_AT_MAC"` joins `all`.
- Modify: `phone/Package.swift`. The test target gains `resources: [.copy("Fixtures")]`, unless it already has
  resources.
- Test: `phone/Tests/CodecTests/RelayReportTests.swift`

**Interfaces (produced):**

```swift
struct RelayReport: Decodable, Sendable {      // unknown keys ignored
  var contract: Int
  var mac: ReportMac
  var asks: [ReportAsk]
  var watch: [String]
  static func decode(_ data: Data) throws -> RelayReport
}
struct ReportMac: Sendable { var name: String; var status: Data }   // status: the raw JSON object's bytes
struct ReportAsk: Decodable, Equatable, Sendable {
  enum Kind: String, Decodable, Sendable { case permission, question, dialog }
  var id, window, title, body, effect, category: String
  var kind: Kind          // an unknown kind decodes as .dialog
  var options: [String]; var yes: String?; var no: String?
  var recommended: Int?; var takesText: Bool; var variant: Variant
  var since: Date; var held: Bool
  func record(deployment: String) -> Ask   // askId = id, sentAt = since, category as given (.dialog forces ASK_AT_MAC)
}
enum MacStatusPatch { static func withClosed(_ status: Data, closed: [String]) throws -> Data }
```

- [ ] **Step 1: The failing tests.**
  - `testSampleDecodes`: three asks, `watch.count == 1`, `mac.name == "acme-laptop"`.
  - `testUnknownFieldsAndHigherContractAreRead`: the sample with `"contract": 2` and an extra field on the top, on
    `mac` and on an ask decodes.
  - `testUnknownKindIsADialog`.
  - `testDialogRecordHasNoButtons`: its `category == AskCategory.atMac` and `options == []`, even if the input had
    options.
  - `testPermissionRecord`: `category == "ASK_DECIDE_AUTH"`, `variant == .timeSensitive`, `askId == id`, `sentAt ==
    since`.
  - `testQuestionRecordKeepsOptionsAndRecommendation`.
  - `testEffectIsCleaned`: over 300 characters is cut, through `Effect.clean`.
  - `testWithClosedKeepsUnknownFields`: `{"version":1,"future":{"x":1}}` patched with `["a"]` still has `future`, and
    `closed == ["a"]`.
- [ ] **Step 2:** `(cd phone && swift test --filter RelayReportTests)` should fail.
- [ ] **Step 3:** Implement. `status` is read with `JSONSerialization` and kept as an object. `since` is ISO 8601,
  through the codec's `ISO`.
- [ ] **Step 4:** The tests pass, as does the whole `swift test`. `ASK_AT_MAC` in `all` must break no existing test;
  update any test that lists `all`.
- [ ] **Step 5:** Commit `phone: the relay's contract with bosun, its sample, and ASK_AT_MAC`.

### Task 4: The relay's state, and what to send

**Files:**

- Create: `phone/Shared/Codec/RelayState.swift`, `phone/Shared/Codec/RelayAsks.swift`
- Test: `phone/Tests/CodecTests/RelayAsksTests.swift`

**Interfaces (produced):**

```swift
struct RelayState: Codable, Equatable, Sendable {
  var sent: [String: Date] = [:]          // ask id -> when saved
  var closed: [String: Date] = [:]        // ask id -> when closed, kept 24 h
  var handledAnswers: Set<String> = []    // Answer record names
  var answered: [String: AnswerOutcome] = [:]   // ask id -> outcome
  var macDigest: String? ; var macSavedAt: Date?
  var sweptAt: Date?
  var deployment: String?                 // the last report's mac.name, for commands while the report fails
  static let closedKept: TimeInterval = 86_400
}
enum AnswerOutcome: String, Codable, Sendable { case answering, typed, nothingTyped, gone, refused, unknown }
enum RelayAsks {
  /// Unheld asks not yet sent, in the report's order.
  static func toSend(_ report: RelayReport, _ state: RelayState) -> [ReportAsk]
  /// Sent asks missing from a report that succeeded join `closed`; entries older than 24 h leave.
  static func closing(_ report: RelayReport, _ state: inout RelayState, now: Date)
  /// The ids for MacStatus.closed, oldest first.
  static func closedIds(_ state: RelayState) -> [String]
  /// True when the Mac record is due: a new digest and >= 2 s since the last save, or >= 300 s since it.
  static func macDue(digest: String, _ state: RelayState, now: Date) -> Bool
}
```

- [ ] **Step 1: The failing tests.**
  - `testHeldAskIsNotSent`.
  - `testSentAskIsNotSentAgain`.
  - `testMissingAskIsClosed`.
  - `testClosedEntryLeavesAfter24Hours`: it is there at 23 h 59 m and gone at 24 h 0 m 1 s.
  - `testAskNeverSentIsNotClosed`.
  - `testMacDueOnChangeButNotTwiceIn2Seconds`: due at +2.0 s, not at +1.9 s.
  - `testMacDueEvery300Seconds`.
  - `testStateRoundTrips`, through `JSONEncoder` and `JSONDecoder` with ISO dates.
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** The tests pass.
- [ ] **Step 5:** Commit `phone: the relay's state and which asks it sends and closes`.

### Task 5: Which Answer wins, and what it becomes

**Files:**

- Create: `phone/Shared/Codec/RelayAnswers.swift`
- Test: `phone/Tests/CodecTests/RelayAnswersTests.swift`

**Interfaces (produced):**

```swift
struct SeenAnswer: Equatable, Sendable { var recordName: String; var answer: Answer; var createdAt: Date }
enum AnswerArgs: Equatable, Sendable { case choice(String), text(String) }
struct AnswerJob: Equatable, Sendable { var askId: String; var recordName: String; var args: AnswerArgs }
enum RelayAnswers {
  /// One job per open ask: its earliest unhandled Answer by createdAt, skipping asks whose outcome is done.
  /// Every other Answer seen for a done or closed ask is returned in `handled`.
  static func jobs(_ seen: [SeenAnswer], open: [ReportAsk], _ state: RelayState)
    -> (jobs: [AnswerJob], handled: [String])
  /// "approve" -> ask.yes, "deny" -> ask.no; a match by ChoiceMatch against options -> .choice; else .text.
  static func args(_ answer: Answer, for ask: ReportAsk) -> AnswerArgs
  /// The outcome for a `bosun phone answer` exit code (nil = unknown, a timeout or a crash).
  static func outcome(exit: Int32?) -> AnswerOutcome
  /// True for typed, gone, refused, unknown and answering; false for nothingTyped.
  static func isDone(_ outcome: AnswerOutcome) -> Bool
}
```

- [ ] **Step 1: The failing tests.**
  - `testEarliestByCreationWins`: two Answers to one ask, the later one first in the list; the job is the earlier.
  - `testApproveMapsToYesLabel` and `testDenyMapsToNoLabel`.
  - `testSpokenChoiceMatchesOption`: "the second one", or the label's text, gives `.choice` with the label.
  - `testFreeTextIsText`.
  - `testAnswerForClosedAskIsHandledNotRun`.
  - `testExitCodes`: 0 is typed, 1 nothingTyped, 3 gone, 4 refused, 2 or nil unknown.
  - `testNothingTypedAllowsALaterAnswer`.
  - `testAnsweringIsDone`: so a restart never answers twice.
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3:** Implement, using the existing `ChoiceMatch`.
- [ ] **Step 4:** The tests pass.
- [ ] **Step 5:** Commit `phone: which phone answer wins and what the relay passes to bosun`.

### Task 6: When work is due: cadence, wake, throttles and backoff

**Files:**

- Create: `phone/Shared/Codec/RelaySchedule.swift`
- Test: `phone/Tests/CodecTests/RelayScheduleTests.swift`

**Interfaces (produced):**

```swift
enum RelayWork: CaseIterable, Sendable { case report, answers, commands, sweep }
struct RelaySchedule: Equatable, Sendable {
  var last: [RelayWork: Date] = [:]
  var pausedUntil: Date?            // a throttle's retry-after
  var failures = 0                  // network failures in a row
  var lastTick: Date?
  static let leeway: TimeInterval = 0.5
  /// What is due now. Nothing while paused. Everything when the gap since lastTick exceeds twice the shortest interval.
  func due(now: Date, openAsks: Bool, heldAsks: Bool, watchFired: Bool) -> Set<RelayWork>
  mutating func ran(_ work: RelayWork, at: Date)
  mutating func throttled(retryAfter: TimeInterval, now: Date)
  mutating func networkFailed()                         // backoff 5, 10, 20, 40, 60, 60...
  mutating func succeeded()
  var backoff: TimeInterval { get }                     // 0 after a success
  mutating func woke()                                  // everything due on the next tick
}
```

- [ ] **Step 1: The failing tests.**
  - `testReportEvery30SecondsOr10WhileHeld`.
  - `testReportOnWatch`.
  - `testAnswersOnlyWhileOpen`: every 5 s while open, never otherwise.
  - `testCommandsEvery10Seconds`.
  - `testSweepDaily`.
  - `testPausedUntilRetryAfter`: nothing is due before it, and things are due after.
  - `testBackoffDoublesTo60`.
  - `testGapOverTwiceTheIntervalMakesEverythingDue`.
  - `testWokeMakesEverythingDue`.
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** The tests pass.
- [ ] **Step 5:** Commit `phone: the relay's cadence, wake, throttles and backoff`.

### Task 7: The `message` command

**Files:**

- Modify: `phone/Shared/Codec/Commands.swift`:
  - `CommandAction` gains `message`;
  - `CommandTable.argv` gives `["bosun", "send", "--no-item", window, "-"]`;
  - a new `static func input(_ command: Command) -> String?` gives the text for `message`, and nil for every other
    action;
  - `static let messageLimit = 2000`.
- Modify: `phone/Shared/Codec/MacControls.swift` (`CommandText`): the sentence `Send “<window>” on <mac> your
  message.`, and the runs line, which shows `bosun send --no-item <window> -`, then the text quoted on its own line.
- Test: `phone/Tests/CodecTests/CommandsTests.swift` (or the existing commands test file)

- [ ] **Step 1: The failing tests.**
  - `testMessageArgv`.
  - `testMessageInputIsTheText`.
  - `testMessageRefusesMissingWindowOrText`.
  - `testMessageRefusesExtraArgs`.
  - `testMessageRefusesOver2000`: 2000 characters is accepted, 2001 refused, counted as `Character`s.
  - `testMessageRefusesSlashCommand`: `"/model x"` and `"  /effort"` are refused, and `"a/b"` is accepted.
  - `testMessageKeepsNewlinesAndUnicode`.
  - `testOtherActionsHaveNoInput`.
  - `testMessageSentence`.
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3:** Implement. The refusal texts name the problem: `message needs window and text`, `the message is
  over 2000 characters`, `a message can't start with /`.
- [ ] **Step 4:** The tests pass, and so does the whole suite.
- [ ] **Step 5:** Commit `phone: a message command, sent through bosun send`.

### Task 8: `RelayEngine`, one pass over protocols

**Files:**

- Create: `phone/Shared/Codec/RelayEngine.swift` and `phone/Shared/Codec/RelayPorts.swift`
- Test: `phone/Tests/CodecTests/RelayEngineTests.swift`, with fakes in `phone/Tests/CodecTests/RelayFakes.swift`

**Interfaces:** it consumes `RelayReport` and `MacStatusPatch` (Task 3), `RelayState` and `RelayAsks` (Task 4),
`RelayAnswers` (Task 5), `RelaySchedule` (Task 6), and `CommandTable.input` (Task 7). It produces:

```swift
enum StoreError: Error, Equatable, Sendable {
  case throttled(retryAfter: TimeInterval), network, noAccount, exists, changed, other(String)
}
protocol RecordStore: Sendable {
  func saveNewAsk(_ ask: Ask) async throws(StoreError)                 // .exists when already there
  func saveMac(deployment: String, status: Data, at: Date) async throws(StoreError)
  func answers(askIds: [String]) async throws(StoreError) -> [SeenAnswer]
  func requestedCommands(deployment: String) async throws(StoreError) -> [(Command, createdAt: Date)]
  func claim(_ command: Command) async throws(StoreError) -> Bool      // false: another took it
  func finish(_ command: Command) async throws(StoreError)
  func saveEvent(_ event: Event) async throws(StoreError)
  func sweep(olderThan: Date, limit: Int) async throws(StoreError) -> Int   // never Asks
}
struct RunResult: Equatable, Sendable { var exit: Int32?; var stdout: Data; var lastErrorLine: String }  // exit nil: timeout
protocol BosunRunner: Sendable {
  func run(_ args: [String], input: String?, timeout: TimeInterval) async -> RunResult   // args without "bosun"
  func startDetached(_ args: [String]) -> Bool
}
protocol RelayClock: Sendable { func now() -> Date }
protocol StateStore: Sendable { func load() -> RelayState; func save(_ state: RelayState) throws }
enum RelayHealth: String, Codable, Sendable { case ok, noAccount, offline, throttled, bosunTooOld, reportFailed }
actor RelayEngine {
  init(store: RecordStore, bosun: BosunRunner, clock: RelayClock, states: StateStore, deploymentFallback: String)
  func tick(watchFired: Bool) async          // runs whatever RelaySchedule says is due
  func woke()
  var health: RelayHealth { get }
  var snapshot: RelayStatus { get }
}
struct RelayStatus: Codable, Equatable, Sendable {    // what status --json prints, beside "running"
  var health: RelayHealth; var lastGoodPoll: Date?; var lastError: String?
  var pausedUntil: Date?; var openAsks: Int; var build: String
}
```

**The behaviour this task's tests pin:**

- **The report** runs `["phone", "report", "--json"]` with a 30 s timeout.
  - Exit 2 or 127 is `bosunTooOld`.
  - Any other failure, or JSON that won't parse, is `reportFailed`.
  - Either way the state is unchanged.
- **Asks:** new asks are saved through `saveNewAsk`, where `.exists` counts as sent. Then come closing and the Mac
  record, with `closed` patched in.
- **Answers:** a job's state is written as `answering` before `["phone", "answer", id, "--choice", label]`, or
  `["phone", "answer", id, "--text", "-"]` with the text as input, runs with a 60 s timeout. Then comes its outcome,
  then an `Event` (`relay-answer`, detail `<askId> <outcome>`).
- **The deployment** is the report's `mac.name`, kept in `RelayState.deployment`. Before the first good report, it
  is `deploymentFallback`.
- **Commands** go through `CommandRules.decide` with the record's `createdAt`, then the claim.
  - `update` goes through `startDetached`, with the result `update started`.
  - `message` passes `CommandTable.input` as the input.
  - Other commands run with a 120 s timeout. The result is `done`, `ok` for exit 0, otherwise `failed` with the last
    error line.
  - argv's leading `bosun` is dropped.
- **The sweep** runs with the cutoff `now - 7 days` and the limit 200.
- **Store errors:**
  - `.throttled` pauses the schedule;
  - `.network` backs off;
  - `.noAccount` sets `noAccount`, and the next success sets `ok`.

- [ ] **Step 1: The failing tests,** with the fakes; `FakeBosun` replies from the sample fixture and records each
  call.
  - `testNewAsksAreSavedOnce`.
  - `testExistsCountsAsSent`.
  - `testFailedReportClosesNothing`.
  - `testOldBosunKeepsCommandsAndClosesNothing`.
  - `testStateIsWrittenBeforeAnswering`: `FakeStates` records the saved states, and the one before the run holds
    `answering`.
  - `testAnswerChoiceAndTextArgs`.
  - `testUnknownResultIsNeverRetried`.
  - `testMessageCommandPassesInput`.
  - `testUpdateStartsDetached`.
  - `testExpiredCommandNeverRuns`.
  - `testClaimLostSkips`.
  - `testThrottlePausesEverything`.
  - `testNoAccountIsAStateNotAnExit`.
  - `testSweepCutoffAndLimit`.
  - `testMacRecordCarriesClosed`.
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3:** Implement. Keep `tick` a dispatcher over small functions, one per `RelayWork`, so each stays under
  the limits.
- [ ] **Step 4:** The tests pass, and so does the whole suite.
- [ ] **Step 5:** Commit `phone: RelayEngine, the relay's pass over its store, bosun and clock`.

### Task 9: The process runner and the fake `bosun`

**Files:**

- Create: `phone/Shared/Codec/ProcessBosunRunner.swift`, entirely under `#if os(macOS)`. It implements `BosunRunner`:
  - `init(bosun: URL, environment: [String: String])`;
  - `run` starts `Process` with the input written to a pipe and closed, and stdout and stderr captured;
  - it starts the child in its own process group, and on timeout sends that group SIGTERM, then SIGKILL after 5 s;
  - `startDetached` uses `posix_spawn` with `POSIX_SPAWN_SETSID`, standard input, output and error to `/dev/null`,
    and doesn't wait.
- Create: `phone/Tests/CodecTests/Fixtures/fake-bosun`, an executable sh script:
  - for `phone report --json` it prints `$FAKE_BOSUN_REPORT`, or the sample;
  - otherwise it appends its arguments and its standard input to `$FAKE_BOSUN_LOG`;
  - it exits `$FAKE_BOSUN_EXIT` (default 0);
  - with `FAKE_BOSUN_SLEEP` it sleeps first.
- Test: `phone/Tests/CodecTests/ProcessBosunRunnerTests.swift` (macOS only)

- [ ] **Step 1: The failing tests.**
  - `testRunPassesArgsAndInput`: the log holds the arguments and the text.
  - `testExitCodeAndLastErrorLine`.
  - `testTimeoutKillsTheGroupAndReturnsNil`: `FAKE_BOSUN_SLEEP=30` with a 1 s timeout returns `exit == nil`, and no
    `sleep` process of the fake is left. Check it by the pid the fake writes to the log, never by a pattern.
  - `testDetachedSurvivesAndRuns`: it waits for the fake's log line (a failsafe timeout of 10 s), and the run
    returned before that line was written.
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** The tests pass. The iOS targets still build (`phone/build.sh ci`).
- [ ] **Step 5:** Commit `phone: the relay's process runner, with a fake bosun`.

### Task 10: The CloudKit store

**Files:**

- Create: `phone/Relay/CloudStore.swift`. It implements `RecordStore` over the private database, reusing the stand-in's
  helpers and `RecordCodec`:
  - **`saveNewAsk`:** `CKModifyRecordsOperation` with `savePolicy = .ifServerRecordUnchanged` on a new record in
    `AsksZone`. `serverRecordChanged` is `.exists`. It runs `AsksZone.ensure` once.
  - **`saveMac`:** `mac-<deployment>` with `.allKeys`.
  - **`answers`:** `askId IN %@`, in batches of 100 ids.
  - **`requestedCommands`:** as the stand-in's query, returning each record's `creationDate`.
  - **`claim` and `finish`:** the stand-in's `saveIfUnchanged`, where `false` means changed.
  - **`sweep`:**
    - Answer and Event with `at < cutoff`;
    - Commands with `state IN {done, failed, expired}`, sorted by `requestedAt` ascending, deleting those with
      `requestedAt < cutoff` until `limit`;
    - one `CKModifyRecordsOperation` delete per batch.
  - **Every operation** sets `qualityOfService` (`.userInitiated` for answers and claims, `.utility` for the rest)
    and a 30 s `timeoutIntervalForRequest`.
  - **`CKError` mapping:** `requestRateLimited` and `serviceUnavailable` become `.throttled(retryAfterSeconds ??
    30)`; `zoneBusy` becomes `.throttled(30)`; `networkUnavailable` and `networkFailure` become `.network`;
    `notAuthenticated` becomes `.noAccount`. Anything else is `.other`.
- Modify: `phone/Relay/MacStandIn.swift`, so that the stand-in's test commands reuse the same helpers. Leave none
  defined twice.
- Test: `phone/Tests/CodecTests/CloudErrorTests.swift`. The mapping itself is in the codec (`StoreError.from(code:
  Int, retryAfter: Double?)`, taking `CKError.Code`'s raw values) so that it can be unit tested.

- [ ] **Step 1: The failing tests** for `StoreError.from`: each code above, plus a retry-after that is missing.
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3:** Implement the mapping and `CloudStore`.
- [ ] **Step 4:** The tests pass, and `phone/build.sh mac` builds.
- [ ] **Step 5:** Commit `phone: the relay's CloudKit store`.

### Task 11: The relay's `run` and `status`

> Built with a kernel `flock` on `relay.flock` and a `misconfigured` health instead of an exit (rulings 17 and 18
> in the build); see [the design note](../design/phone-relay.md#the-relay-phonerelay-grown-from-phoneprobe).

**Files:**

- Create: `phone/Relay/RelayMain.swift`.
  - **`run --bosun <path> [--state <dir>] [--deployment <name>]`.** The state folder defaults to
    `~/Library/Application Support/BosunRelay`. It:
    - takes the lock (below);
    - starts `NSApplication.shared` with `.prohibited` activation, and runs the engine's ticks on a
      `DispatchSourceTimer` every 1 s with 0.5 s leeway;
    - watches each report `watch` folder with `DispatchSource.makeFileSystemObjectSource` (`.write`), which sets
      `watchFired`;
    - calls `engine.woke()` on `NSWorkspace.shared.notificationCenter`'s `didWakeNotification`, and on
      `.CKAccountChanged`;
    - holds `ProcessInfo.processInfo.beginActivity(options: [.userInitiatedAllowingIdleSystemSleep], reason:
      "bosun relay")` for the run's life;
    - on SIGTERM (a `DispatchSource` signal source, with `signal(SIGTERM, SIG_IGN)`) saves the state and exits 0.
      Before 10 s have passed since start, it first waits for the rest of them.
  - **`status --json`** prints the last snapshot the loop wrote to `<state>/status.json`, plus `"running"`: whether
    the lock's pid is alive.
- Create: `phone/Shared/Codec/RelayLock.swift`, the pure part:
  - the lock file's JSON is `{pid, startedAt, build}`;
  - `RelayLock.decide(existing: LockInfo?, pidAlive: Bool, bootTime: Date, launchedByLaunchd: Bool) -> .take |
    .wait | .exit`;
  - a lock from before the boot, or with a dead pid, is taken;
  - a live one makes launchd's copy wait (checking every 10 s) and a copy you started by hand exit.
  - `launchedByLaunchd` is `ProcessInfo.processInfo.environment["XPC_SERVICE_NAME"]` equal to the job's label,
    passed as `--label`.
- Create: `phone/Relay/FileStateStore.swift`, which implements `StateStore` with an atomic write to
  `<state>/state.json`, file mode 0600.
- Modify: `phone/Relay/main.swift`. Its commands and `usage` list `run` and `status` first, then "Test commands
  (the stand-in):" with the rest.
- Test: `phone/Tests/CodecTests/RelayLockTests.swift`

- [ ] **Step 1: The failing tests.**
  - `testNoLockTakes`.
  - `testDeadPidTakes`.
  - `testLockFromBeforeBootTakes`.
  - `testLiveLockMakesLaunchdWait`.
  - `testLiveLockMakesHandRunExit`.
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** The tests pass, and `phone/build.sh mac` builds.
- [ ] **Step 5:** Run the unsigned build by hand: `.build/.../BosunRelay.app/Contents/MacOS/BosunRelay status
  --json` prints `{"running": false, ...}` and exits 0. (CloudKit can't be used unsigned, so `run` is checked only
  by the controller's signed run.)
- [ ] **Step 6:** Commit `phone: the relay runs: its loop, lock, wake, SIGTERM and status`.

### Task 12: The phone: unlock first, and the "at the Mac" card

**Files:**

- Modify: `phone/Shared/Phone/Categories.swift`:
  - Approve, Deny, Reply and Use recommended get `.authenticationRequired` in every category;
  - a new `ASK_AT_MAC` category has no actions and keeps `.customDismissAction`.
- Modify: `phone/Shared/CardIntents/CardIntents.swift`. `CardApproveIntent`, `CardDenyIntent` and
  `CardRecommendIntent` get `authenticationPolicy = .requiresAuthentication`, and `CardNextIntent` is unchanged.
- Modify: `phone/Phone/Sources/BosunIntents.swift`. `AnswerBosunIntent` and `ApproveLatestIntent` get
  `.requiresAuthentication`, and the reading intents are unchanged.
- Modify: wherever the request page and the card choose their buttons by category: the request page
  (`phone/Phone/Sources/Waiting/RequestView.swift`), the Waiting card (`CardActionRow.swift`) and the Live
  Activity's view.
  - For `ASK_AT_MAC` they show `Needs you at the Mac` and no answer buttons.
  - Snooze and dismiss stay.
- Modify: `phone/Shared/Codec/WaitingCards.swift`. The "what happens" line for an `ASK_AT_MAC` request reads
  `Answer it at the Mac. bosun never answers this one for you.`, unless `effect` is set.
- Test: `phone/Tests/CodecTests/WaitingCardsTests.swift`, and the UI test `phone/UITests/` for the card. Add
  `DemoData` with one `ASK_AT_MAC` request.

- [ ] **Step 1: The failing tests.**
  - `testAtMacWhatHappens`.
  - `testDemoHasAnAtMacRequest`.
  - A UI test, `testAtMacCardHasNoAnswerButtons`: the demo's at-the-Mac card shows the text and no Approve button.
- [ ] **Step 2:** The tests fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `swift test` passes, as do `phone/build.sh ci` and `TEST_ARGS="-only-testing:BosunPhoneUITests/<class>"
  phone/build.sh uitest`.
- [ ] **Step 5:** Commit `phone: answers need the phone unlocked; Claude Code's own dialogs show at the Mac`.

### Task 13: The phone: "Tell a window…"

**Files:**

- Create: `phone/Phone/Sources/Macs/MessageSheet.swift`:
  - a window picker over the Mac's `MacStatus.windows`, preselected when opened from a row;
  - a multi-line `TextField` (`axis: .vertical`), with dictation from the keyboard;
  - a counter that turns red past 2,000 characters;
  - the button `Send with Face ID`.

  It builds `Command.draft(deployment:, action: .message, args: ["window": w, "text": t])`. It checks it with
  `CommandTable.argv`, showing the refusal's text, then hands it to the existing `CommandSheet.confirm` and send path
  and follows the command's state, as `CommandSheet` does.

- Modify: `phone/Phone/Sources/Macs/MacPageView.swift`: a `Tell a window…` button, shown when the Mac has windows.
- Modify: `phone/Phone/Sources/Waiting/WorkingSection.swift`: a context menu item, `Tell this window…`, on each row
  whose reading is `working`.
- Test: a UI test, `testTellAWindowSheetRefusesASlashCommand`. In demo mode, the Mac page's `Tell a window…` opens
  the sheet; typing `/model` shows `a message can't start with /` and the button is disabled. Demo mode sends
  nothing.

- [ ] **Step 1:** The failing UI test.
- [ ] **Step 2:** It fails.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** The UI test passes, and so does `phone/build.sh ci`.
- [ ] **Step 5:** Commit `phone: Tell a window…, a message to a window from the phone`.

### Task 14: The docs

**Files:**

- Modify: `docs/design/phone.md`:
  - "Mac commands" gains `message`;
  - the stand-in becomes the relay where it names `BosunProbe`;
  - "The records" says who deletes what, after how long, and never `Ask`;
  - "What is not built" now says the relay exists and bosun's side is the `bosun` window's;
  - a line on `ASK_AT_MAC` and on unlocking first.
- Modify: `docs/phone-app.md`:
  - "The stand-in Mac" becomes "The relay": what it is, `phone/build.sh relay` and `BOSUN_RELAY_PROFILE`, its
    `run` and `status`, and that bosun's `bosun phone relay on` installs it once bosun's side is built;
  - answers need the phone unlocked;
  - "Tell a window…".
- Modify:
  - `docs/development.md`'s table of `phone/build.sh` commands (`relay` instead of `probe-signed`, and the profile
    step);
  - `docs/design/phone-waiting.md`'s `BosunProbe` line;
  - `CLAUDE.md`'s iPhone-app paragraph (`BosunRelay`, the commands list with `relay`).
- Modify: `ROADMAP.md`, saying the relay's phone side is built and bosun's side is next.

- [ ] **Step 1:** Make the edits. `git grep -n "BosunProbe\|probe-signed\|PROBE_BUNDLE_ID"` should list nothing
  outside `docs/plans/phone-app.md` (a record of the past).
- [ ] **Step 2:** `uv run pre-commit run --files <the changed docs>` passes, `mkdocs build --strict` included.
- [ ] **Step 3:** Commit `docs: the relay's phone side in the guides and design notes`.
