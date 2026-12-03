# The phone's Waiting screen, as a to-do list: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The phone app's Waiting tab becomes a to-do list: a card per request that says what answering does, the
agents at work below it, and a snooze kept on the phone.

**Architecture:** The rules are pure, in the shared codec (`phone/Shared/Codec`, unit-tested by `swift test`): a
request's new `effect`, a Mac's new `activity`, snooze's times and its split of Waiting, the cards' contents and the
Working rows. A thin app-group layer keeps the snoozes and the "Back" notices (`phone/Shared/Phone`), every reader of
Waiting (the list, the badge, the card, Siri) goes through one `WaitingSet.shown`, and the SwiftUI screen draws it in
bosun's palette. The stand-in Mac and the demo data send both new fields.

**Tech Stack:** Swift 6 (strict concurrency), SwiftUI, CloudKit, UserNotifications, XCTest and XCUITest, xcodegen.

**Spec:** [`docs/design/phone-waiting.md`](../design/phone-waiting.md). The app's own design:
[`docs/design/phone.md`](../design/phone.md).

## Global Constraints

- Swift 6 language mode; floors iOS 18 and macOS 15; no new package dependencies.
- SwiftLint (`app/.swiftlint.yml`, inherited): cyclomatic complexity 10, function body 60 lines, type body 300,
  file 400; no `force_unwrapping`, `force_try`, `force_cast` or `print` in Sources. `swift format lint --strict`.
  When a limit trips, split the function or the file; never raise a limit.
- The commit hooks run (never `--no-verify`, never `SKIP=`); each commit ends with the committing model's
  `Co-Authored-By:` line.
- Fictional data only (the acme invoice-exporter world); no real names, ids, emails or tokens anywhere, also not in
  tests, fixtures or commit messages.
- Workers never sign, archive or upload, and never touch the CloudKit Console, accounts or iCloud.
- `AskMeta`'s packed format is unchanged (no v5); `MacStatus.currentVersion` stays 1.
- `effect` is never added to any subscription's `desiredKeys`; `RecordCodec` writes it only when non-empty.
- Copy is verbatim from this plan (it follows the spec's section "The screen").
- The palette is the spec's table "The look", verbatim; spacing in points: screen margins 20; card padding 16 top,
  18 sides (15 bottom); 14 between cards; the "what happens" box padded 10 by 12, 11 under the title; the actions
  15 under it; 28 above Working; Working's rows 13 by 16; corners: cards and the Working group 18, the box 12,
  buttons fully round.
- Tests make no timing assumptions: UI tests wait on elements or conditions (the existing `waitUntil`, timeouts as
  failsafes only); times in unit tests come from fixed `Date`s and calendars passed in.
- Commands and how long they take: `(cd phone && swift test --filter <Suite>)` seconds, the whole `swift test` under
  a minute; `phone/build.sh ci` (both unsigned builds) a few minutes from cold; `TEST_ARGS="-only-testing:<target>/<class>"
  phone/build.sh uitest` a few minutes per class. Check at about twice that before waiting longer.

## Review Focus

1. **A window name that differs only by the packed formats' cleaning** (a `|` in it, over 40 characters) between a
   request and the Mac's activity: the row still finds its card (both sides go through `WindowName.clean`). Test:
   Task 5, `testWindowNamesAreMatchedCleaned`.
2. **Snoozing at 18:00 exactly, or a minute before:** at 17:59 "This evening" is today at 18:00; at 18:00:00 it is
   tomorrow's. Test: Task 3, `testEveningAtTheBoundary`.
3. **The phone's time zone changes while a request is snoozed:** the snooze ends at the same moment (it is stored as
   an absolute time), and its "until" text is read in the new zone. Test: Task 3, `testUntilIsAbsoluteAcrossZones`.
4. **One window with several open requests:** its "waits on you" row goes to the newest card. Test: Task 5,
   `testSeveralRequestsFromOneWindowPointAtTheNewest`.
5. **An `effect` that is only spaces or newlines:** it reads as absent, so the card falls back to the recommendation
   or the body. Test: Task 1, `testBlankEffectReadsAsAbsent`, and Task 4, `testBlankEffectFallsBack`.

---

### Task 1: A request's `effect`

**Files:**

- Modify: `phone/Shared/Codec/Records.swift` (`Ask`, a new `enum Effect`)
- Modify: `phone/Shared/Codec/RecordCodec.swift` (`record(_ ask:)`, `ask(_:)`)
- Modify: `phone/CloudKit/schema.ckdb` (`Ask` gains `effect STRING,`, after `category`)
- Modify: `phone/Shared/Codec/DemoData.swift` (effects on two demo requests)
- Modify: `phone/Probe/main.swift` (`send --effect TEXT`, its usage lines)
- Test: `phone/Tests/CodecTests/CodecTests.swift`, `phone/Tests/CodecTests/CloudSharedTests.swift`,
  `phone/Tests/CodecTests/DemoDataTests.swift`
- Also, first: commit `docs/design/phone-waiting.md` and this plan, with their `mkdocs.yml` nav lines.

**Interfaces:**

