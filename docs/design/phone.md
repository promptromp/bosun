# Design note: the phone app

bosun asks you things: an approval, which of two ways to go, a question only you can answer. Today it asks in a
terminal window or a chat, which you see only at the Mac. This adds an iPhone app that puts the question on your
Lock Screen in about a second, through your own iCloud account, and brings the answer back as fast: by a
notification button, from a Lock Screen card, by voice or by typing.

Status: a proof of concept showed the path on a real iPhone with AirPods; its design as an everyday app (the
"companion MVP") was approved on 2026-12-02 and its TestFlight builds passed their checks on a device on 2026-12-03.
The app then moved into this repository under `phone/` ([plan](../plans/phone-app.md)), with every identifier
taken from `app/publisher.json`. The relay, the Mac helper that carries requests, answers and commands between iCloud and bosun, is built on the phone's side ([the phone relay](phone-relay.md)); bosun's own side of it is not. The guide is
[The phone app](../phone-app.md).

## Why

- **Answering bosun is the main job.** Most answers are one tap on the Lock Screen; the app is for the harder ones
  (a choice among options, a spoken or typed answer) and for seeing what waits and what was answered.
- **Seeing and steering each Mac** is the second: its schedule, its agents and their versions, bosun's version, and
  start, stop and update, through commands bosun already has.
- **Nothing in between.** Each person's requests live in their own private iCloud database. There is no server of
  bosun's and no push key to keep.

## Goals

1. Four tabs, shown as icons: **Waiting**, **History**, **Macs**, **Settings**. The screens the proof of concept was
   tested with stay, in a hidden fifth tab, **Diagnostics**, in every build.
2. bosun's knot as the app icon and as the card's one-colour glyph.
3. Answer buttons that never overflow, at every text size.
4. Answering in one place clears the other: a request's notifications go when it is answered anywhere.
5. An optional card mode: while the Lock Screen card shows, it alerts and the notification stays quiet.
6. The Macs tab: each Mac's reported status, and controls that send it commands.
7. The pure logic (record formats, decisions, matching, state) in a tested core, apart from SwiftUI, ActivityKit
   and CloudKit calls.

## Non-goals

- **bosun's Mac side**: the helper bosun would ship to send requests and run commands, `bosun phone ...`, the
  watchdog as a sender, and phone answers counting as approvals. That is the next project.
- **Syncing from bosun's ledger.** Later, what the phone shows should come from the ledger. For now the phone keeps
  its own bounded History, and nothing may make that switch harder: every request, answer and command carries its
  id, and the phone's stores are caches it can rebuild.
- **The App Store**: a submission, a privacy policy, a demo mode for reviewers, testers beyond the maintainer.
- **Siri's "Reply" and communication-style notifications.** Tried, and set aside: Siri kept asking who the message
  was for. The App Shortcut phrases do that job.