- Produces: `Ask.effect: String` (the memberwise init's last parameter, `effect: String = ""`; decoded with
  `decodeIfPresent`, missing reads `""`); `enum Effect { static let maxLength = 300; static func clean(_ raw: String?) -> String }`.

- [ ] **Step 0: Commit the design note and this plan.** Add to `mkdocs.yml`'s nav, after `The phone app:
  design/phone.md`: `- The phone's Waiting screen: design/phone-waiting.md`; and under Plans, after `The phone app,
  into bosun: plans/phone-app.md`: `- The phone's Waiting screen: plans/phone-waiting.md`. Run `uv run mkdocs build
  --strict` (passes), commit both files and `mkdocs.yml`.

- [ ] **Step 1: Write the failing tests** (in `CodecTests`):

```swift
func testEffectRoundTrip() {
  let ask = Ask(askId: "a1", title: "Push?", body: "b", variant: .active, window: "api",
                category: AskCategory.decide, sentAt: when, effect: "Pushes 3 commits. Nothing is merged.")
  XCTAssertEqual(RecordCodec.record(ask)["effect"] as? String, "Pushes 3 commits. Nothing is merged.")
  XCTAssertEqual(RecordCodec.ask(RecordCodec.record(ask))?.effect, "Pushes 3 commits. Nothing is merged.")
}
func testEffectNotWrittenWhenEmpty() {   // so a Production schema without the field still takes the record
  XCTAssertNil(RecordCodec.record(Ask(/* as above, effect: "" */))["effect"])
}
func testRecordWithoutEffectReadsEmpty()   // a CKRecord with no "effect" → ask.effect == ""
func testEffectCutAt300() {
  XCTAssertEqual(Effect.clean(String(repeating: "x", count: 301)).count, 300)
  XCTAssertTrue(Effect.clean(String(repeating: "x", count: 301)).hasSuffix("…"))
  XCTAssertEqual(Effect.clean(String(repeating: "x", count: 300)).count, 300)   // untouched
}
func testBlankEffectReadsAsAbsent() { XCTAssertEqual(Effect.clean(" \n\t "), ""); XCTAssertEqual(Effect.clean(nil), "") }
func testAskJSONWithoutEffectDecodes()   // the JSON an older build cached (no "effect" key) decodes, effect == ""
```

In `CloudSharedTests`: `testEffectIsNeverPushed`: for every `SubscriptionKind.allCases`, `Subscriptions.make(kind)
.notificationInfo?.desiredKeys` does not contain `"effect"`. In `DemoDataTests`: at least one demo approval has a
non-empty `effect`, and `ask-demo-choice-rec` and `ask-demo-long` have none (they show the two fallbacks).

- [ ] **Step 2: Run them; they fail** (`(cd phone && swift test --filter CodecTests)`: `effect` is not a member).

- [ ] **Step 3: Implement.** `Effect.clean`: trim whitespace and newlines; longer than 300 characters → the first
  299 and `…`. `RecordCodec.record` sets `ckRecord["effect"]` only for a non-empty cleaned effect; `RecordCodec.ask`
  reads it through `Effect.clean`. Demo effects: `ask-demo-approve` → `"Squash-merges PR #42 into main and deletes
  its branch. The release job does not run."`; `ask-demo-choice-plain` → `"Deploys the dashboard change to the
  environment you pick. Production is not touched."`. Probe: `send` takes `--effect TEXT` (passed through
  `Effect.clean`); the usage text gains `[--effect TEXT]` with the line `--effect: what answering sets off, at most
  300 characters (a new field: deploy the schema first, docs/design/phone-waiting.md)`.

- [ ] **Step 4: Run the tests; they pass** (`(cd phone && swift test)`), and `phone/build.sh ci` builds.

- [ ] **Step 5: Commit** (`phone: a request's effect, a new field on the Ask record`).

### Task 2: A Mac's `activity`

**Files:**

- Modify: `phone/Shared/Codec/Macs.swift`
- Modify: `phone/Shared/Codec/DemoData.swift`, `phone/Probe/MacStandIn.swift`, `phone/Probe/main.swift` (usage)
- Test: `phone/Tests/CodecTests/MacsTests.swift`, `phone/Tests/CodecTests/DemoDataTests.swift`

**Interfaces:**

- Produces: `struct WindowActivity: Codable, Equatable, Sendable { var window: String; var state: State; var doing:
  String?; var since: Date }` with a nested `enum State: String, Codable, Sendable { case working, waiting, idle }`
  (an unknown string reads `.idle`; nested, since `ActivityState` is ActivityKit's); `MacStatus.activity: [WindowActivity]` (init parameter `activity:
  [WindowActivity] = []`, last); `DemoData.macStatus(scenario: String, now: Date = Date()) -> MacStatus?` with a new
  scenario `"working"`; `DemoData.activity(for deployment: String, now: Date) -> [WindowActivity]`.

- [ ] **Step 1: Write the failing tests** (in `MacsTests`):

```swift
func testActivityRoundTrip()   // a status with three entries encodes and decodes equal
func testActivityLenient() {
  // status JSON with activity: [ {window:"api",state:"working",doing:"running the tests",since:<date>},
  //   {state:"working",since:<date>} (no window), {window:"web",state:"working"} (no since),
  //   {window:"docs",state:"sleeping",since:<date>}, 7 ]
  // → exactly api (working) and docs (.idle); version, windows and agents kept
}
func testActivityNotAnArrayReadsEmpty()   // "activity": "x" → [], rest of the status kept
func testDoingCutAt60AndBlankIsNil()      // 61 chars → 60 ending "…"; "  " → nil
func testOlderStatusHasNoActivity()       // the JSON of a status without the key → activity == []
```

In `DemoDataTests`: `macStatus(scenario: "working", now:)` has at least one `.working`, exactly one `.waiting` and one
`.idle` entry, every `since` before `now`; `DemoData.macs(now:)` gives Home, Work and Lab the activity below and the
others none.

- [ ] **Step 2: Run them; they fail.**

- [ ] **Step 3: Implement.** `WindowActivity.init(from:)` throws without a readable `window` or `since` (so
  `lenientArray` skips the entry), cleans `window` with `WindowName.clean`, reads `state` leniently, cuts `doing` to
  60 (59 and `…`) and reads a blank one as nil. `MacStatus` decodes `activity` with `lenientArray`. Scenario
  `"working"`: the `"current"` status with windows `["orchestrator", "api", "web", "docs"]` and activity `api`
  working "running the tests" since now−120 s, `web` working "writing the dashboard" since now−1 080 s,
  `orchestrator` waiting since now−240 s, `docs` idle since now−3 600 s. `DemoData.activity(for:now:)`, set on the
  records `macs(now:)` returns: Home: `api` waiting since now−120, `orchestrator` working "planning the release"
  since now−300, `web` idle since now−5 400; Work: `web` waiting since now−3 600, `api` working "running the tests"
  since now−60; Lab: `orchestrator` waiting since now−1 500; others `[]`. `MacStandIn` passes its `now`; the
  probe's usage lists `working` among `mac-report --scenario`'s values.

- [ ] **Step 4: Run the tests; they pass**, and `phone/build.sh ci` builds.

- [ ] **Step 5: Commit** (`phone: a Mac reports what each window is doing`).

### Task 3: Snooze's rules and words

**Files:**

- Create: `phone/Shared/Codec/Snooze.swift`
- Modify: `phone/Shared/Codec/Lifecycle.swift` (adds `WaitingCount.headline`; `WaitingCount.text` stays until
  Task 7 replaces the screen that shows it)
- Test: create `phone/Tests/CodecTests/SnoozeTests.swift`; add `testWaitingHeadline` to `LifecycleTests.swift`

**Interfaces:**

- Produces:
  - `enum SnoozeChoice: String, CaseIterable, Sendable { case hour, evening, morning }`
  - `struct SnoozeEntry: Codable, Equatable, Sendable { var askId: String; var deployment: String; var sentAt: Date; var until: Date }`
  - `enum SnoozeRule`:
    - `static func until(_ choice: SnoozeChoice, now: Date, calendar: Calendar) -> Date`
    - `static func offered(sentAt: Date, now: Date, calendar: Calendar) -> [(choice: SnoozeChoice, until: Date)]`
    - `static func split(_ waiting: [Ask], entries: [SnoozeEntry], now: Date) -> (shown: [Ask], snoozed: [Ask])`
    - `static func pruned(_ entries: [SnoozeEntry], records: WaitingRecords, now: Date) -> (kept: [SnoozeEntry], cancel: [String])`
  - `enum SnoozeText`, each taking `calendar: Calendar, locale: Locale`:
    - `label(_:until:now:)`
    - `until(_:now:)`
    - `expires(sentAt:now:)`
    - `readNothingNew(snoozed:nextBack:now:)`
  - `SnoozeText` without a calendar:
    - `static func approveNothing(snoozed: Int) -> String`
    - `static func answerNothing(snoozed: Int) -> String`
  - `WaitingCount.headline(needYou: Int, working: Int?, snoozed: Int) -> String`

- [ ] **Step 1: Write the failing tests** (`SnoozeTests`; a Gregorian calendar in `Europe/Berlin`, locale `en_GB`,
  fixed dates):

```swift
func testUntil() {        // now 14:32 → hour 15:32; evening today 18:00; morning tomorrow 09:00
}
func testEveningAtTheBoundary() {   // 17:59 → today 18:00; 18:00:00 → tomorrow 18:00
}
func testMorningBeforeNine() {      // 07:00 → today 09:00, labelled "This morning (09:00)"
}
func testLabels() {
  XCTAssertEqual(SnoozeText.label(.hour, until: at(15, 32), now: at(14, 32), calendar: cal, locale: gb), "In an hour (15:32)")
  // "This evening (18:00)", "Tomorrow evening (18:00)", "Tomorrow morning (09:00)", "This morning (09:00)"
}
func testOfferedLeavesOutChoicesPastTheExpiry() {
  // sentAt = now − 23 h 30 min → no choice offered; SnoozeText.expires(...) == "Expires at 15:02"
  // sentAt = now − 22 h → only .hour
}
func testSplitHidesOnlyRunningSnoozes() {
  // entries: a (until now+1 h), b (until now−1 min) → shown keeps b and c, snoozed == [a]; order newest first kept
}
func testPruned() {
  // an entry whose request is in History, one AnsweredAsks has, one its Mac closed, one older than a day
  //   → not kept, their ids in `cancel`; an ended one (until ≤ now) → not kept, not in cancel; a running one → kept
}
func testUntilIsAbsoluteAcrossZones() {
  // until = 18:00 Berlin; read with a New_York calendar → "until 12:00"; the Date itself unchanged
}
func testUntilText() { /* same day "until 17:00"; next day "until tomorrow 09:00" */ }
func testSiriWords() {
  XCTAssertEqual(SnoozeText.readNothingNew(snoozed: 2, nextBack: at(17, 0), now: at(14, 32), calendar: cal, locale: gb),
                 "Nothing new. 2 snoozed, the next back at 17:00.")
  // snoozed 1 → "Nothing new. 1 snoozed, back at 17:00."; next day → "... back tomorrow at 09:00."
  XCTAssertEqual(SnoozeText.approveNothing(snoozed: 2), "Nothing to approve. 2 snoozed.")
  XCTAssertEqual(SnoozeText.answerNothing(snoozed: 1), "Nothing to answer. 1 snoozed.")
}
```

`LifecycleTests.testWaitingHeadline`:

```swift
XCTAssertEqual(WaitingCount.headline(needYou: 4, working: 3, snoozed: 0), "4 need you · 3 working")
XCTAssertEqual(WaitingCount.headline(needYou: 1, working: nil, snoozed: 2), "1 needs you")
XCTAssertEqual(WaitingCount.headline(needYou: 0, working: 3, snoozed: 0), "Nothing needs you · 3 working")
XCTAssertEqual(WaitingCount.headline(needYou: 0, working: 0, snoozed: 2), "Nothing needs you · 2 snoozed")
XCTAssertEqual(WaitingCount.headline(needYou: 0, working: 2, snoozed: 1), "Nothing needs you · 1 snoozed · 2 working")
XCTAssertEqual(WaitingCount.headline(needYou: 0, working: nil, snoozed: 0), "Nothing needs you")
```

(The separator is `" \u{00B7} "`; "working" is left out when nil or 0; "snoozed" only when nothing needs you.)

- [ ] **Step 2: Run them; they fail.**

- [ ] **Step 3: Implement.** Hours: `eveningHour = 18`, `morningHour = 9`; `hour` is `now + 3600`; evening and morning
  are the next such hour strictly after `now` in `calendar`. `offered` keeps a choice whose `until <
  sentAt + WaitingRule.maxAge`. `pruned` drops an entry that has ended (`until <= now`) and one whose request
  `WaitingRule.isGone(...)` says has left Waiting; only the second kind's ids go in `cancel`. Clock text:
  `Date.FormatStyle(date: .omitted, time: .shortened, locale:, calendar:, timeZone: calendar.timeZone)`; "tomorrow" when
  the date is on the calendar day after `now`'s.

- [ ] **Step 4: Run the tests; they pass**, and `phone/build.sh ci` builds.

- [ ] **Step 5: Commit** (`phone: snooze's rules and words, and the Waiting headline`).

### Task 4: What a card shows

**Files:**

- Create: `phone/Shared/Codec/WaitingCards.swift`
- Test: create `phone/Tests/CodecTests/WaitingCardsTests.swift`

**Interfaces:**

- Produces:
  - `struct WhatHappens: Equatable, Sendable { var text: String; var clamped: Bool }` with
    `static func of(_ ask: Ask) -> WhatHappens?`
  - `enum CardActions`:
    - `enum Main: Equatable, Sendable { case approve, recommended(label: String, option: Int), choose }`
    - `enum Second: Equatable, Sendable { case deny, choose }`
    - `static func of(_ ask: Ask) -> (main: Main, second: Second?)`
  - `enum WaitingFold`:
    - `static let shown = 2`
    - `static func visible(_ count: Int, unfolded: Bool) -> Int`
    - `static func hidden(_ count: Int, unfolded: Bool) -> Int`
  - `enum ShortDuration { static func text(since: Date, now: Date) -> String }`

- [ ] **Step 1: Write the failing tests:**

```swift
func testWhatHappensOrder() {
  // effect set → WhatHappens(text: effect, clamped: false)
  // choice with recommended 2, no effect → WhatHappens(text: "Recommended: <options[1]>", clamped: false)
  // approval, no effect, body "Line one\nLine two\nLine three" → WhatHappens(text: the body trimmed, clamped: true)
  // approval, no effect, body "" or "  " → nil
}
func testBlankEffectFallsBack()   // effect "  " on a choice with a recommendation → the "Recommended: …" text
func testActions() {
  // approval → (.approve, .deny); choice with recommended 2 → (.recommended(label: options[1], option: 2), .choose)
  // choice without → (.choose, nil)
}
func testFold() {
  XCTAssertEqual(WaitingFold.visible(2, unfolded: false), 2)
  XCTAssertEqual(WaitingFold.visible(3, unfolded: false), 3)   // never folds just one
  XCTAssertEqual(WaitingFold.visible(4, unfolded: false), 2); XCTAssertEqual(WaitingFold.hidden(4, unfolded: false), 2)
  XCTAssertEqual(WaitingFold.visible(4, unfolded: true), 4); XCTAssertEqual(WaitingFold.hidden(4, unfolded: true), 0)
}
func testShortDuration() {   // 30 s "now"; 4 min "4 min"; 59 min "59 min"; 2 h 5 min "2 h"; 26 h "1 d"
}
```

- [ ] **Step 2: Run them; they fail.**

- [ ] **Step 3: Implement** (the view clamps a `clamped` text to two lines; `visible` is `count` when `unfolded` or
  `count <= shown + 1`, else `shown`).

- [ ] **Step 4: Run the tests; they pass.**

- [ ] **Step 5: Commit** (`phone: what a Waiting card shows, and its fold`).

### Task 5: The Working rows

**Files:**

- Create: `phone/Shared/Codec/Working.swift`
- Test: create `phone/Tests/CodecTests/WorkingTests.swift`

**Interfaces:**

- Consumes: `MacRecord`, `WindowActivity` (Task 2), `MacFreshness`.
- Produces:
  - `struct WorkingRow: Equatable, Sendable`:
    - `enum Reading: Equatable, Sendable { case working(doing: String?), waitsOnYou(askId: String), waitsSnoozed, waitsAtMac }`
    - fields `deployment: String; window: String; reading: Reading; since: Date; asOf: Date?`
  - `struct WorkingList: Equatable, Sendable { var rows: [WorkingRow]; var idle: Int; var working: Int; var reported: Bool }`
  - `enum WorkingRule { static func list(macs: [MacRecord], shown: [Ask], snoozed: [Ask], now: Date) -> WorkingList }`

- [ ] **Step 1: Write the failing tests:**

```swift
func testDemoMacsGiveTheExpectedRows() {
  // DemoData.macs(now:), shown = DemoData.asks(now:) → rows in order:
  //   Work/api .working("running the tests"), Home/orchestrator .working("planning the release"),
  //   Home/api .waitsOnYou("ask-demo-approve"), Lab/orchestrator .waitsAtMac (asOf = Lab's reportedAt),
  //   Work/web .waitsOnYou("ask-demo-choice-plain")
  // idle == 1, working == 2, reported == true; asOf nil for Home and Work (fresh)
}
func testWaitingRowsAreNewestFirstAfterTheWorkingOnes()
func testSnoozedRequestReadsWaitsSnoozed()            // the window's only request is in `snoozed`
func testSeveralRequestsFromOneWindowPointAtTheNewest()
func testWindowNamesAreMatchedCleaned()               // activity "a|b" matches a request whose window is "a|b"
func testNoActivityAnywhere()                         // macs without activity → rows [], reported == false
```

(Expected order for the demo: the working rows by `since`, newest first, then the waiting rows by `since`, newest
first: Lab's since now−1 500 comes before Work/web's now−3 600.)

- [ ] **Step 2: Run them; they fail.**

- [ ] **Step 3: Implement.** A `waiting` entry reads `waitsOnYou` with the newest `shown` request of the same
  deployment and `WindowName.clean`ed window, else `waitsSnoozed` when one is in `snoozed`, else `waitsAtMac`; `asOf`
  is the Mac's `reportedAt` when `MacFreshness.fresh` is false.

- [ ] **Step 4: Run the tests; they pass.**

- [ ] **Step 5: Commit** (`phone: the Working rows, from each Mac's activity`).

### Task 6: Snoozes kept, and every reader of Waiting

**Files:**

- Create: `phone/Shared/Phone/SnoozeStore.swift` (`SnoozeStore`, `BackNotice`, `Snoozes`)
- Modify: `phone/Shared/Phone/PhoneShared.swift` (`GroupFiles.snoozes`, `"snoozes.json"`)
- Modify: `phone/Shared/Phone/CardSightingStore.swift` (`WaitingSet.shown`)
- Modify: `phone/Shared/Activity/CardControl.swift` (`knownAsks`, `refresh`)
- Modify: `phone/Phone/Sources/BosunIntents.swift` (`IntentSupport.latestWaiting`, the three intents)
- Modify: `phone/Phone/Sources/PhoneModel.swift`
- Modify: `phone/PhoneNotify/NotificationService.swift` (prune on every push)

**Interfaces:**

- Consumes: `SnoozeRule`, `SnoozeEntry`, `SnoozeText` (Task 3), `WorkingRule` (Task 5).
- Produces:
  - `enum Snoozes`:
    - `static func snooze(_ ask: Ask, until: Date) async`
    - `static func wake(askId: String)`
    - `static func current(now: Date = Date()) -> [SnoozeEntry]`
  - `WaitingSet.shown(_ asks: [Ask], now: Date = Date()) -> (shown: [Ask], snoozed: [Ask])`
  - `IntentSupport.latestWaiting(timeout: Double = 4) async -> (ask: Ask?, snoozed: [SnoozeEntry])`
  - `PhoneModel`:
    - `@Published var snoozed: [Ask]`, `@Published var snoozes: [SnoozeEntry]`, `@Published var working: WorkingList`
    - `func snooze(_ ask: Ask, until: Date) async`, `func wake(_ askId: String) async`
    - `waiting` now holds only the requests not snoozed (so the tab badge counts them)

- [ ] **Step 1: Implement the store.** `SnoozeStore.load() -> [SnoozeEntry]` and `save(_:)` follow `ClosedAsksStore`
  (a serial queue, JSON, `.atomic` write). `BackNotice.schedule(_ entry: SnoozeEntry, title: String, window: String)`
  adds a local notification with identifier `"back-<askId>"`, title `"Back: <title>"`, body `"<window>"`, no sound,
  `interruptionLevel = .passive`, no category, `userInfo` `askId`, `deployment`, `window`, `askTitle`, and a
  `UNTimeIntervalNotificationTrigger` at `until`; `BackNotice.cancel(_ askIds: [String])` removes the pending ones.
  `Snoozes.snooze` saves the entry (replacing one for the same id), removes the request's delivered notifications
  (`DeliveredNotifications.remove(askId:)`) and schedules its notice; `wake` drops the entry and cancels its notice;
  `current` runs `SnoozeRule.pruned` against `WaitingSet.records()`, saves when it changed, cancels the notices in
  `cancel`, and returns what is kept.

- [ ] **Step 2: Route every reader through it.** `WaitingSet.shown` is `SnoozeRule.split(of(asks, now:), entries:
  Snoozes.current(now:), now:)`. `CardControl.knownAsks` returns `.shown`. In `CardControl.refresh`, inside the branch
  where `CardPlan.next` returns nil and before the "has left Waiting" check: a `.waiting` card whose request is
  snoozed is set to `CardPlan.nextWaiting(current, known: known, by: path, at: Date())` and the result is
  `"moved askId=<id> reason=snoozed"`. `staleness` and `show` stay on `WaitingSet.isGone` (a snoozed request can
  still be answered). `PhoneModel.recompute` sets `waiting`, `snoozed` and `snoozes` from `WaitingSet.shown` and
  `working` from `WorkingRule.list(macs:shown:snoozed:now:)`; `loadMacs` calls `recompute` in demo mode too.
  `PhoneModel.snooze` and `wake` call `Snoozes`, `recompute`, then `CardControl.refresh(path: "snooze", fetch: 0)`,
  and record `snooze askId=<id> until=<ISO8601>` or `wake askId=<id>` with `Recorder.note`. `NotificationService`
  calls `_ = Snoozes.current()` once per push, before its other work.

- [ ] **Step 3: Siri.** `latestWaiting` is today's `latestAsk` returning `WaitingSet.shown(...).shown.first` and
  `Snoozes.current()`; `latestAsk` is removed. When `ask` is nil and `snoozed` is not empty:
  - `ReadLatestIntent` says `SnoozeText.readNothingNew(snoozed:nextBack:now:calendar:locale:)`, where `nextBack` is
    the earliest `until`.
  - `ApproveRun` says `SnoozeText.approveNothing(snoozed:)` and records no answer.
  - `AnswerBosunIntent` says `SnoozeText.answerNothing(snoozed:)` and records no answer. This ruling extends the
    spec's approve rule to answer, for the same reason.

  With nothing waiting and nothing snoozed, every intent says what it says today.

- [ ] **Step 4: Verify.** `(cd phone && swift test)` passes, `phone/build.sh ci` builds, and
  `TEST_ARGS="-only-testing:BosunPhoneUITests/WaitingUITests" phone/build.sh uitest` still passes (no snoozes:
  nothing changes on screen).

- [ ] **Step 5: Commit** (`phone: snoozes kept on the phone, and every reader of Waiting goes through them`).

### Task 7: The new Waiting screen

**Files:**

- Create: `phone/Phone/Sources/Waiting/Palette.swift`, `WaitingCard.swift`, `SnoozedView.swift` (same folder)
- Modify: `phone/Phone/Sources/Waiting/WaitingView.swift`
- Delete: `phone/Phone/Sources/Answer/AnswerButtons.swift` (its one user was the old row); `WaitingRule.groups`,
  `PhoneModel.groups`, `WaitingCount.text` and their tests in `LifecycleTests.swift`
- Test: `phone/UITests/WaitingUITests.swift`

**Interfaces:**

- Consumes: `WhatHappens`, `CardActions`, `WaitingFold`, `ShortDuration` (Task 4); `SnoozeRule.offered`,
  `SnoozeText` (Task 3); `PhoneModel.snooze`, `wake`, `snoozed`, `snoozes`, `working` (Task 6);
  `WaitingCount.headline`.
- Produces: `enum Palette` with the spec's tokens as `Color`s; `bg`, `surface`, `surface2`, `line`, `ink`, `muted`,
  `accent`, `accentText`, `accentSoft`, `needsLine`, `needsBg`, `needsFg` (light and dark through a `UIColor`
  dynamic provider). Task 8 adds `WorkingSection` under the cards; this task leaves that place empty.

- [ ] **Step 1: Write the failing UI tests** (demo data; replace `testCountsMatchTheRowsOnScreen` and the old header
  checks):

```swift
func testHeadlineAndFold() {
  // the headline reads "4 need you · 2 working"; 2 "row-" cards; "waiting-fold" labelled "Show 2 more";
  // tap it → 4 cards and the label "Show fewer"
}
func testWhatHappensShowsTheEffect()   // the static text of ask-demo-approve's effect exists
func testChooseOpensTheChoiceSheet()   // unfold, then "choose-ask-demo-choice-plain" (its main button) → choice-option-1
func testSnoozeHidesAndWakeBringsBack() {
  // "snooze-ask-demo-approve" → "In an hour (…)" → the card goes, "waiting-snoozed" reads "Snoozed · 1", badge 3;
  // tap it → "wake-ask-demo-approve" → the card is back, badge 4
}
func testMoreMenuDismisses()           // "more-ask-demo-approve" → Dismiss → the card goes
```

`testApproveRemovesTheRowAndLowersTheBadge`, `testSwipeDismissRemovesTheRow` and the request-page and History tests
keep working as they are, except that `waitForBadge` on iOS 26 waits for the headline's `"<n> need you"` (or `"1
needs you"`) instead of counting `row-` elements: folded cards are not on screen, so the rows no longer equal the
badge.

- [ ] **Step 2: Run them; they fail** (`TEST_ARGS="-only-testing:BosunPhoneUITests/WaitingUITests" phone/build.sh uitest`).

- [ ] **Step 3: Implement.**
  - **The list:** a `List` (`.plain`, hidden content background, `Palette.bg` behind it, rows with clear backgrounds,
    no separators, the spacing above) so the swipe to Dismiss stays.
  - **Order:**
    1. the headline row, `WaitingCount.headline(needYou: model.waiting.count, working: model.working.reported ?
       model.working.working : nil, snoozed: model.snoozed.count)` (before iOS 26 only, id `waiting-count`; the
       subtitle on iOS 26 and later);
    2. the notice and error lines as today;
    3. the "Needs you" heading with its count in an `accentSoft` pill;
    4. the visible cards;
    5. the fold button (`waiting-fold`: "Show N more" or "Show fewer"; only when more than three);
    6. the snoozed row (`waiting-snoozed`, "Snoozed · N", opens `SnoozedView` as a sheet);
    7. (Task 8 adds the Working section here.)
  - **Nothing needs you:** the Needs-you part is a plain "Nothing needs you" line with "Last answered …" under it.
    `ContentUnavailableView` ("Nothing waiting") stays only for the case where there are no cards, no snoozed
    requests and no Working rows. The error view is unchanged.
  - **A card** (`WaitingCard`, id `row-<askId>`, `.accessibilityElement(children: .contain)`):
    - the who line, `"<Mac> · <window>"` (`MacName.text`, `SpokenName.words`), footnote, `muted`, with
      `ShortDuration` on the right;
    - the title, semibold headline, `ink`, id `title-<askId>`;
    - the box, `surface2`, a leading arrow in `accent`, `WhatHappens.text`, two lines when `clamped`;
    - the actions in a `ViewThatFits`: one row, or the answers on one line and snooze and more on the next.
    - Ids by action: `approve-<id>`, `recommended-<id>`, `choose-<id>` (main or second), `deny-<id>`, `snooze-<id>`,
      `more-<id>`.
    - The main button is an `accent` capsule with `accentText`; the second is plain `accent` text; snooze and more are
      36-point `surface2` circles.
    - Card: `surface`, corner 18, a 3-point `needsLine` leading edge, the console's soft shadow.
    - Tapping the card (outside its buttons) opens `RequestView` as today.
  - **What the buttons send:** Approve, Deny and ★ send what `AnswerButtons` sent (`"approve"`/`"deny"` with
    `via "in-app"`, the label with `ChoiceVia.inApp(n)`). Choose… opens the choice sheet.
  - **Snooze** is a `Menu` of `SnoozeRule.offered` (labels from `SnoozeText.label`), or one disabled item
    `SnoozeText.expires` when nothing is offered.
  - **More** is a `Menu`: Open, Answer by voice, Snooze (the same choices, as a submenu), Dismiss (destructive).
  - **`SnoozedView`:** a list of the snoozed requests, each with its title, `"<Mac> · <window>"`, `SnoozeText.until`,
    and a "Wake now" button (`wake-<askId>`).
  - The accessibility label of a card reads its who line, age, title and box in that order; the "Needs you"
    heading and its count read as one ("Needs you, 4").

- [ ] **Step 4: Run the UI tests; they pass**, and `(cd phone && swift test)` passes.

- [ ] **Step 5: Commit** (`phone: Waiting as a to-do list of cards, with the fold and snooze`).

### Task 8: The Working section, and the screenshots

**Files:**

- Create: `phone/Phone/Sources/Waiting/WorkingSection.swift`
- Modify: `phone/Phone/Sources/Waiting/WaitingView.swift` (scroll to a card, the headline's working count)
- Test: `phone/UITests/WaitingUITests.swift`, `phone/UITests/ShotUITests.swift`

**Interfaces:**

- Consumes: `WorkingList`, `WorkingRow` (Task 5), `ShortDuration`, `Palette`.

- [ ] **Step 1: Write the failing UI tests:**

```swift
func testWorkingRows() {
  // "working-Work-api" reads "api" and "Work · running the tests"; "working-Lab-orchestrator" contains
  // "waits at the Mac" and "as of"; the footer reads "1 idle"
}
func testWaitsOnYouRowScrollsToItsCard()   // tap "working-Work-web" → the fold opens, "row-ask-demo-choice-plain" is hittable
```

In `ShotUITests`, add `testWaitingDark` (`dark()`, then the "waiting" shot with suffix `default-dark`) and a
Working shot in `testDefaultSize` after scrolling to `working-Work-api` (`"waiting-working"`).

- [ ] **Step 2: Run them; they fail.**

- [ ] **Step 3: Implement.**
  - **The heading:** "Working" in `ink`, with its count in a `surface2` pill. The count is `rows.count`.
  - **The group:** `surface`, corner 18, rows 13 by 16 with `line` separators, and a footer "N idle" when `idle > 0`.
  - **A row** (id `working-<deployment>-<window>`):
    - the window's name, bold;
    - under it, the Mac's name and its reading:
      - working: `"<Mac> · <doing>"`, or `"<Mac> · working"` when there is no doing line;
      - `"<Mac> · waits on you"`;
      - `"<Mac> · waits on you · snoozed"`;
      - `"<Mac> · waits at the Mac"` in `muted`;
    - with `asOf`: `" · as of <clock>"` and the row at 0.5 opacity.
  - **The pill:** `ShortDuration` of `since`, in `accentSoft`/`accent` for working and `needsBg`/`needsFg` for waits
    on you; `surface2`/`muted` otherwise.
  - **Taps:**
    - waits on you: unfold if folded, then scroll to `row-<askId>` (`ScrollViewReader`);
    - waits on you · snoozed: open `SnoozedView`;
    - working and waits at the Mac: open the Mac's page, as the Macs tab does.
  - **No section** when `working.reported` is false.
  - The "Working" heading and its count read as one.

- [ ] **Step 4: Run the UI tests and the screenshots; they pass.** Look at the light, dark and xxxl "waiting" shots
  (`BOSUN_SHOTS_DIR=<scratch dir>`) against the spec's sketch: nothing overflows or is cut.

- [ ] **Step 5: Commit** (`phone: the Working section, and Waiting's screenshots`).

### Task 9: The docs

**Files:**

- Modify: `docs/phone-app.md` ("Waiting", "The stand-in Mac")
- Modify: `docs/design/phone.md` ("The records": `Ask` gains `effect`, `Mac`'s status gains `activity`; "Waiting and
  History": snoozes over Waiting; "The next build": item 6 points to the new note and says it is built)
- Modify: `docs/design/phone-waiting.md` (Status: built, with this plan's link)

- [ ] **Step 1: Write them.**
  - **The guide's Waiting section** says what you see, in the guide's voice: the cards and their buttons; the fold;
    snooze and its three choices; Snoozed and Wake now; the Working list and its three "waits" words; the "Back"
    notification.
  - **The stand-in section** lists `send --effect TEXT` and `mac-report --scenario working`. It says a request with
    an effect needs the `effect` field deployed first (the CloudKit Console, "Deploy Schema Changes", as for any new
    field).
  - Grep the docs for "Waiting" sentences that the new screen makes wrong ("a section per Mac", "Nothing waiting",
    "1 request") and fix them.

- [ ] **Step 2: Check.** `uv run mkdocs build --strict`, `uv run python tools/check_links.py`, `uv run typos docs`
  pass.

- [ ] **Step 3: Commit** (`docs: the phone's new Waiting screen`).

### Task 10: The owner's steps, and the build on the phone (the controller, never a worker)

- [ ] **Step 1: Stop for the owner.** Ask the owner to deploy the new field: in the CloudKit Console, the app's
  container, Development, Schema, Record Types, `Ask`, add the field `effect` (String), save, then "Deploy Schema
  Changes" to Production. Wait for their "done". (The build can be made before this; only `send --effect` needs
  it.)
- [ ] **Step 2: With the owner's go-ahead,** upload a TestFlight build the way the last one went (`phone/build.sh
  upload` through the owner's environment wrapper, from a clean detached worktree of the branch's head).
- [ ] **Step 3: Send the phone something to show.** From the stand-in Mac: two requests with `--effect` and one
  choice without one, then `mac-report --scenario working`.
- [ ] **Step 4: The owner checks on the phone.** They check the screen, light and dark. They snooze one request
  until it comes back (with the "Back" notification), answer one from its card, and check that Siri's "What does
  bosun need" leaves the snoozed one out.
- [ ] **Step 5:** The pull request, with the owner's go-ahead, through the merge queue as before.