- An iPad layout beyond what SwiftUI gives ([On an iPad](#on-an-ipad) is what it gives).

## Anti-goals

- **A missed request.** Nothing may make a request less likely to reach you than a plain notification. Card mode is
  off by default for this reason, and its worst case is two alerts, never none.
- **A Mac command that runs when you did not mean it**: twice, a day late after the Mac slept, or something other
  than what the sheet said.
- **Debug clutter in the default screens**: no event logs, ids, latencies or test buttons outside Diagnostics.
- **Text that runs off a button or the screen**, at any text size.

## On an iPad

The app is an iPhone and iPad app (`TARGETED_DEVICE_FAMILY` 1,2 for it and its extensions), so on an iPad it runs
as itself, not as an iPhone app scaled up and always upright. There it turns to every orientation
(`UISupportedInterfaceOrientations~ipad`) and takes the size of its window in Stage Manager and Split View; the
iPhone stays upright (`UISupportedInterfaceOrientations`). It keeps one window at a time
(`UIApplicationSupportsMultipleScenes` off): each window would hold its own `PhoneModel`, a second copy of what is
waiting with its own fetches, and a card link opens in whichever window `AppRouter` reaches. The layout is SwiftUI's
own at every width, but for a card's answers, which stack in a narrow window rather than cut the main one
([the Waiting screen's design note](phone-waiting.md)). The UI tests turn an iPad (`OrientationUITests`) and stand
in for the narrowest window, 320 points, with `-bosunWidth 320`, since the Simulator cannot resize one. The whole
suite runs on an iPhone and on an iPad: the tests reach the tabs through `TabItems.swift` (the iPad's floating bar
has no tab bar, only buttons named by their symbols) and sample a sheet's ground inside the sheet, which an iPad
centres.

## The records

Everything lives in the private database of one iCloud container. Six record types:

| Record | Zone | Written by | What it holds |
|---|---|---|---|
| `Ask` | `Asks` (a custom zone) | the Mac | A request: its id, title, body, window, variant (`active`, `timeSensitive`, `passive`, ...), category, when it was sent, `meta` (below) and `effect`, an optional line (at most 300 characters) that says what answering sets off; it is not in `meta` nor in the push, so older builds ignore it; and `subtitle`, a proposal's one line under its title, what it is about (at most 200 characters, written only when there is one); and `command`, a long Bash command bosun sent whole (at most 10,000 characters, written only for one; [Long commands](phone-relay.md#long-commands)) |
| `Answer` | default | the phone | The request's id, the text, how it was given (`via`: `action-approve`, `live-deny`, `in-app-voice`, `shortcut-answer`, `in-app-command` (a long command's page, the only answer the relay runs for one), ...), the Mac's name, whether the phone was locked |
| `Event` | default | the phone | A line of the phone's log (name, detail, source), which the relay's Diagnostics line and the stand-in's `watch` show |
| `Mac` | default | the Mac | One per Mac (`mac-<name>`): its name, when it reported, and `status`, a versioned JSON of bosun's version, an update, running and since, the schedule, the windows, `activity` (per window: its state, a short "doing" line and since when; added without a new `MacStatus` version), each agent's version and outdated windows, the requests it closed in the last 24 hours, and the phone answers that missed (`missed`, the relay's) |
| `Closes` | default | the Mac | One per Mac (`closes-<name>`): its name, when it was saved (`savedAt`), and `closed`, a JSON map of the requests it closed in the last 24 hours to when each closed: the same ids as the `Mac` record's list. Saved only when that set changes, so that its silent push means a close ([below](#when-a-request-is-closed-at-the-mac)) |
| `Command` | default | the phone, then the Mac | One per control (`cmd-<id>`): the action and its arguments, when it was asked; the Mac sets its state (requested, running, done, failed, expired), a one-line result and when it finished |

The record types and their indexes are in `phone/CloudKit/schema.ckdb`. A new type or index is made in the
Development environment and deployed to Production in the CloudKit Console, by hand: TestFlight builds use
Production. So is a new kind of subscription: Production refuses to create one until a Development build has
created it once (the relay's `subscribe --kind`, or the app run from Xcode) and the schema is deployed.

**Before the next relay is installed** (one pass in the CloudKit Console, then one deploy): in Development, the
record type `Closes` with `deployment` (String), `savedAt` (Date/Time) and `closed` (String) and a Queryable index on
`recordName`; the field `subtitle` (String) on `Ask`; then `bosun-closes-silent-v1` created once from a Development
build; then Deploy Schema Changes to Production (deploy even if it shows no changes, which still carries the
subscription). A relay that saves a `Closes` record or an `Ask` with a `subtitle` before that fails those saves.

**Before a relay with long commands is installed:** the field `command` (String) on `Ask` in Development, then Deploy
Schema Changes to Production. A relay that saves a long command before that fails that save, and the request never
reaches the phone, which is worse than the "Needs you at the Mac" card an older relay gives it.

**Why only requests are in a custom zone.** The database subscription that alerts fires for any change in any
custom zone. So only `Ask` records go there, and everything that must not alert (answers, the phone's log, Mac
status, commands, closes) goes in the default zone. For the same reason a request is never edited after it is sent:
a Mac closes a request by listing its id in its own `Mac` and `Closes` records.

**Why `meta`.** A CloudKit push carries at most three of the record's fields. The notification needs more (the
variant, the window, the category, the Mac's name, a choice's options and recommendation), so they travel packed
in one field, `meta`, with a version in front (`v2|...`, and `v4|...` only for a choice, which an older build shows
as a plain approval). The notification service extension fetches the record when `meta` is missing.

## The subscriptions

| Subscription | Kind | Registered | What it does |
|---|---|---|---|
| `bosun-db-v1` | database | at every launch | A plain "bosun needs you" alert with mutable content; the notification service extension rewrites it with the Mac and window as the sender, the title, the buttons for the request's kind, and its interruption level; quietly when the request came late or nothing new was behind the push ([A request that comes late](#a-request-that-comes-late)) |
| `bosun-zone-asks-v1` | the `Asks` zone | at launch, only if the database one is refused | The same |
| `bosun-ask-silent-asks-v1` | silent, the `Asks` zone | at every launch | A content-available push with no alert, which wakes the app to update the card |
| `bosun-ask-silent-v1` | silent, no zone | by hand only (Diagnostics, or the relay's test commands) | The older silent push; whether it covers the `Asks` zone was never established |
| `bosun-closes-silent-v1` | silent, query on `Closes`, no zone | at every launch | A content-available push with no alert when a Mac's `Closes` record is created or changed, which wakes the app to take what the Mac closed off the card and out of Notification Center |
| `bosun-ask-created-v1` | query | never (retired) | Its alert used localization keys, and iOS discards every change the extension makes to such an alert. The relay's test commands can still delete it |

Registering a subscription that exists is harmless, so the app does it at every launch, background launches
included. The closes subscription is a query subscription with no zone, which Apple's `CKSubscription.h` says
covers the whole database; a database subscription would not do, since the default zone takes no part in those.
What a device has shown is less: the retired `bosun-ask-created-v1`, a query subscription with no zone on records
then in the default zone, sent its alert on creation. A silent push on an update of a default-zone record is
unproven, and it is the closes push's usual case, since each Mac has one `Closes` record and every close after the
first changes it: it is the first check on the device ([the next build](#the-next-build)). The relay polls rather than subscribing: pushes to Macs are reported unreliable.

## The Lock Screen card and card mode

The card is a Live Activity. Two facts from the proof of concept shape it:

- **Only the app changes the card.** The notification service extension cannot see it. The card changes when the
  app runs: at launch, after a notification button, on coming to the foreground, or when a silent push wakes it (a
  new request's, or a Mac's closes). iOS rations those wake-ups and never wakes an app the user swiped closed.
- **Only the app in the foreground, or an App Intent, starts the card** (the "Show bosun card" phrase, or a Shortcuts
  automation each morning). It lasts 8 hours, and up to 4 more on the Lock Screen. A start from the background, a
  silent push's wake included, is refused (`ActivityAuthorizationError.visibility`). The one way around it is
  push-to-start, an APNs push of type `liveactivity` from a sender of our own with a `.p8` key: CloudKit's
  subscriptions cannot send one. Set aside: the relay could send it, which puts a push key on the Mac.

**When a card starts.** Settings' "Show the card" (`CardSwitches.card`, on by default) is a setting, not a mirror of
the card: off, no card starts, the "Show bosun card" intent included (it says the card is off); on, the switch starts
a card at once, idle when nothing waits. With the switch on, a card also starts by itself (`CardResume`) whenever the
app is in the foreground with no live card: on coming to the foreground (a tapped notification included) and when a
silent push arrives while the app is in front (`la-update path=bg-active`). It starts only for a request sent after
everything a card has shown (`CardShownStore`, the newest shown request's time, advanced by every process that sets
the card). iOS does not tell a swipe from an expiry (both read `dismissed`), so the rule is the same for both: a swipe
means "not now", and the next new request brings the card back. The card is not ended when nothing waits, though
Apple's guidance is to end a Live Activity when its task ends: an idle card is the only way a request can reach the
Lock Screen card while the app is closed, since a live card can be updated from the background and a new one cannot
be started there.

The card shows the newest request still waiting (past a [notice](#notices)). Answered stays answered while its request waits, and for a minute
after (below): every way of answering records the answer before the card changes, and a refresh reads the card as the later of what iOS reports and what the phone last set.
After an answer, with more waiting, the card offers Next.

**The card follows Waiting** (task:2026-12-16/tk4npc). The owner saw a card keep a decision that had closed at the Mac
and left the app's list. From the code (the phone's log was not read): an answered card (its answer "Not sent yet",
then sent) stayed "Answered" for good, since only a waiting card moved off a request that had left Waiting; and
nothing brought the card up to date after the app's own read of the Macs (the foreground refresh can run before it).
Now:

- an answered card (or one handled at the Mac) whose request has left Waiting keeps saying so for
  `CardPlan.answeredKept` (60 s) after its last change, then shows the newest request still waiting, or goes idle
  ("Nothing needs you"); a request whose answer is not sent yet or missed is still in Waiting and stays;
- whenever the list the app shows changes, the card's own refresh runs (`la-update path=list`, with no fetch), and
  once more after `answeredKept`. It reads the stores the list was made from (the cached requests, the Macs' closes,
  History), not the list in memory, which can be older than the card after the app was suspended.

The card still goes idle, not away, when nothing waits (the owner's choice, decision 5z6kvx): ended, it could not
come back from the background for the next request.

**A button on a card that has moved on is never silent** (task:2026-12-14/yfcxr4). A button runs in the app's process
(a `LiveActivityIntent`); before it answers, it reads the newest requests and the Macs' closes for about a second
(`knownAsks(fetch: 1)`), then `CardControl.staleness` decides, and every refusal changes what the card shows, as
WidgetKit's guidance for an interactive widget asks ("update your widget with the result of the interaction"):

| The card's request | What the press does | What the card shows after |
| --- | --- | --- |
| Still waiting, the newest | answers it | Answered (or Not sent yet), with Next when more wait |
| Left Waiting: closed at its Mac, dismissed or expired (`CardHandled.place`) | answers nothing | "Already handled at the Mac", "Already dismissed on this phone" or "Expired: no longer waiting", in the answered layout (chip "handled", Next when more wait), never the next request's Approve under the finger |
| Answered on this phone already | answers nothing | Answered |
| Not the newest of its Mac | answers nothing | the newer request, waiting |
| Not what the card shows now (iOS drew an older state) | answers nothing | the card's state drawn again |
| An ended card (no live activity; ended cards go at once, `.immediate`) | answers nothing for a request answered here or closed at its Mac | nothing to draw: the card is gone |

For a proposal or decision, "Already handled at the Mac" says what settled it when its Mac's status lists it:
"Approved at the Mac, 09:24", "Rejected on another device, 09:24" or "Answered at the Mac, 09:21: 6b"
(task:2026-12-14/6km46j, [the relay's note](phone-relay.md#what-settled-a-request-task2026-12-146km46j)); History
shows the same line under such a request. So does a window's own question or permission, when its window's agent
records how it was answered (Claude Code: "Allowed at the Mac, 09:24", "Denied at the Mac, 09:24", "Answered at the
Mac, 09:21: Banana"; task:2026-12-14/pn02be).

**An answer that came after its Mac closed the request says so.** A press that lands before the phone learned of the
close sends its answer, and the card says Answered. The relay used to file such an answer away without a word, since
it reads answers only for open requests. It now also reads answers to requests closed in the last ten minutes
(`RelayAsks.lateWatch`), records the first as `late` (never run: bosun would not take it), lists it in the `Mac`
record's `missed`, and once that record is saved, saves the `Closes` record again (the same set, a new `savedAt`:
`RelayAsks.lateClosesDue`), so the closes push wakes the phone. The refresh then turns the card's "Answered" into
"Already handled at the Mac" (`CardHandled.late`, with what settled it when the Mac says), and History says under
the answer that it was not used. A late
word never brings the request back to Waiting: it is closed. The ten minutes cost the relay its fast answer polling
for that long after every close; an answer that left the outbox later still than that is not caught.

### When a request is closed at the Mac

A request answered at the Mac (or gone from its window some other way) leaves the card and Notification Center
without the app being opened. The relay keeps its closed list (`state.closed`, 24 hours) and, in the same pass that
changes it, saves the Mac's `Closes` record before the `Mac` record (`RelayAsks.closesDue`: only when a request
joined the set or left it before its 24 hours; the 5-minute heartbeat and an id aging out never save it, and a
failed save waits for the next report). Its silent push (`bosun-closes-silent-v1`) wakes the app in the background,
which:

- reads the Macs' `Mac` and `Closes` records, and the pushed record by its id (a query can lag behind a save);
- writes the closed map whole (`ClosedSources.store`: per Mac, the newer of its two records; a `Closes` record
  newer than the `Mac` record wins, the other way round the `Mac` record does, and an older relay's Mac with no
  `Closes` record keeps its list), the same rule as the app's own read of the Macs;
- removes the closed requests' delivered notifications;
- moves the card off a closed request, to the next one waiting or idle, through the card's own refresh
  (`la-update path=closes`);
- tells iOS what it found (new data, no data, failed) within 20 seconds.

Every other background refresh of the card reads the closes too: a launch, a notification response or a card
button (the card's refresh), the new-request push (`path=bg`, beside the record's fetch) and the notification
service extension (`nse-closes`: beside its alert's work, never holding the alert, and best effort, since iOS may end
the extension once the alert is out). So a closes push that never came is made up by the next of these. A request
that leaves Waiting any other way (dismissed, expired) moves the card on in the same way.

The limits are iOS's: a silent push is low priority and iOS delivers it when it chooses, usually within seconds
on a charged phone in use, later in Low Power Mode or on a low battery, and several in a burst may arrive as one.
It never reaches an app the user swiped closed. Otherwise the card catches up when the app next runs. The way
around them is an APNs push of type `liveactivity` that updates the card itself, which needs a push key on the Mac
(set aside, as for push-to-start).

**Card mode** ("Quiet notifications while it shows", off by default) gives one alert per request, not two. The
rule, in `CardMode` (`phone/Shared/Codec/CardMode.swift`):

- Only a request read explicitly as ordinary (`active`) is ever quietened. A time-sensitive request always alerts,
  card or not: a quiet notification is neither read aloud on AirPods nor let through a Focus, and an urgent request
  must not depend on iOS waking the app. An unknown variant (from a newer Mac) alerts too.
- The card counts as showing only within its 8 hours and if the app saw it in the last hour.
- Whoever claims the request first alerts. The claim is a file per request in the App Group, made by a hard link,
  which exactly one process can win. The notification service extension waits up to 3 seconds for the card's
  alert; it delivers quietly only when the card won the claim and its alerting update finished. A claim still
  pending, a claim error or an update cut short all leave the notification alerting.

So the worst case is two alerts, never none. On the device, the one ordinary request sent with card mode on got its
wake-up 32 seconds late, so the notification alerted after its 3-second wait, as designed. The quiet path is not
yet proven on a device (see [the next build](#the-next-build)).

### A request that comes late

A request can reach the phone hours after its `sentAt`: the relay just started, or the Mac slept. On 2026-12-05
the relay created two proposals whose `sentAt` was their `proposed_at`, 6¾ hours back. The extension dropped both
as stale (a 10-minute limit), so it found nothing new and showed the loud generic "bosun needs you", and the app's
background path alerted the card for both. The owner's decision: a late request arrives quietly, with its real text.

- **Late** is more than 10 minutes past `sentAt` at receipt (`Lateness`, `phone/Shared/Codec/Lateness.swift`); an
  unknown `sentAt` is not late.
- **How a push is delivered** is one pure rule, `Delivery.of`: a request in time alerts as its variant says; a late
  one gets its own title and buttons, passive with no sound (`nse-late`), skipping card mode's claim and wait; a
  push with nothing new behind it (coalesced, or its request already shown) shows the generic text quietly
  (`nse-quiet`); only a fetch that failed or timed out keeps the loud generic alert, since a real request may be
  behind it.
- **The card** updates without alerting: `CardClaimFacts.late` keeps `cardShouldClaim` false.
- **A backlog never bursts:** the zone fetch keeps pending requests of any age and drops only those that have left
  Waiting (`PendingPick.take` with `WaitingSet.isGone`). A fresh request is still taken first, and each later push
  takes one more, quietly.
- **In front**, the app shows a passive notification only in Notification Center, with no banner or sound.

A late time-sensitive request is quiet too, and in front every passive notification (snoozed and passive-variant
ones included) goes only to Notification Center: the owner's choices (2026-12-05).

Left as it is: a notification with nothing new is still shown, quietly, with the generic text. Hiding it needs the
`com.apple.developer.usernotifications.filtering` entitlement, which Apple grants on request; the owner asked for it
on 2026-12-05. Once granted, the extension delivers an empty content for nothing new and it is not shown.

## Waiting and History

One rule (`WaitingRule`) decides what is waiting, and the Waiting tab, its badge, the card and Siri's "What does
bosun need" all use it. A request has left Waiting when any of these holds:

- it is in History, or it was answered on this phone;
- it was answered on another device signed in to the same Apple ID: each fetch also reads the day's `Answer`
  records, and an answer the phone has not seen moves its request to History with the answer's own time and way,
  and clears its notifications;
- its Mac lists it as closed;
- it is older than 24 hours.

Every reader fetches the requests of the last 25 hours, an hour past the limit, so that a request just past 24
hours is fetched once more and filed in History as expired. That record (`history.json`, what Waiting, the card and
the extensions read) keeps 30 days, at most 500 entries, oldest dropped first, each keyed by the request's id.
Requests that expired before it began (the proof of concept's test requests) get no entry there.

History itself shows its own store (`history-archive.json`, only the app writes it): a year and 5,000 entries, each
with the request's text, so its page still shows the body once the request is past Waiting's fetch (the projects
plan's D3, decision 12). It takes in the record's entries, and reads the `Ask` records of both zones itself, newest
first, 200 a page per zone, with the unfiltered query Production already serves: when History opens or is pulled
down, down to what it read last time (the first time, one page), and **Show older** one stretch further, until nothing
older is left or the records are past a year. What it has read is one stretch with no gap (`HistoryCoverage`); a
read that has not come down to it joins nothing yet. It files only requests past their day, so it never holds one
Waiting still counts, and Waiting never reads it. One the phone saw no outcome of is "not answered here"
(`Outcome.ended`): answered at its Mac, closed or expired, which the phone cannot tell after the Macs' closed lists
(a day) have let it go; an outcome the phone saw replaces it. Both files are read one entry at a time: one this
build cannot read is left out, not the file. Entries carry `project`, `window` and `agent`, all optional; the Mac
sends none of `project` or `agent` yet (D1, D2), so they are nil and History's "Other" for now.

**An answer that missed brings its request back.** The relay lists in its Mac record's `missed` each phone answer it
ran that typed nothing, or may not have, with its word for why (`gone`, `refused`, `nothingTyped` or `unknown`;
[the relay's note](phone-relay.md)), or never ran because its request was already closed (`late`, [above](#the-lock-screen-card-and-card-mode)). While its Mac still waits on such a request (not closed there,
not past 24 hours) and it was not dismissed or filed otherwise on this phone, `WaitingRule` returns it to Waiting,
whoever answered it, with `Ask.missed` set. `needsMac` is true for it, so every reader treats it as a request at the
Mac: no answer button in the app, the notification, the card or Siri, since the relay types only one answer per
request. The card's line says why and where to go: "Check it at the Mac" where bosun stopped on a changed screen
(it may have pressed a key) or can't tell, "Answer it at the Mac" where it typed nothing. History keeps the answer,
the first outcome winning, with the reason under it while the Mac lists it. The Mac record has no push, so after an
answer in the app the app reads the Macs again at 5, 15, 30, 55 and 90 seconds, until the request is closed or
missed; an answer from a notification, the card or Siri shows its miss when the app next reads the Macs. The app
keeps the Macs' `missed` in the App Group (`missed-asks.json`) beside their closed lists, for the card and Siri.

**An answer counts once it is sent.** An answer is filed at once (AnsweredAsks, History) and written to the outbox
(one file per record in the App Group, `Outbox`), which `Recorder.upload` empties as each record is saved to iCloud.
While an answer is still there and its upload is not running in this process (`Outbox.sending`: an answer that goes
at once never shows as unsent), `WaitingRecords.unsent` (from `OutboxRule.unsent`: the last answer queued for a
request, never a proposal's note) keeps its request in Waiting with `Ask.unsent` set: not closed by its Mac, not past
24 hours, not dismissed or filed otherwise. `takesAnswer` is false for it, so no reader offers a second answer (the
relay acts on the first); the row and the page say "Not sent yet" with what was answered and a Send now, which sends
the outbox again. The card (`CardState.unsent`) says "Not sent yet: approve" in amber, and `CardPlan` neither starts
with such a request, moves to it on Next nor counts it in "N more waiting"; after each upload `CardControl.markSent`
sets it from the outbox ("Answered" once the answer went, "Not sent yet" if not), and any refresh does the same. History keeps the answer with "Not sent yet" under it. The
outbox is sent again at launch and each time the app comes to the front (`OutboxRetry`), answers first
(`OutboxRule.order`); an upload that succeeded sends what earlier ones left. A failed answer upload queues an
`upload-failed` event, which reaches the Mac with the next upload that goes; a failed event upload is only logged on
the phone. An answer whose outbox file could not be written is not recorded as answered (`enqueue-failed` in the
phone's log): only the caller's upload sends it, and its request stays answerable until its Mac closes it. A retry
skips the records this process is sending, so none goes twice at once.

**A save says how it ended** (task:2026-12-15/x89grr, after task:2026-12-15/3y86zh found Send now silent while an
iOS update left iCloud's saves stalled). Each save of an outbox record has a timeout of 30 seconds
(`OutboxSend.timed`, `SendFailure.timeout`); before, a save iCloud never answered left Send now hanging, its record in
flight for the life of the process. The in-flight set keeps when each save started, and one older than the timeout
no longer counts (`OutboxSend.busy`). A failed save is a `SendFailure`: its kind from the CloudKit code
(`SendFailure.from`, over `StoreError.from` as the relay reads it, plus the storage quota), a sentence for the person
(`reason`) and a tag for the Mac (`timeout`, `network`, `throttled`, `no-account`, `quota`, `ck-<code>`). The last one
is kept in the App Group (`LastSendFailureStore`, cleared once an answer goes), whichever process failed, and the
unsent requests carry it (`WaitingRecords.unsentTry`, `Ask.unsentTry`): their line says why, and while Send now runs,
"Sending…", with the button waiting. A retry stops at the first failure that would stop the rest (a timeout, the
network, the account, the quota; not one record refused), so Send now ends within one timeout. A failed retry leaves
the Mac an `outbox-flush … error=<tag>` Event, queued for the next upload that goes, once per tag an hour
(`SendFailureNotes`; before, once per launch, and none from Send now). Diagnostics' Status shows `outboxInFlight` and
`outboxLastError`, and its Retry outbox caption the reason. It asks iOS and iCloud side by side, each for 10 seconds at
most (`StatusAnswer`): one that doesn't answer leaves "no answer within 10 s" on its line, never an empty page. The Lock
Screen card is unchanged: it still says "Not
sent yet". Below the Status rows, Send diagnostics sends all of it to the orchestrator, with Share and Copy when that
fails ([phone-relay.md](phone-relay.md#diagnostics-from-the-phone-task2026-12-16jwtfnb)). Before (task:2026-12-12/3skyc8), the request left Waiting at the answer, and an upload that never finished
left nothing on the phone or the Mac to say so.

**Snoozes sit over the rule.** A snoozed request is still waiting: `WaitingRule` does not change. A separate pure
step (`Snoozes`) takes the snoozed ones out of what the Waiting tab shows and counts, the badge, the card and Next,
and what Siri reads and "Approve in bosun" and "Answer in bosun" act on. They live on the phone in the App Group
(`snoozes.json`, keyed by the request's id), and a snooze ends before the request expires. A notification button
or a card that still shows a snoozed request answers it. The "Back" notice that ends a snooze is passive with no
sound, and a snoozed request's re-delivered push stays off the Lock Screen card and arrives quietly. The screen is
described in [its own note](phone-waiting.md).

## Mac commands

The controls are a closed list. Each action maps to exactly one command line on the Mac:

| Action | Arguments | Runs |
|---|---|---|
| `schedule` | any of `BOSUN_DAYS`, `BOSUN_START_TIME`, `BOSUN_AWAKE_UNTIL`, `BOSUN_START_AT_LOGIN` | `bosun settings set K=V... --json` |
| `refresh` | none | `bosun refresh` |
| `update` | none | `bosun update --yes` |
| `start` | none | `bosun morning --now --background` |
| `stop` | `letFinish` | `bosun quit --let-finish` or `--stop-now` |
| `message` | `window`, `text` | `bosun send --no-item <window> -`, the text on standard input |

The rules (`CommandRules`, `CommandTable`):

- **The phone** shows what will run, asks for Face ID, writes the command, and follows its state while the sheet
  is open.
- **Expiry.** The Mac runs a command only if it is at most 60 minutes old when it sees it, by iCloud's creation
  date of the record, not the phone's clock. An older one is marked expired and never runs.
- **Exactly once.** The Mac acts only on `requested` commands, and sets `running` with a save that fails if the
  record changed since it read it, before it runs anything.
- **Unknown actions or arguments** are marked failed with the reason, never run.
- **A wake that needs the Mac's password.** Changing the days or the start time moves the Mac's wake, which needs
  `sudo`. With the wake helper (`bosun settings allow-wake`, once in Terminal; [the
  design](control-panel.md#the-wake-without-a-password)) it needs no password, and the Mac reports so. When the Mac
  reports that it would ask for a password, the phone says so, naming that command, and offers only the other two
  schedule settings. The days and the start time still show whole, with a lock: an on day teal, an off day an outline
  (`ReadableButtonStyle`, since the system's disabled style greyed fill and letters alike). A refusal that comes anyway
  (a report older than the Mac's settings) says why: for a `schedule` that exits 1, the relay keeps the reason from
  `bosun settings set --json`'s error object on standard output (`{"contract": 1, "error": ...}`, bosun's own words,
  one line, at most 300 characters) instead of "bosun refused the setting"; never its standard error.
- **Schedule's Edit** (task:2026-12-07/gmqk1t). The page shows the schedule as reported, never a draft. Edit, in the
  section's heading, opens an editor (`ScheduleEditSheet`) over a pure draft (`ScheduleDraft`, in the codec): the days
  and the two times, starting from the report, with what the Mac's report lets change. Review sends one `schedule`
  command with only the keys that changed and may change, so a key the password locks is never sent, and opens the
  command sheet as every other control does: the sentence, the command line, Face ID, then where it stands. Close there
  closes the editor too. There is no Edit while the Mac has reported no schedule. Start at login stays a switch on the
  page, as before.

A `message` takes only `window` and `text`. The text is at most 2,000 characters, not empty, and doesn't start with
`/` after leading white space, since an agent would run that as its own command. `update` is started detached, in its
own session, and its result is `update started`. So is a `stop` with `letFinish` true, since the quit can wait up to
10 minutes for windows: its result is `stop started`, and the Mac record's `running` shows bosun stopping.

The relay ([design](phone-relay.md)) applies these rules and runs the command lines. Its test command `serve-commands
--dry-run` marks each command done with "would run: ...", and starts no process.

## Answers: unlock first, and what only the Mac answers

- **Every answer needs the phone unlocked:** a notification's actions, the Lock Screen card's buttons, Siri's App
  Intents and Siri's message reply. Reading what waits, and hearing it, still work while locked. The Siri setting
  "Approve by voice needs Face ID" therefore behaves like a plain approve, since iOS unlocks first; it is kept in
  the app for now.
- **Compose by voice asks for Face ID every time** ("Tell bosun", `ComposeBosunIntent`), on top of the unlock, as
  the compose sheet's Send does: bosun files a composed task as accepted on the strength of it. Nothing is sent
  without Face ID confirming in that run (`VoiceCompose.next`). If Face ID can't show from Siri's background run
  (`LAError.notInteractive`, or the system ends it), the intent asks once more with the app in front
  (`continueInForeground`, iOS 26 and later, where Siri can bring the app there); otherwise it sends nothing and says
  to send it from compose. It sends through the app's one `ComposeModel`, so a compose said to Siri while the app
  runs is the same From you row, and neither writes `composes.json` over the other.
- **`ASK_AT_MAC`** is the category of a request that only the Mac can answer, the agent's own dialog: Claude Code's,
  Codex's or agy's, and for now an orchestrator proposal that waits for your approval ([phone
  relay](phone-relay.md#proposals-on-the-phone)). A request whose phone answer missed (`Ask.missed`,
  [above](#waiting-and-history)) keeps its own category but is treated the same (`needsMac`). The phone shows "Needs
  you at the Mac", with no answer button in the app, the notification, the card or Siri. A notice (below) has the
  category too, but not the words.

### Notices

A notice tells you something and asks nothing. bosun sends one kind, "Approval in the wrong window" ([phone
relay](phone-relay.md)), as a dialog of the category `ASK_AT_MAC`, so an older app shows it and no app answers it. Its
card used to say "Needs you at the Mac", which was wrong: the items it counts can be answered on the phone
(task:2026-12-30/ht4qwt). The phone knows a notice by its id, which starts with `notice:` (`Notice`), as it knows a
proposal, because the notification and the Lock Screen card have only the id.

- **Nothing answers it.** `Ask.needsMac` stays true for it, which is what every path that answers checks. Only the
  words differ.
- **Its card** has all of bosun's words (which words, which window, how many wait), "For your information" where another
  card has its buttons, and a quiet rail, not the amber one. Snooze and Dismiss are there as on any card. It still
  counts under "Needs you", since the items it speaks of do need you.
- **Its page** says there is nothing to answer on it and where the items are. The Lock Screen card says "For your
  information", and Siri, asked to approve or answer while it is all that waits, that it is only a notice.
- **It hides no request you can answer** (task:2026-12-30/rnkgy5). It is sent while items wait, so it was always the
  newest request: Siri refused to approve, the card left the request it showed, and Approve on a card drawn before it
  was refused as overtaken. Now one rule, `NewestRequest.pick`, says which request is the newest for Siri (reading,
  approving, answering, a message), a new card, a card brought up to date, its Next and its buttons: when the newest is
  a notice, the newest that takes an answer from the phone, and the notice only when none does. That passes over a
  request only the Mac answers too, which without a notice still comes first when it is the newest. A notice that
  arrives while such a request waits leaves the card with it, and its notification alerts as before.
- **Closed, it reads "no longer needed" in History** (`Notice.outcome`, task:2026-12-30/09rm3v), not "closed on
  <Mac>": bosun closes it once an item it counts is answered, on the phone as often as at the Mac, and the phone
  isn't told which. The Lock Screen card never says "Already handled at the Mac" of a notice: only a button's press
  or a late answer brings that line, and a notice has neither. It moves on to the next request instead.
- **A tap on its notification opens the Waiting list** (`Notice.opensWaiting`), whichever tab, page or Settings the app
  was left on; a command not sent yet closes. A sheet with something unfinished of yours (words, a voice answer, a
  schedule being edited) stays, with the list behind it, since closing it would lose that. Clearing the notification opens
  nothing, and a tap on any other request's still opens the app where it was left.

`-bosunDemoNotice` puts one in the demo, and `-bosunDemoAlert <ask id>` has a UI test tap its real notification.

## The records: who deletes what

The relay deletes records once a day, at most 200 in all per sweep: `Answer` and `Event` records older than 7 days
(by `at`) and finished commands (done, failed or expired) older than 7 days (by `requestedAt`). It never deletes an
`Ask`: a device check must first show that deleting one in the `Asks` zone doesn't set off the alerting
subscription.

Nobody deletes a `Closes` record: one per Mac, saved over, with only request ids and times. Forget leaves it, and
the relay of a Mac still running saves it again at its next close.

The phone deletes one kind: a `Mac` record, when you forget that Mac (`MacForget`, `PhoneModel.forgetMac`). Every
row offers Forget, green or grey, with a record or known only from its requests. The phone deletes every `Mac`
record whose cleaned name is the row's, and a record already gone counts as deleted. It keeps when each Mac was
forgotten in the App Group (`forgotten-macs.json`, 30 days) and hides the Mac's records and row while its newest
report and newest request are older than the forget (`MacForget.visibleRows`): a query can still return a record
just deleted, and a Mac's requests of the last day would otherwise keep its row. A Mac whose relay still runs writes
its record again with its next report (the relay saves it whole, `allKeys`, at least every 5 minutes), so only a
dead Mac stays away, and the confirmation for a green Mac says it comes back.

## Where the identifiers come from

Every identifier the app is built and signed with derives from `app/publisher.json`, the one file that may hold the
publisher's bundle id and Team ID (CLAUDE.md, "Publishing"). `phone/build.sh gen` runs `tools/phone_identity.py
xcconfig`, which writes `BUNDLE_PREFIX` (the `bundle_id`) and `DEVELOPMENT_TEAM` (the `team_id`) into the
git-ignored `phone/Config/Publisher.xcconfig`; `phone/Config/Base.xcconfig` adds fixed suffixes;
`phone/project.yml` gives them to the targets. `tests/unit/test_publisher_values.py` fails if either value
appears in any other tracked file.

| What | Identifier |
|---|---|
| The app | `<bundle_id>.phone` |
| The notification service extension | `<bundle_id>.phone.notify` |
| The Intents extension | `<bundle_id>.phone.intents` |
| The Live Activity widget | `<bundle_id>.phone.activity` |
| The UI tests | `<bundle_id>.phone.uitests` |
| The relay (once the stand-in Mac) | `<bundle_id>.probe` |
| The App Group | `group.<bundle_id>.phone` |
| The iCloud container | `iCloud.<bundle_id>.poc` |
| The CloudKit environment | `Production` |
| The team | `<team_id>` |

They are exactly the proof of concept's, so the TestFlight app installed from there keeps updating and keeps its
data. The container keeps its `.poc` name for that reason. A fork puts its own values in its `app/publisher.json`,
and can override any single id in a git-ignored `phone/Config/Local.xcconfig`, which `Base.xcconfig` reads last.

**Signing.** The archive, the upload and the relay's Developer ID build use Xcode's automatic signing with an
App Store Connect API key, whose file and ids come from three environment variables of the person who signs
([Uploading to TestFlight](../development.md#uploading-to-testflight)). The team comes only from
`Publisher.xcconfig`, and the export options plist from `tools/phone_identity.py export-options`. `phone/build.sh`
checks the variables first, names a missing one and never prints a value.

**Build numbers** are the UTC date and time, `YYYYMMDD.HHMM` with the time's leading zeros taken off (`20261203.905` at 09:05), so they rise from any branch and from `main`, and stay above
the proof of concept's, which counted commits.

## Building and checking

`phone/build.sh` builds everything ([development guide](../development.md#the-phone-app)); xcodegen makes the Xcode
project from `phone/project.yml`, so the project is never committed. The shared codec (`phone/Shared/Codec`) is a
Swift package (`phone/Package.swift`) whose tests need no Xcode project. The commit hooks run `swift format lint`,
SwiftLint (with `app/`'s limits) and `swift test` with warnings as errors for a commit that touches `phone/`. CI's
`phone` job, on macOS with Xcode 26, runs the same and the unsigned builds of the app (compiled together with its UI tests, which are not run) and the relay. The UI
tests (`phone/build.sh uitest`, in the Simulator, in demo mode) stay a local run. Every unsigned build names no
iCloud container (`BosunContainerID` empty, which `build.sh ci` checks): without the entitlement, creating a
`CKContainer` traps, and the system may start the app with no demo flag (a snapshot after a change of appearance), so
every CloudKit call checks for an empty id first.

## What is not built

- **bosun's side of the relay.** The relay is built and runs bosun's own commands, `bosun phone report|answer|relay`
  and `bosun send`, but those commands are the `bosun` window's work and are not built yet, so nothing in bosun
  sends to the phone. Its design is [the phone relay](phone-relay.md).
- **The product container.** The app still uses the proof of concept's iCloud container. A permanent container
  (and new App IDs, if they change) comes before the app goes to anyone else; nothing stored needs to carry over.
- **An upload from CI.** CI builds unsigned; TestFlight uploads are the maintainer's, from a Mac
  (`phone/build.sh upload`).
- **One Swift package of the record format**, shared by bosun.app and the phone, for when the Mac side is built.
- **CodeQL over `phone/`.** CodeQL scans the menu bar app's Swift, not the phone app's.

## The next build

From the TestFlight builds' reviews, in order:

1. **History's own source on a device** ([above](#waiting-and-history)): the Simulator's demo mode reads no iCloud.
   On the phone, open History and watch the Mac's `watch` for a `history-read-failed` note (none expected); a
   request of a few days ago that left Waiting while the app was closed shows as "not answered here", with its text
   on its page; **Show older** reaches back past 30 days and goes once nothing older is left.
2. **The card at large text sizes is taller than the Lock Screen allows.** At the largest size the app allows, the
   choice card measures about 188 points; the Lock Screen cuts a card at 160. At the default size the tallest card
   is 154.
3. **Card mode's quiet path is unproven on a device.** Watch the `card-mode` and `la-update path=bg` timings over a
   normal day before tuning the 3-second wait. **So is the card coming back** (`CardResume`): the UI tests run in
   demo mode, which skips the foreground path. On the phone, from the Mac's `watch`: swipe the card, send a request,
   open the app (`la-update path=foreground ... result=resumed started`); open it again with nothing new
   (`resume=nothing-new`); and once from a cold launch. **So is the closes push**
   ([above](#when-a-request-is-closed-at-the-mac)): with the card showing a request and the app in the background,
   answer it at the Mac; the Mac's `watch` should show `la-update path=closes ... closes=ok ... added=1` and the card
   go idle or move on within seconds, the request's notification gone. First of all a second answer at the Mac
   while that Mac's `Closes` record exists: an update, which `.firesOnRecordUpdate` must deliver, and the push's
   usual case. Then the same in Low Power Mode, and with the app swiped closed (nothing until it opens).
4. **A late request on the device** ([above](#a-request-that-comes-late)): with the relay stopped, send two
   requests, wait more than 10 minutes, start the relay. Both should arrive quietly with their own text (`nse-late`
   in the Mac's `watch`), the card update with `claim=none`, and no "bosun needs you".
5. **A lost reply when saving a command** can still lead, on one path, to a second send. **And a message to a busy
   window on the device** (with the relay and bosun of the build that brings it): tell a window that is mid-turn,
   and the sheet should end as "Delivered, it takes it when its turn ends", not "Done"; `relay.launchd.out` should
   have the command's claimed and finished lines.
6. **The iPad** (with the build that brings it): the app turns with the iPad in landscape and portrait, a card's
   buttons, History and a request's page read well in landscape, and a Stage Manager window or a narrow Split View
   resizes it with nothing cut off. An iPhone still stays upright.
7. **A recent-commands query** for a Mac's page, so that Done shows the command's result.
8. **A to-do style Waiting panel.** Built: see [the Waiting screen's design note](phone-waiting.md). It brings
   cards with what answering does, the fold, snooze and the Working list.
9. **Compose on a device** (with the bosun, relay and TestFlight builds that bring it;
   [the contract](phone-relay.md#compose-on-the-phone-task2026-12-07kyg4gd), [the guide](../phone-app.md#compose)).
   The UI tests run it in demo mode only, which skips Face ID, the CloudKit save, the conditional cancel and the
   flush when the network comes back. On the phone, from the Mac's `watch` and `relay.launchd.out`:
   - **The button:** a 56-point circle floating above the tab bar in the bottom trailing corner (task:2026-12-07/8xwv2n,
     which replaced the system's search slot of decision v1yekb: that slot drew as a fourth tab). On iOS 26 and
     later its ground is glass tinted navy (near-white in dark mode); before, a plain circle, which no Simulator here
     has shown (only an iOS 27 runtime is installed). Check its lift and legibility over the cards, light and dark,
     and that it is gone while no Mac takes compose.
   - **Send:** Face ID, the sheet closes, the row reads "filing", then the item with its pill; a compose sent with the
     Mac asleep reads "queued", and lands proposed when the Mac reads it more than an hour later.
   - **Offline:** in Airplane Mode the row reads "waiting for network"; turning the network on sends it without
     opening the sheet again (a `compose-flush` line in `watch`).
   - **Long names** (task:2026-12-08/0mtq9a): the sheet's To chip shows the Mac's own long name on one line, cut in
     the middle; From you's pill says "working" with the window under the title; both at the largest text size. The
     compose circle goes while a list scrolls down and comes back when it stops or turns back (decision trmhas).
   - **Cancel** on a queued compose, then once racing the relay's claim: the loser shows "Too late to cancel: the
     Mac took it." (`compose-cancel-lost`), and nothing runs twice.
   - **A reply** on an item: the faded bubble, then the Mac's thread with it; it never answers a Needs-you card.
   - **An older relay** (before `actions` carries `compose`): no button; **an older phone** skips compose records
     and a `cancelled` state, which its codec does not know.
10. **Schedule's Edit on a device** (with the TestFlight and relay builds that bring it): change a day and the start
    time of a Mac from its page's Edit, confirm with Face ID, and the page shows the new values once the Mac reports
    them. On a Mac whose wake needs its password, the editor offers only Awake until; after `bosun settings
    allow-wake` there, the next report offers all three. A refusal the Mac makes anyway reads "Failed: moving the
    Mac's wake needs your password: run this in Terminal, or once there: bosun settings allow-wake" with the relay of
    this build; an older relay still says "bosun refused the setting".
11. **Compose by voice on a device** ([the guide](../phone-app.md#compose-by-voice)). Nothing in the Simulator runs
    Siri or Face ID; on the phone, from the `compose-voice` lines in `watch` (`result=`, and `faceid=`, the path
    Face ID took):
    - **Face ID from Siri:** "Tell bosun", a task, then whether Face ID shows over Siri (`faceid=confirmed`) or the
      app comes forward to ask (`faceid=cannotAskHere,foreground:confirmed`, or `interrupted`). Locked first: iOS asks
      for the unlock, then Face ID again.
    - **"Tell bosun" and Messages:** the phrases for answers left out "Tell X" because Messages claimed it (build 8),
      and the app's own message handler takes "Send a message to bosun" as an answer to the newest request. Check
      that "Tell bosun" runs the shortcut, not a message; if it does not, drop the phrase and keep "New task for
      bosun".
    - **Spotlight and Shortcuts:** "New for bosun" asks for the words in a text field and sends them the same way.
    - **The errors:** no Mac that takes compose ("Update bosun on the Mac"), Airplane Mode ("Saved on this phone",
      then sent when the network is back), and words starting with `/`.
12. **Photos on a device: passed 2026-12-09** (task:2026-12-08/1amcsr). Live since the schema deploy of
    `Command.photos`, bosun 99843f9, relay 20261209.937 and TestFlight 20261209.1027. On the owner's phone: + with the
    library and the camera, up to four thumbnails, Send with photos to the Mac, a Claude Code window reading them
    without a prompt, and Edit and Send again after Airplane Mode keeping them. The live VM run (a Codex window's
    copy) was skipped by the owner's choice, since the phone's check covered a real Claude Code window. Not checked
    on a device: Cancel and an expired compose leaving no photos in iCloud, and an agy window refused.

Smaller items left for later, each to check again since some may be moot:

- **Waiting and History:** a formatter built per call, rows without combined accessibility labels, a fetch with no
  guard against an older slow one, the `via` label cut short at the largest text size in History, a day boundary an
  hour off across daylight saving time.
- **Answer layouts:** the starred row on a 375-point phone falls back to three spaced lines; a lone button takes the
  spare width; the request page mixes tint colours; a refresh that drops the open request shows a blank page.
- **The card:** a card that ended before the app began watching is missed; a refresh can idle a card for one cycle
  while an older request waits; the Dynamic Island's smallest view shows an orange knot while waiting.
- **The stores:** the App Group stores' queues are per process, so a write from another process can lose an update;
  a History write that fails is not reported; the move of a corrupt file and the closed-requests store have no test.
- **The Macs tab:** toggle titles hyphenate at the largest text size; a fast double tap on the card toggle can race;
  "No Mac yet" appears twice; a stopped Mac's line lacks "since"; day cells are narrow on a 375-point phone.
- **The relay's test commands** (the old stand-in): a few error paths are reported as the wrong kind of failure (a failed expire save as "stuck
  running", a missing per-record result as success).
- **The answers read** sorts oldest first, so at its 500 cap it would keep the oldest.
- **Snooze** (from the to-do Waiting build, [its design note](phone-waiting.md)):
  - when a snooze ends, the Lock Screen card does not bring the request back by itself;
  - tapping a "Back:" notice opens the app, not the request;
  - Siri's "message bosun" path ignores snoozes;
  - the notification service may wait for a card claim on a snoozed request's re-sent push;
  - a Wake now in the instant a snooze schedules its "Back:" notice can still leave a stray one;
  - wake and the "Back:" notice key a snooze by the request's id alone, while a snooze replaces by id and Mac;
  - a "Back:" notice that fails to schedule is not reported;
  - the app and the notification service can each read-modify-write `snoozes.json`, so one write can lose the
    other's.
- **The Waiting list:**
  - a full swipe dismisses a request without a second look;
  - VoiceOver may read a card's who, title and "what happens" twice;
  - the fold's test is written twice (`count > shown + 1` beside `WaitingFold.hidden`), and an unfolded list never
    folds again;
  - "Mac · window" is built in three places;
  - the actions sit about 14 points under the box (the spec says 15);
  - the space above Working is 12 or 21 points in two cases instead of 28;
  - Working rows are keyed by position, not by Mac and window, and are sorted by start time with no tie-break, so
    equal times can swap;
  - the durations in the Working pills only change when the list redraws;
  - the round buttons also grow at the larger sizes below the accessibility ones;
  - Working does not merge two Mac records whose names clean to the same name;
  - the palette has no Increase Contrast variant.
- **Waiting's tests:** no boundary tests for the short ages (60 s, 1 h, 1 d) or an out-of-range recommended choice;
  no test of a stale Mac's rows at the 15-minute boundary or of shown and snoozed requests in one window; no UI test
  of the accessibility-size layout, of exactly three cards, or of an empty list with snoozed requests.
