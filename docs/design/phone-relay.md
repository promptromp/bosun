# Design note: the phone relay

The phone app answers requests, but so far only a stand-in Mac has sent them. This note covers bosun's own side:

- a window waiting at a prompt shows up on the phone;
- your Approve, Deny, choice or reply reaches that window;
- the phone can send a window a message;
- later, you approve the orchestrator's proposals from the phone.

A small signed helper, the **relay**, carries records between iCloud and bosun. It only runs bosun's own commands.

Status: the relay's phone side is built (branch `phone-link`), and bosun's side is built (branch `phone-relay-mac`:
`bosun phone report|answer|relay`, phone messages, the launchd job, quit, `app remove` and `bosun doctor`). Its live
runs passed on 2026-12-05: the Mac VM's `run` part `relay` (33 checks, none failed) and a live Claude Code
`phone-answer` (22 checks, none failed), the first answer typed into a real Claude prompt. Proposals from the phone
come next. Decided with the owner:

- the first version answers prompts and sends messages; orchestrator proposals come next;
- the phone is unlocked before an answer;
- the relay is a helper of its own, kept running by launchd;
- a request waits while you are using the Mac;
- the relay keeps running after Quit;
- old records are deleted after 7 days;
- a phone message counts as your words, but never as an approval quote.

Two research reports, kept outside the repository, are behind it: "Mac link component placement" and "Mac link
build guidance". The phone app is in [its design note](phone.md).

## Why

- **The phone app exists to answer bosun,** and so far bosun sends it nothing.
- **A waiting window stalls the day.** A window that asks to run a command while you are away from the desk waits
  until you are back, and bosun pauses its check-ins meanwhile.
- **Approving and rejecting from the phone** is the point of its buttons. "Tell the bosun window to take the next
  item" should work from the phone too, by voice, with no terminal.

## Goals

1. **A Claude Code window at a permission prompt or a question appears on the phone,** with:
   - the window;
   - what is asked, in plain words;
   - what answering does;
   - the Mac's one-time choices.

   That includes the orchestrator's outward calls, which wait at a permission prompt: a Slack message, a merge, a
   push. It arrives about 10 seconds after the window starts waiting when you are away from the Mac. While you are
   using it, one the phone can answer arrives after up to 2 minutes, and one it could only send you back to the Mac
   for (`ASK_AT_MAC`) waits until you have left it (the owner's choice, 2026-12-05).
2. **The phone's answer reaches that window** only if it still waits at the same prompt. It never reaches a later
   prompt, and never arrives twice.
3. **A window takes a message from the phone,** by `bosun send`'s rules: an idle window takes it at once, a busy one
   queues it and takes it when its turn ends (the phone says "Delivered, it takes it when its turn ends"), and a
   waiting one refuses it.
4. **Start, stop, refresh, update and the schedule work from the phone,** through the commands in
   [the phone app's design note](phone.md#mac-commands). Start works while bosun is stopped or quit.
5. **The relay holds no logic of bosun's.** It runs bosun's commands, and the phone shows what `bosun phone report
   --json` prints.

## Non-goals

- **Orchestrator proposals in the first version.** They came after it, in the section "Proposals on the phone":
  shown at the Mac first, answered from the phone next.
- **The agent's own dialogs (Claude Code's, Codex's or agy's):** the auto-mode setup, sign-in and folder trust. The phone says the window needs you
  at the Mac, with no buttons. These are consent choices, and bosun never answers them. A Claude Code record that waits
  with `waitingFor` `dialog open` is such a dialog whatever calls its turn left pending, and so is an agent that has run
  30 seconds with no record, on its start screen (`bosun sessions` lists it `waiting` at `start screen`): a `dialog`,
  whose body says only that (never the screen's text, which the auto-mode setup's draft fills from local config).
- **Buttons for Codex and agy windows.** Only Claude Code windows record what they ask. agy's prompts show as
  "needs you at the Mac" until its module can read and answer them. Codex's approvals and questions reach it since
  2026-12-16 (`docs/design/prompt-answers.md`, "Codex's approvals, by keys" and "Codex's edits and questions"); its
  other dialogs read busy (`lib/codex_state.py`), so the report sees no ask.
- **Buttons for a prompt bosun can't check on the screen.** A Claude Code permission for another tool than Bash
  (Edit, Write, WebFetch, an MCP tool), or whose command was redacted or empty, is reported as a dialog
  (`AskReader.answerable`, `claude_prompts.ask_verifiable`): `bosun phone answer` could never verify its screen, so
  the phone offers no buttons. A long command the dialog wraps is matched with its rows joined by one space. So
  is a command of two lines (`a\nb`, `claude_prompts.joined`): the screen check cannot tell it from `a b` wrapped.
  That is accepted because the check only confirms that the dialog still shows this ask's command; what ties the
  answer to the call is the ask's id (the call's own id, pid and session), read again just before the first key.
  A command too long for the body is the one exception, answered through the agent's hook alone, and only while
  that hook waits (`BOSUN_PHONE_BRIDGE` on); one known only from the hook's short line, over 10,000 characters or
  with no hook waiting is still a dialog ([Long commands](#long-commands)). Such a dialog keeps its title and body,
  and says plainly that it is a permission: the title names the window and what it wants to do ("phone wants to
  read a file outside its folder", `claude_prompts.PERMISSION_TEXTS`; "outside its folder" only when the
  transcript's absolute path is outside the window's folder and its worktrees folder), and its `effect` is the
  agent reader's reason why only the Mac answers it (`AskReader.why_at_mac`, `claude_prompts.why_at_mac`, from the
  same tests that made it a dialog), which every phone build shows in place of what answering does. A card that
  read "Read in phone", a bare path and "Answer it at the Mac" was taken for a stray task (2026-12-07).
- **Pushes to the Mac.** They are reported broken on macOS, so the relay polls.
- **Other people's Macs.** Release, notarization and an install from a download come after the owner has used the
  relay for a while. The first version is built and installed from a checkout.
- **A new iCloud container or App ID.** The relay uses the stand-in's App ID and the proof of concept's container,
  until the product container replaces both ([what is not built](phone.md#what-is-not-built)).

## Anti-goals

- **An answer that lands on the wrong prompt.** Two prompts in a row in one window must never take each other's
  answer.
- **An answer bosun gives on its own.** The relay passes on your answers and nothing else. It never picks a choice,
  and never answers a dialog that isn't the agent's.
  - An ask fails closed: unless bosun knows exactly what was asked, it is a `dialog`, with no buttons.
- **"Don't ask again" from the phone.** The choice that saves a permission rule stays at the Mac. The phone offers
  only the one-time choices.
- **A relay that goes quiet and stays quiet.** It never exits on purpose. Every failure is a state it reports, shown
  by `bosun doctor`, the menu and the phone.
- **Secrets leaving the Mac.** A prompt's text, such as a command line or a path, passes through `lib/redact.py`
  before it is written to iCloud.

## Approaches

**Where the relay lives** was settled in the placement report.

- bosun.app is optional, and its Quit is a real quit.
- The check-in loop dies with `bosun stop`.
- The watchdog runs only every five minutes.

So the relay is a helper of its own, with a launchd job. On 2026-12-04 the owner's Mac showed this works: a
Developer ID copy of the stand-in, started by launchd, read the Production container.

**Where the logic lives:**

- **(A, chosen) In bosun.** `bosun phone report --json` prints the Mac record and the open asks in the phone's
  format, and `bosun phone answer` does the answering. The relay is only transport: it uploads, polls and calls
  bosun. Everything that knows a window, a prompt or an agent stays in Python, next to the code that already reads
  them (`lib/signals.py`, `lib/claude_state.py`, `lib/console_sessions.py`), with its tests.
- **(B) In the relay.** The relay would read bosun's state files and tmux itself. That puts a second reader of
  bosun's internals in Swift, and breaks the rule that the apps read only `bosun ... --json`.

**How the relay polls:**

- **(A, chosen for now) Queries on the default zone,** as the stand-in does, at the cadence below.
- **(B) Change tokens on a custom zone,** as the build guidance recommends. That is one request per poll instead of
  two.
  - The cost: the phone's alerting subscription fires on any change in any custom zone. Before answers and commands
    could move into one, the Asks-zone subscription would have to become the main alert path. That path guards
    the app's worst failure, a missed request, and it would need checking on a device.
  - B comes back if the day-long throttle test (below) shows A costs too much.

## The parts

```
 phone ──iCloud (private DB)── relay ── bosun phone report --json   (what to show)
                                    ├── bosun phone answer ...      (an answer)
                                    ├── bosun send --no-item ...    (a message)
                                    └── bosun settings/refresh/...  (the Mac commands)
```

### bosun's side: `bosun phone`

**`bosun phone report --json`** prints one object with `"contract": 1`. Its fields are only ever added to.

- **`mac`:** this Mac's `id`, `name` and `status`, the phone's `MacStatus` JSON:
  - bosun's version, the schedule, the windows and their `activity` (a window whose agent exited is there with the
    state `exited` and, in `doing`, when and with which status, and not among the windows it can send to; a phone build
    from before that state counts it as idle);
  - the agents and any update;
  - whether a wake change needs the password (no once `sudo -n` runs the wake helper's `--check` for the
    configured days and start: `bosun settings allow-wake`);
  - the display name again, as `status.name`, so that the phone shows it.
  - what settled each proposal and decision that left the report in the last day (`status.settled`: the answer,
    where, when; [What settled a request](#what-settled-a-request-task2026-12-146km46j)).

  `id` and `name` are two things:

  - **`id`** is the identifier fixed at setup (`BOSUN_DEPLOYMENT`). Every record is keyed by it: the Mac record,
    its asks, and the answers and commands routed to it. It is cleaned the way the phone's `Deployment.clean`
    cleans it, and renaming a Mac never changes it, so renaming never splits the Mac's records on the phone.
  - **`name`** is the display name (`BOSUN_MAC_NAME`). The phone shows it for the Mac, in headers, requests, the
    Mac page and the sentences about its commands, and guesses a name from the id when there is none.

  The relay keys by `id`, and by the cleaned `name` when `id` is missing or blank (today's bosun sends none, and
  its name is the identifier). When neither is set the key is `default`. `status.name` is optional and a
  blank one counts as missing, so an older Mac record still decodes (`MacStatus.currentVersion` stays 1). Both
  the id and the shown name are cut to 40 characters.

  The one cleaning rule is the test vector `phone/Tests/CodecTests/Fixtures/deployment-clean.json`, a list of
  `{"in": ..., "out": ...}` pairs. The phone's tests run it against `Deployment.clean`, and bosun's tests run the
  same file against its own cleaning, so the two sides cannot drift.

  Cleaning keeps any letters, but an iCloud record name doesn't: it must be printable ASCII with no spaces, at
  most 255 bytes, and not start with `_`. The relay checks the id, and the Mac record's name `mac-<id>`, before
  it makes any record. An id that fails makes the relay `misconfigured` ("this Mac's id can't name an iCloud
  record: use letters, digits, - and _"), and nothing is saved or polled for that Mac. An ask whose id fails is
  dropped with one `lastError` line. The rule is the second vector,
  `phone/Tests/CodecTests/Fixtures/record-name.json`, a list of `{"in": ..., "valid": ...}` pairs of Mac ids,
  so bosun's setup can refuse an id the relay would refuse.

- **`asks`:** one per waiting window, and one per proposal that needs you ([below](#proposals-on-the-phone)),
  longest wait first. Each window's ask has:
  - **`id`:** one prompt's identity. For a Claude Code window it is the unresolved tool call's id in the
    transcript, with the agent's pid and session. Text that arrives later through a signal is not part of it.
  - **`window`.**
  - **`kind`:** fails closed.
    - `permission` only when a PermissionRequest signal is the newest asking signal since the wait began, with no
      slack back into the earlier turn.
    - `question` only for an AskUserQuestion call read from the transcript: one question, one answer, 2 to 6
      options, as the phone's `Choice` allows.
    - Anything else is a `dialog`. That covers a `permission_prompt` notification with no request (Claude Code's
      own auto-mode screen is one), a turn whose earlier request was already answered, and every Codex and agy
      prompt.
  - **`title` and `body`,** redacted.
  - **`options`:** the one-time choices, as labels. A `dialog` has none. A `permission` ask's `yes` and `no` name its
    two labels.
  - **`recommended`, `takesText` and `effect`.** `effect` is at most 300 characters on what answering does.
  - **The record's own fields,** so the relay maps nothing:
    - `category`: `ASK_DECIDE_AUTH` for a permission, a choice category for a question, and a new `ASK_AT_MAC`,
      with no actions, for a dialog;
    - `variant`: `timeSensitive`, since a waiting window stops its work;
    - `since`.
  - **`held`:** true while the ask waits for you to leave the Mac. An ask is sent once the Mac has had no keyboard or
    mouse input for 60 seconds. One the phone can answer is also sent once it has waited 2 minutes; an at-the-Mac
    ask (`ASK_AT_MAC`) has no such cap, since while you are at the Mac you answer it there (the owner, 2026-12-05,
    after 10 of 11 at-the-Mac asks alerted while the owner was at the desk). So a sent at-the-Mac ask can read `held`
    again once you are back at the Mac; the relay keeps it open (it closes only an ask the report no longer has).
  - **`heldUntil`:** when a held ask's hold ends on its 2-minute cap (`since` plus 2 minutes), or null: for an ask
    not held, and for an at-the-Mac ask, whose hold ends only when the Mac goes idle. The relay reports every 10
    seconds only while some held ask has one, and once more right at the earliest. A report from a bosun before this
    field (no `heldUntil` key at all) is read as capped at `since` plus 2 minutes, as every hold then was.
- **`watch`:** folders whose change means "ask again", so the relay doesn't need to know bosun's paths.

**`bosun phone answer <ask id> (--choice <label> | --text -) [--json]`** reads the window again and answers only if
it still waits at that ask: the same agent, session and tool call. Right before each key, it checks the screen again.

| Exit | Meaning |
|---|---|
| 0 | it typed the answer |
| 1 | it typed nothing: another answer held the lock for 10 s, or the windows could not be read (`bosun sessions --json` failed or took over 20 s) |
| 2 | usage: no id, or not exactly one of `--choice` and `--text` |
| 3 | the ask is gone or changed |
| 4 | it refuses: a `dialog`, a `proposal` the phone may not answer (or text, or a label other than Approve or Reject for one it may), a label not among the options, or text where the prompt takes none |

- **On a `permission` ask, `--text`** refuses the call and sends the text as a new prompt of its own. Claude Code
  2.1.332's dialog has no "tell Claude" row: `4` (No) closes it, and once the window takes input again (at most
  5 s, else exit 3 with `partial`), the text goes as bosun's paste, as `bosun send` sends one
  (`AnswerKeys.text_as_prompt`).
- **Claude Code's module types answers,** from recorded screens of its prompts (`lib/claude_prompts.py`): `1` for
  Yes, Esc for No, a question's digit. Its screen check needs the permission's own command in the dialog. A
  question's "Type something." row takes no text from the phone yet. Codex and agy have readers only.
- **Just before the first key** it reads the ask again and compares its id, kind and options; after the last key
  it waits up to 5 s for the window to stop waiting (`confirmed` in the JSON; exit 0 either way).
- **On Claude Code, the window's own hook answers first** (`BOSUN_PHONE_BRIDGE`, on while the relay is on;
  [prompt-answers.md](prompt-answers.md)). `bosun hook decide`, a PermissionRequest hook, waits while a question's or
  a Bash command's dialog shows; `bosun phone answer` hands it the answer through `$BOSUN_STATE_DIR/decide/` and
  types nothing. No with text is the hook's deny ("Declined from the phone.", the turn stopped), then the text as a
  prompt. The keys are the fallback, for a window started without the hook; their check reads a question's title
  across wrapped lines.
- **`--json` has a `reason` on exits 3 and 4,** from a fixed list (`phone_answer.REASONS`): `gone`, `changed`,
  `unverifiable`, `text-not-sent`, `error` (3) and `kind-not-answered`, `label-unknown`, `text-refused` (4). It never
  holds screen text, and the relay may show it.
- **Text it types is noted as bosun's before the first key,** like every paste. If the prompt closes before the keys
  land, the text then arrives as an ordinary prompt and still never reads as genuine (see Trust).

**`bosun phone relay on [--bundle <path>] | off | status [--json]`:**

- **`on`** places the bundle at a fixed path in bosun's own folders. That is not a version's folder, so an update
  leaves it alone. In the first version the bundle comes from `phone/build.sh relay` by `--bundle`; later it comes
  from a release. `on` then renders and loads the launchd job, and checks `launchctl print`.
- **`off`** boots the job out and removes the plist. It is the relay's only off switch.
- **`status`** reports:
  - the job;
  - the Login Items switch (`statusForLegacyPlist`);
  - the relay's own state: the account, the last good poll, the last error, throttled until;
  - its build.

**Messages** use `bosun send --no-item <window> -`, with the text on standard input, at most 2,000 characters.

- **`send`'s checks apply:**
  - a waiting window refuses it;
  - a window you typed in a moment ago is waited for, up to `BOSUN_SEND_WAIT_SECONDS`;
  - text starting with `/` is refused, since a slash command can change settings for every session.
- **The result:** what `send`'s exit status means ("not delivered: the window is busy, waiting for you, or gone
  (exit 1)") becomes the command's result; its standard error never leaves the Mac (see the commands below).
- **Delivered to a busy agent:** under the relay, `send`'s last line on standard output says how it delivered,
  `delivery: queued` or `delivery: taken`. Queued becomes the result `queued`, which the phone shows as "Delivered,
  it takes it when its turn ends" instead of "Done". Either way the command is final as soon as `send` returns: it
  never waits on the agent's turn. An older bosun prints no such line, and its result stays `ok`.
- **It counts as yours:** bosun records it as something you said in that window, tagged "from the phone". It feeds
  the window's activity and its current item, as your typing does. It is never a quote for an approval.
  - **How:** the phone's send path writes its own list of hashes, beside the list of bosun's pastes.
    `activity.is_mine` accepts what is on it, tagged from the phone. `approvals.is_genuine` and the knowledge
    base's quote check reject it explicitly.
  - **A test covers both sides,** and that a phone message is not taken for a paste of bosun's.

**The launchd job** is a new kind of its own, since it is its own program, like bosun.app's, yet it runs bosun
commands. Wiring it in:

- Its label goes in `job_kinds`, `render_job` and the list in `reload_changed_jobs`.
- It is covered by `dropped_jobs` and by `update --back`. An older bosun may lack `bosun phone`, so the relay reports
  "bosun too old" and waits.
- A reload restarts it. It gets its own `STATE_FILES` rows, and an uninstall step for the bundle, as bosun.app has.

The plist's values:

- `Program`: the bundle's executable, run as `run --bosun <install link>`;
- `RunAtLoad`, unconditional `KeepAlive`, and `ThrottleInterval` 10;
- `LimitLoadToSessionType` Aqua, the first template to use it;
- `AbandonProcessGroup`, so that a detached `bosun update` survives the relay's restart;
- `AssociatedBundleIdentifiers` set to the relay's bundle id, so Login Items names the relay;
- the template environment of bosun's other jobs;
- standard input from `/dev/null`, one log in bosun's log folder (`relay.launchd.out`, which the morning run
  keeps in bounds and uninstall removes), and `Umask` 077. Besides setup problems, the relay writes one line there
  per command claimed, finished, expired or refused (decided by the owner, 2026-12-06, so that a slow "Sent" can be
  diagnosed). A claimed line gives the record's iCloud creation date and the seconds the claim took; a finished line
  gives the result and the seconds bosun took, and a finish that reached iCloud a second or more after bosun ended
  gets one more line saying when. Every line starts with its UTC time (task:2026-12-14/z2fag9: lines about the
  status file once had none, so a disk-full spell could not be dated). The relay also writes a line when its health
  changes, with how long the one before lasted and the error that changed it (a throttle, network or account error
  gets no other line, so an hour offline is two lines); one per throttle, with when work resumes; and any other
  error once until a pass with no error, so a day of polling can be read back without macOS's own log. It holds
  only ids, actions, times, results and the relay's own reasons, never a message's text or a record's contents;
- `ProcessType` left at the default until the cadence test.

**Quit and stop** leave the relay running, since it is how the phone starts bosun. Neither touches it today, so
this is only wording: Quit's and uninstall's text say the relay stays, and how to turn it off.

### The relay (`phone/Relay`, grown from `phone/Probe`)

- **One app-like bundle:** `LSUIElement`, hardened runtime, CloudKit linked explicitly, and the stand-in's
  entitlements. Its commands:
  - `run --bosun <path> [--state <dir>] [--deployment <name>] [--label <job label>]`: the loop launchd starts. The
    state folder defaults to `~/Library/Application Support/BosunRelay`. `--label` is the job's label, which tells
    the relay it is launchd's copy (the label equals `XPC_SERVICE_NAME`). It never exits on its arguments, since
    launchd would only start it again: a flag it doesn't know is ignored with one log line (a newer bosun's plist
    may pass one), and a missing or unusable `--bosun`, or a known flag without a value, is `misconfigured`;
  - `status --json [--state <dir>]`: one shot, taking only those flags (any other exits 2) and always exiting 0. It
    prints `contract` (1) and `running`, from a probe of the lock. When the relay has written `status.json` it adds
    `health`, `lastGoodPoll`, `lastError`, `pausedUntil`, `openAsks` and `build`, and `label`, the job's label
    from `run --label`. With a label it adds `loginItem`, the job's Login Items switch
    (`SMAppService.statusForLegacyPlist` on `~/Library/LaunchAgents/<label>.plist`, read at each call and never
    kept, so it is right while the relay is stopped): `on`, `off` (it needs your approval), `not registered` or
    `not found`; without one, or for an answer the build does not know, it leaves `loginItem` out. Its fields only
    grow;
  - the stand-in's old test commands, listed apart.
- **The state folder** is 0700 and its files 0600:
  - `relay.flock`, the lock;
  - `relay.lock`, a JSON record of the holder's pid, start time and build, for `status` and for people;
  - `state.json`, what survives a restart, and `state.json.bad`, a file that could not be read, set aside;
  - `status.json`, what `status` reads.
- **Health** is one of `ok`, `noAccount`, `offline`, `throttled`, `bosunTooOld`, `reportFailed`, `storeFailed`
  and `misconfigured`. `storeFailed` means iCloud refused a write (a quota, a zone gone, a bad container): it lasts
  until that work's calls succeed again, with the call in `lastError`. Only a call that succeeded counts as
  reaching iCloud, and `lastGoodPoll` moves only on a pass with no store error of any kind. A zone that is gone
  (zoneNotFound, userDeletedZone) is made again before the next ask, and CloudKit's
  `accountTemporarilyUnavailable` reads as `noAccount`.
- **The loop.** Its pure decisions are in the codec package and tested with an injected clock. The CloudKit calls
  and processes around them are thin.
  - **Asks.** It runs `bosun phone report --json` when a `watch` folder changes, every 10 seconds while a held ask
    has a `heldUntil` (a hold its cap will end), once more at the earliest `heldUntil`, and every 30 seconds
    otherwise: an at-the-Mac ask held while you use the Mac waits for the Mac to go idle, which the 30 s report
    notices (`RelaySchedule.due`'s `holdEnds`).
    - A new unheld ask is saved as an `Ask` record named after its id, with a save that only creates. A save that
      fails because the record exists means the ask was already sent, so a restart never sends one twice.
    - An ask that is gone goes into the Mac record's `closed` list, which the relay owns (as it owns `missed`,
      below) and keeps for 24 hours in
      its state file. The phone drops a closed ask from Waiting, as it does today.
    - A report that could not read the windows fails (exit 1), and the relay keeps what it had: it is never a
      report of no windows. On 2026-12-16 a loaded Mac (load average 38) most likely ran `bosun sessions --json` past
      its 10 s, read as no windows: agy's held commands went unsent for minutes or closed, and an Allow came back
      `gone` while the hook still held its command (task:2026-12-16/mdv5kr). The windows now get 20 s
      (`phone_live.SESSIONS_SECONDS`, under the report's 30 s), and a read that still fails is
      `phone_answer.WindowsUnread`: the report fails, and an answer exits 1, nothing typed.
  - **The Closes record** (`closes-<id>`, the default zone, never a custom one, where the alerting subscription
    would fire) holds the same closed asks with when each closed. It is saved in the pass that changes them, right
    after the closing and before the Mac record, so its silent push reaches the phone at once and takes the ask off
    the Lock Screen card ([the phone's note](phone.md#when-a-request-is-closed-at-the-mac)). It is saved only when
    the set changes (`RelayAsks.closesDue`: an ask joined it, or left it before its 24 hours, as a reopened ask
    does), never on the Mac record's heartbeat, never for an ask aging out, and not before the first close; what
    was last saved is in the state file (`closesSaved`), so a restart saves nothing new. A failed save is tried
    again at the next report, not every tick, and it counts as any store error does (`storeFailed`, or a network
    error that ends the pass). The Mac record keeps its `closed` list for older phone builds. It is saved once more,
    the same set with a new `savedAt`, right after a Mac record that lists a `late` answer no Closes save has
    followed yet (`RelayAsks.lateClosesDue`; the state file's `lateInMac` and `lateSaved`), so the push wakes the
    phone to read it (below).
  - **The Mac record** is saved when `mac` changes, no more than once every 2 seconds, and at least every 5
    minutes. The phone marks a Mac stale after 15.
  - **Answers.** While it has an open ask, it polls every 5 seconds for Answers whose `askId` is one of the open
    asks; the schema already indexes `askId`. It never filters by the phone's `at`, since an answer can be saved
    long after it was given.
    - **The earliest Answer wins,** by iCloud's creation date: a notification button, the card and another device
      can all answer one ask.
    - **Approve and Deny** map to the ask's `yes` and `no` labels. A tapped option, a text equal to one label, or
      a text that is nothing but an option reference ("option two", "the recommended one", matched with
      `ChoiceMatch`) is that option. Anything else is passed as text.
    - **`--choice` carries bosun's own label,** the report's option at the matched index, though matching compares
      the labels the phone shows (trimmed, `|` as `/`, cut at 40 characters). A text equal to two shown labels (a
      shared 40-character prefix) names neither and goes as text; a tap still names its option by index.
    - **Once only.** The relay records in its state file, across restarts, each Answer it handled and each ask it
      answered.
      - After exit 0, 3 or 4, the ask is done, and later Answers to it are ignored.
      - After exit 1, or when bosun never started, nothing was typed, so a later Answer may try again.
      - It never retries an answer whose result is unknown, such as after a timeout or a signal. A lost answer can
        be given again; a double answer can't be undone.
    - **A run without an exit status says why,** in the runner's words rather than bosun's last line: "timed out
      after 120 s", "killed by signal 9" or "couldn't start: <reason>". A failed command's result and the
      relay's `lastError` show it.
    - **Only the exit status leaves the Mac.** `bosun phone answer` writes a traceback to its standard error when
      it crashes, and its last line can hold the screen's text, so the relay reads nothing of it: the outcome
      comes from the exit status alone (`RelayAnswers.outcome`), and no record, event or `lastError` holds the
      line (`RelayAnswerStderrTests`).
    - **The result** goes into an `Event` record, which the phone's Diagnostics shows. The ask leaves Waiting when
      the Mac lists it in `closed`.
    - **An answer that missed** (every outcome but `typed`; an `answering` that a crash or a kill left reads as
      `unknown`) goes into the Mac record's `missed`, ask id to word, for as long as the ask is open or in `closed`
      (`RelayAsks.missed`). The tick after any answer reports, as a watch event does, so the ask's closing or its
      miss reaches iCloud in seconds rather than at the next 30-second report. The phone brings a missed ask back
      to Waiting as one at the Mac ([the phone's note](phone.md#waiting-and-history)). The relay's own refusals (a
      locked Answer, or one to an ask at the Mac) are not misses: they leave the ask answerable.
    - **An answer that came after its ask closed** (task:2026-12-14/yfcxr4): for ten minutes after an ask closes
      with no answer run (`RelayAsks.lateWatch`), the relay still reads its Answers, at the open asks' 5-second pace.
      The earliest is recorded as `late`, never run (bosun would no longer take it), words about a proposal
      excepted; it goes into `missed` as any miss does, and the Closes record is saved again after the Mac record.
      The phone's card then says "Already handled at the Mac" rather than Answered
      ([the phone's note](phone.md#the-lock-screen-card-and-card-mode)). An ask that opens again drops its `late`.
  - **Commands** are polled every 10 seconds, with the claim, the 60-minute expiry and the closed table from
    [the phone app's design note](phone.md#mac-commands), plus the new `message` action.
    - **A failed command's result is its exit status's meaning, never bosun's standard error** (decided by the
      owner, 2026-12-05): the last line of a traceback, or of `send`'s refusal, can hold a window's screen or the
      message. `CommandResult.meaning` words each command's codes from its `# Usage:` header (`send` 1: not
      delivered; `refresh` 3, 4 and 5; `quit` 3: the wait ran out; `morning --now --background` 1: the job is not
      loaded; `settings set` 1: refused; 2: bosun refused the arguments; else "bosun's <action> failed"), with
      "(exit N)" after it. The phone shows it after "Failed: ", and the `relay-command` event carries it. A run
      without an exit status keeps the runner's own words.
    - **`update` is started detached,** in its own session, as bosun.app does it, since the update reloads the
      relay's job. The relay marks the command done with "update started", and the phone follows the version in
      the Mac record.
    - **So is a stop that lets windows finish,** since `bosun quit --let-finish` waits up to 10 minutes, past the
      120 seconds a command gets. Its result is "stop started" (or "stop didn't start"), and the phone sees bosun
      stop through the Mac record's `running`. `CommandTable.detached` is the one list of such commands.
    - **A claimed command never stays `running`.** Its id goes into the state file before bosun runs, then its
      outcome, and it leaves only once the finish lands in iCloud. A failed finish is sent again on the next
      commands pass with the same result, and the command is never run again. At start, a claim still `running`
      (the relay died between claim and finish) is finished as failed, "the relay restarted before it finished".
      A claim that can't be written to the state file is finished as failed without running, and a record that
      is gone counts as finished.
    - **Nor does a claim whose answer is lost.** A `claiming` entry goes into the state file before iCloud is asked.
      A yes makes it the claim; another poller's claim drops it. A claim call that throws (its reply lost to the
      60-second bound or a dropped connection, though it may have landed), or a `claiming` entry found at start,
      is finished as failed, "the relay lost track of this command; it didn't run", and never run. The finish reads
      the server's copy, so it lands whether the claim did or not, and a failed one is retried as above.
- **It never exits on purpose:**
  - No iCloud account, no network, a throttle, a bad record or a bosun too old to have `bosun phone` are each a
    state, with backoff.
  - A setup problem, such as no state folder or no container id, is logged once and tried again every 10 seconds.
    Health is `misconfigured`, with the reason in `lastError`, so `status` says why.
  - On either throttle error, every request waits until the retry-after time.
  - It exits only on SIGTERM, with code 0 and never sooner than 10 seconds after it started (launchd's throttle
    interval), or as a copy started by hand that finds the lock held. SIGTERM also removes `relay.lock`.
- **One copy.** The lock is a kernel `flock` on `relay.flock`, held for the process's life, so a crash frees it.
  - launchd's copy waits while another holds it, checking every 10 seconds, so it can't start a respawn loop.
  - A copy you start by hand prints "the relay is already running (pid N)" and exits 0.
- **Power:**
  - the engine ticks once a second, and the timer allows 0.5 seconds of slack;
  - one user-initiated activity that allows idle sleep spans the loop, and it never holds a sleep assertion;
  - it polls at once on wake, or after a gap longer than twice the interval; the daily sweep keeps its own day,
    and a network error doesn't count as its run;
  - every CloudKit operation sets its quality of service, since the default is work that can wait: user-initiated,
    and utility for the daily sweep. Each also has a 30-second request timeout and a 60-second bound on the whole
    call, so a call that waits for the network can't freeze the tick.
- **What it reads:** only the open asks' answers and the requested commands, so no poll reads back through the day.
  The stand-in's Answer query never moved its lower bound, so each poll read everything again.
- **Housekeeping.** Once a day, at most 200 records in all per sweep, it deletes:
  - Answer and Event records older than 7 days;
  - finished Commands (done, failed or expired) whose `requestedAt` is older than 7 days, found by `state` and
    sorted by `requestedAt`, so no new index has to be deployed.

  Ask records are never deleted. They stay until a device check shows that deleting one in the `Asks` zone doesn't
  set off the alerting subscription.

### The phone

- **Unlock first.** Every answer to a real window's ask needs the phone unlocked, so the Siri Face ID setting
  changes nothing now:
  - the notification's Approve, Deny, Reply and Use recommended actions are marked `.authenticationRequired`;
  - the card's and Siri's answer intents require authentication;
  - reading what waits, and hearing it, still work while locked.
- **The `dialog` kind** (`ASK_AT_MAC`) shows "needs you at the Mac", with no answer buttons. An older build reads an
  unknown category as Approve and Deny, but `bosun phone answer` refuses both, so nothing is pressed.
- **"Tell a window…"** is on each running window's row in Working, and on the Mac's page: dictate or type, Face ID,
  then a `message` command (`window`, `text`).
- **The command table** gains `message`, which runs `bosun send --no-item <window> -`. An unknown window, text over
  2,000 characters, or text starting with `/` is refused, as other bad arguments are.

## Trust

A record in the private database proves the iCloud account. It doesn't prove the phone, Face ID or this app: another
app of the same team that holds the container's entitlement could write one. So:

- **Every record is checked against what the Mac shows right now:**
  - an answer goes through only if `bosun phone answer` finds the same prompt;
  - a message goes through only if `send` accepts the window;
  - a command must be in the closed table.
- **A prompt's Approve is the Mac's own one-time Yes,** the same key you would press at the desk. It never saves a
  rule.
- **A phone message or answer is never a quote of your words.** bosun notes what it types or pastes before it
  delivers it, so the genuine-prompt test in `lib/approvals.py` never counts it. That includes the knowledge base's
  quote check. Docstrings that said "sent from the phone" where they meant Claude Code's Remote Control were
  reworded, so "from the phone" in bosun's code now means this app, through the relay.
- **The relay's mark is a step up from bosun's paste, not only down from you.** `BOSUN_VIA_RELAY` turns what
  `bosun send` pastes from bosun's paste into "mine, from the phone": a decision the orchestrator acts on, though
  never a quote or an approval. The orchestrator's guard denies the mark. A repo session has no guard, so it (or
  text injected into it) can set the mark on its own `bosun send`; that is the same user and the same boundary as a
  repo session typing into tmux itself, which it can already do, so nothing in code closes it.
- **The first version holds no key of its own.** A per-Mac key that signs records is room left in the format, not a
  step now.

## Long commands

A Bash permission is answerable from the phone when the phone shows its whole command, so that you approve only what
you saw. The ask's `body` is cut at 600 characters, and a longer command used to go as a dialog. Now:

- **What bosun sends.** A Bash permission read from the transcript (never a hook's 200-character line) whose command
  is longer than the body, at most 10,000 characters and with nothing in it redacted (`claude_prompts.whole_command`),
  goes with:

  | Field | Value |
  |---|---|
  | `kind` | `command` (new): an older phone does not know it and reads it as a dialog, at the Mac |
  | `command` (new) | the whole command, exactly as the agent will run it |
  | `answerable` | `true` |
  | `category` | `ASK_AT_MAC`, so that no notification, Lock Screen card or Siri offers Approve on the cut body |
  | `body` | the first 599 characters and "…", as before, for the card |
  | `yes`, `no` | `Yes`, `No`, as for a permission |
  | `id` | `<key>-whole:<pid>:<session>`: another record than the same prompt at the Mac |

  Longer, redacted, or only known from the hook: a dialog, as before.

- **Only while the agent's hook waits.** It is answerable only while `bosun hook decide` waits at the prompt
  (`BOSUN_PHONE_BRIDGE`; `AskReader.answerable` with `decidable`, asked only for such an ask); otherwise it goes as
  a dialog with no `command`. A prompt that moves between the two changes its id, so the relay closes one record and
  opens the other (it saves an ask once by its id). The hook's request may land just after the prompt's signal, so
  one prompt can first show as a dialog and a moment later as the `-whole` record; the report's `watch` names the
  bridge's folders (`decide/` and each window's), so the second report follows at once.
- **Answered through the hook only.** `bosun phone answer <id> --choice Yes|No` (or `--text`, which is No and then the
  text) hands the answer to the hook, bound to the call. It never presses keys for a long command, even if the screen
  check would pass: with no hook waiting it exits 3, `unverifiable`, and types nothing.

**What the phone and relay need** (for bosun-phone-dev; bosun's side needs nothing more). Built in the phone app and
relay (`CommandAsk`), all but the one notification for a pair, which is left for later: each record notifies on its
own, so one prompt can alert twice. Before a relay of this build saves a long command, the `Ask` record type needs the
`command` field (`phone/CloudKit/schema.ckdb`) in the container's Development schema and deployed to Production:

- Decode the kind `command` and the field `command`. When `answerable` is true, open it in a view that shows the whole
  command, scrollable, in a monospaced font, with Approve and Reject (Face ID first) in that view only, and the
  report's `yes` and `no` sent as the choice. The card shows `body`, and tapping it opens that view. No notification
  action, Lock Screen button, Siri answer or swipe ever answers it. A typed answer may go as `--text`.
- Carry `command` in the `Ask` record (today `ReportAsk.record` keeps only `body`). It may be up to 10,000 characters.
- The relay passes the answer for a `command` ask, which it refuses today for anything whose category is at the Mac:
  `bosun phone answer <id> --choice Yes|No --answer <record name>`, treating 0, 3 and 4 as final.
- Without `answerable` (never sent today), or with a kind the phone does not know, it stays at the Mac.
- One prompt can come first as a dialog record and then, moments later, as its `-whole` record, the first closed:
  notify once for the pair if that is cheap (same window, the `-whole` id's key minus `-whole`).
- The sample is `phone/Tests/CodecTests/Fixtures/phone-report-command.json` (`tools/contract_samples.py`).

## Proposals on the phone

With approvals on, the orchestrator proposes an outward call and you approve it in its session with your words. Those
proposals end the orchestrator's turn as text, so no window waits at a prompt and, until step 1, the report had no ask
for them. One design, in two steps:

- **Step 1 (built):** the report sends each proposal that needs you as an ask of kind `proposal`, with
  `answerable: false`. Every relay and phone build already reads an unknown kind as a dialog, so the phone shows it on
  the "Needs you at the Mac" card, with no answer button, and the relay refuses any answer to it.
- **Step 2 (built):** Approve and Reject behind Face ID for some proposals, `answerable: true`, through `bosun phone
  answer` (below). The relay knows the kind `proposal` (`ReportAsk.Kind`): an answerable one with `ASK_DECIDE_AUTH`
  becomes an approval behind Face ID, any other proposal stays at the Mac. The phone knows a proposal by its id
  (`Proposal.idPrefix`, also in the notification, which carries only the id and `meta`): its no says Reject, its
  notification offers Approve and Reject only (`NotificationCategory.proposal`), its page has no voice or typed
  answer, and its `subtitle` shows under the title (a field of the `Ask` record). Not yet: `change` on tap, swipe
  to hide until the id changes, and the Answer record's name passed as `--answer`.

**Which proposals.** Every open item whose pending proposal needs you (`approvals.needs_you`: no approval, an
approval for an earlier version, or an approved call that failed), whatever its kind: an outward call with a spec, a
task to accept, an outreach message, a learning change. One already approved and waiting on the orchestrator to make
the call does not need you, and is not sent; nor is a merge that a pre-approval covers (`approvals.needs_you_now`: I
approved it ahead of time in chat, and bosun makes it once the PR is ready; [approvals.md](approvals.md#6-approved-ahead-of-time)).
A merge it no longer covers (runs used, time past) is sent as before. A pre-approval the orchestrator offers for my
yes is sent as a proposal of its own, answerable behind Face ID, whose card bosun writes from the offer (every PR,
the calls, when it ends); Approve records the grant ([approvals.md](approvals.md#6-approved-ahead-of-time)).

**The ask's fields.** The fields every ask has, set so that a build that knows no `proposal` still fails closed, and
four that only grow the contract:

| Field | Value |
|---|---|
| `id` | `proposal:<item>:<version>` (`phone_ids.proposal_id`): `<item>` is the ledger id, hashed as any part that is not clean (`:` and `/` always are); `<version>` is 16 hex characters of a hash over the item id, `proposed_at`, the spec's hash, the time a failed approved call was made and the action line. So a new proposal on the same item (also one made within the same second, which has the same time and, for a task, no spec), a changed spec, or a failed call that needs you again is a new ask: an `Ask` record is never edited, and a closed id stays closed |
| `window` | the orchestrator's window (`BOSUN_ORCHESTRATOR`), where it is approved today |
| `kind` | `proposal` |
| `title` | `<kind label>: <the item's title>` ([what the card says](#proposals-on-the-phone), below), redacted, at most 600 characters |
| `body` | what Approve does, on which item, and the exact change or call, redacted, at most 600 characters |
| `options`, `recommended`, `takesText` | `[]`, `null`, `false` |
| `effect` | `Approve it at the Mac, in the orchestrator's window.`; when answerable, what each answer does: `Approve lets bosun make exactly this call, once; Reject drops the proposal.` (a call) or `Approve accepts the task for bosun to hand over; Reject declines it, for good.` (a task) |
| `category` | `ASK_AT_MAC`; `ASK_DECIDE_AUTH` when answerable |
| `yes`, `no` | only when answerable: `Approve`, `Reject` (the labels `bosun phone answer --choice` takes) |
| `variant` | `active`, not `timeSensitive`: no window stops while a proposal waits |
| `since` | `proposed_at` |
| `held` | the same hold as a window's ask of its category, from `proposed_at`: an answerable proposal's capped at 2 minutes, an at-the-Mac one's not |
| `item` (new) | the ledger id, unhashed |
| `action` (new) | the action line, redacted, at most 600 characters (the body today; kept apart so that the body's wording can change) |
| `specHash` (new) | the spec's hash (`approvals.spec_hash`), which an approval is tied to; left out for a proposal with no spec |
| `proposalKind` (new) | `learning`, `merge`, `ready`, `task`, `plan` or `other` |
| `subtitle` (new) | what it is about: `<source> · <action> · <item>`, such as `GitHub PR · merge · acme/web#9` (below) |
| `change` (new) | the whole proposal, redacted, at most 4,000 characters, for the card's detail |
| `answerable` (new) | `true` only for what the phone may answer (`approvals.phone_answerable`, step 2 below), else `false` |

The asks are sorted together, window asks and proposals, longest wait first.

**`watch`.** `ledger.json` is replaced (a rename into bosun's state folder) by every ledger write, so the state folder
is in `watch`: the relay's folder watch fires on a new entry, which an append to the journal is not. The state folder
changes for other files too, and each change costs a report, as a signal does. A report itself changes no entry
there (checked), and the relay keeps its own state in `relay/` below it. Measured on a running install
(2026-12-05): 14 entry changes in 5 minutes, about one report every 20 s on top of the 30 s cadence.

**What step 1 accepts.**

- A proposal can wait for hours. The relay reports every 30 s (every 10 s only while a held ask has a `heldUntil`,
  `reportIntervalWhileHeld`), and at once on each ledger write, since the state folder is watched; while any ask is
  open it polls answers every 5 s, as it does for a window that waits at a prompt. An at-the-Mac proposal is held
  with no cap while the Mac is in use, so it has no `heldUntil` and leaves the report at every 30 s: a report costs
  about 1.4 s of wall time and as much CPU (measured 2026-12-05), which every 10 s all day at the desk would not
  be worth. It reaches the phone up to 30 s after the Mac goes idle (60 s without input), not 10 s.
- The first report after the update sends every proposal that already needs you, each an alert, once.
- Today's relay writes the `Ask` record from the fields it knows, so `item`, `action`, `specHash` and `answerable`
  stay on the Mac. In step 2 the phone carries `answerable` and `item` (and `action`, should the body's wording drift
  from it); `specHash` stays on the Mac, since the id's version already pins the spec and `bosun phone answer`
  checks it against the live proposal.
- `bosun phone answer <proposal id>` refuses (exit 4) one that is not answerable (step 2).
- While bosun is stopped (overnight, after a quit), the report still sends the proposals that wait for you: they
  still do, and the phone shows them until each is approved, rejected or resolved.

**Step 2: answering from the phone.** The owner's scope (2026-12-05): only a task's acceptance and `gh pr ready` or
`gh pr merge` on my own PR are answerable; no message to other people (Slack, PR comments, outreach); no signed record
at first; widen later. Widened the same day, from the phone: learning proposals (`learn:` items) too, but never one
whose change is a message to someone. Widened again (task:2026-12-05/zrn1ry): a plan on a task already accepted, a
proposal with no spec such as a pre-approval of work to come, which had read "Accept task" and stayed at the Mac.
`approvals.phone_scope_problem` is that rule, pure over the item, and three places ask it: the
report (`answerable`), `bosun phone answer` and the guard.

- **What is answerable** (`approvals.phone_answerable`): an open item whose proposal needs you, was never tried (an
  approved call that failed needs a new proposal: approvals are single-use), and is one of: a `task` in `proposed`
  whose proposal has no spec (Approve accepts it, Reject declines it, as chores step 7 does on your yes or no); or a
  `task` past `proposed` whose proposal has no spec, a plan (`approvals.is_task_plan`); or a
  `my-pr` item whose spec is one plain command, `gh pr ready <its URL>` (no flags) or `gh pr merge <its URL>` with only
  `--squash`/`-s`, `--merge`/`-m`, `--rebase`/`-r`, `--delete-branch`/`-d` and `--auto`; or a `learning` item in
  `proposed` with no spec whose target is not `outreach` (`approvals.learning_scope_problem`). The URL must be the item's
  own (`mypr:<owner>/<repo>#<n>`): a bare number, another PR, `--admin`, `--body`, anything chained or expanded is
  approved only at the Mac. So the orchestrator proposes those on the `mypr:` item, with the URL (the policy says so).
- **The ask.** `answerable: true`, category `ASK_DECIDE_AUTH`, `yes: "Approve"`, `no: "Reject"`, and the effect of
  each. The phone's Face ID card and the relay's approve-to-`yes`, deny-to-`no` mapping give `bosun phone answer <id>
  --choice Approve|Reject`. The relay learns the kind `proposal` and keeps that category only when `answerable` is
  true; a relay that does not know the kind lands the ask at the Mac (an unknown kind is a dialog), so no version
  handshake is needed (agreed with the phone side, 2026-12-05). `variant` stays `active`.
- **The answer** (`lib/phone_proposals.py`, in process, never a `bosun ledger` command): under the ledger's write lock
  it rebuilds each proposal's ask id from the live ledger and answers only the one that still has the phone's id.
  Approve on a call records an approval of its own kind on the proposal, `{"at", "hash", "via": "phone", "answer"}`:
  no quote, the spec's hash as a chat approval has, and the phone's Answer record (`--answer <record name>`, else the
  ask id); the history gets an `approved` entry with `via: phone`. Approve on a task moves it to `accepted` with the
  evidence `user: Approve, on the phone (Face ID)`. Reject drops a call's proposal (`proposal-rejected`, `via: phone`)
  or moves a task to `declined` (terminal: the effect text says "for good"). On a learning change, Approve is my
  recorded yes: an approval of the same kind tied to the hash of the proposal's exact text (`approvals.text_hash`,
  as a call's is to its spec), shown by `ledger list` as `approved on the phone, not yet carried out`, after which the
  orchestrator runs `bosun learn apply` or `done` as the item says; the guard has nothing to let through. Reject is
  `bosun learn reject <id> --note 'rejected from the phone'`, run in process under learn's own lock once the
  ledger's is let go (learn writes the ledger itself), the proposal checked again first. On a plan, Approve is the
  same text-tied yes (`approved on the phone, not yet carried out`, the label a learning change's shows too): the
  orchestrator carries the plan out, proposing any message or call it needs on its own, then `ledger resolve <id>
  done` once those are proposed (each waits as its own proposal); Reject drops the proposal (`proposal-rejected`, `via: phone`). The task's state never changes. `specHash` stays on the Mac: the id
  already pins the spec, and the answer compares the live one.
- **The guard.** `approvals.approval_problem` takes a phone approval without a quote, but only while its hash matches
  the spec, it is unused, and the scope rule still holds: a phone approval on anything else (written into the ledger
  by hand) lets nothing through. `ledger list` shows it as `approved on the phone, not yet made`. The guard keeps
  `bosun phone answer` to the relay, and also `libexec/bosun-phone` and `lib/phone_live.py`/`lib/phone_proposals.py`
  run directly (`PHONE_ANSWER_CODE`).
- **The orchestrator makes the call.** With events on, the answer queues a `phone-answer` event, which reaches the
  orchestrator like a prompt I typed: with its next prompt (`BOSUN_EVENTS_IN_PROMPTS`), or at the dispatcher's next
  run (`BOSUN_EVENTS_INTERVAL_SECONDS`, 30) once its turn is over, past the lanes, the idle wait and the hourly budget
  ([events](events.md)), so within about 30 seconds of Approve when it is idle. With events off, the next check-in
  (`BOSUN_CHECKIN_MINUTES`, 60) makes it: chores step 8 makes a call `ledger list` marks approved on the phone. The
  policy says to make exactly that call, once, never to record such an approval itself, and that a message from the
  phone is still no approval. A task's event says only `accepted the task on the phone` (or declined), never the
  proposal's own text, which may name a message: accepting a task approves nothing outward it names.
- **Exits of `bosun phone answer <proposal id>`:** 0 recorded, also for a retry with an `--answer` record already
  recorded (the relay missed the first exit 0); 1 the ledger refused the write during an update (try
  again); 2 usage (no id, `--choice` and `--text` both or neither); 3 the proposal changed or was settled meanwhile
  (approved or rejected at the Mac or by another answer, the item closed, re-proposed: the id no longer rebuilds), and
  nothing is recorded; 4 refused, final: not answerable from the phone, `--text`, or a label other than `Approve` or
  `Reject`.

**What the card says.** Each proposal ask states what Approve does, from the proposal itself
(`phone_proposals.describe`):

| Kind (`proposalKind`) | Title (leads with the action) | Subtitle | Body |
|---|---|---|---|
| `learning` | `Change bosun`, `Add to your policy`, `Add a rule for every task`, `Add a memory note`, `Change your setup` or `Correct the ledger`, then `: <finding title>` | `Learning · bosun change · learn:<day>/<id>` (or `policy rule`, `task rule`, `memory note`, `setup change`, `ledger correction`) | `On <item>. Approve says yes to this change; <bosun applies it \| the orchestrator makes it, then marks it done>:` and the change's exact text |
| `merge` | `Merge PR: <item title>` | `GitHub PR · merge · <owner>/<repo>#<n>` | `On <item>. Approve runs this, once: gh pr merge <url> ...` |
| `ready` | `Mark PR ready: <item title>` | `GitHub PR · mark ready · <owner>/<repo>#<n>` | `On <item>. Approve runs this, once: gh pr ready <url>` |
| `task` | `Accept task: <item title>` | `Task · accept · task:<day>/<id>` | `On <item>. Approve accepts the task: <the proposal>` |
| `plan` (a task already accepted) | `Approve plan: <item title>` | `Task · plan · task:<day>/<id>` | `On <item>. Approve says yes to this plan; the orchestrator carries it out: <the proposal>` |
| `other` (at the Mac) | `Reply in Slack`, `Post in Slack`, `Comment on PR`, `Edit PR`, `Run a command`, `Call <tool>`, `Send a message` or `Proposal`, then `: <item title>` | `Slack · reply · <channel>`, `GitHub PR · comment · <owner>/<repo>#<n>`, `Outreach · send · <item>`, ... | `On <item>. Approve lets bosun make this call, once: <the proposal>` |

`subtitle` (new) names what the proposal is about, from the item's kind and the proposal: the source, the action, the
item. The title and body are at most 600 characters. `change` (new) is the whole proposal (for a learning change: the
change, why, the evidence), at most 4,000 characters, redacted, for the card's detail on tap. `effect` says what each
answer does for that kind. A one-line headline of a learning change ("Change bosun: an itemized 'no' applies only to
its own item") needs learning to write one with the finding; until then the title carries the finding's title and
the body the exact change.

**Swipe to dismiss a proposal (proposed for the phone side).** A swipe must not read as a decision while the Mac
still holds the proposal pending. Proposed: a swipe hides the card on this phone only, and records nothing on the
Mac. The phone keeps the ask id it hid; the card comes back when the id changes (re-proposed, its text or spec
changed, a failed call put it back: each is a new id) or after a day, whichever comes first, so a pending proposal is
never forgotten for good. The list says so where the cards were ("2 proposals hidden, still pending at the Mac"),
with Show, and the swipe's toast says "Hidden. Still pending" with Undo. Rejecting stays the card's Reject button,
behind Face ID, with a confirmation for a task (declining is for good) and a learning change. Not "swipe = Reject
with a confirm": a gesture made to clear a list should not close a task for good or drop a merge, and a confirm
after every swipe would make clearing the list slower than answering.

**What the phone and relay need for step 2** (for bosun-phone-dev; bosun's side needs nothing more from them):

- Decode the kind `proposal`: when `answerable` is true, show it as a decide-with-Face-ID ask with the report's `yes`
  and `no` (`Approve`, `Reject`) and its `effect`; when false, at the Mac as now. Show `title` and `body` as they come
  (they say what Approve does), `subtitle` under the title, and `change` on tap; `proposalKind` may pick an icon
  (`plan` is new: a plan on a task already accepted, answered as a task is).
- Swipe to dismiss: as proposed above (hide on this phone until the id changes or a day passes; never a Reject). Carry `item` (and `action`, should
  the body's wording drift from it) in the `Ask` record if the phone shows them; never `specHash`.
- The relay passes the Answer record's name: `bosun phone answer <id> --choice Approve|Reject --answer <record name>`
  (optional; without it bosun keeps the ask id and a retry after a recorded answer gets 3), and treats 0, 3 and 4 as
  final, 1 as try again.
- The sample with both kinds is `phone/Tests/CodecTests/Fixtures/phone-report-proposal.json`
  (`tools/contract_samples.py`): its last ask is an answerable one.

### Other…: your own words about a proposal (built, task:2026-12-05/x176jk)

The owner's ask (2026-12-05): from a proposal on the phone he could only Approve or Reject, and typed his comments at
the Mac instead. Approve and Reject stay as they are. One more answer, **Other…** (as Claude Code's "chat about
this"), sends his own words about the proposal to the orchestrator: "approve, but change X", "reject because Y", a
question. It is never an approval, whatever it says: the orchestrator reads it and acts on it (revises the proposal,
answers, drops it), and a revised proposal is a new ask that he approves with the button. The owner approved this
shape on 2026-12-05 with the choices below.

**Where the words travel.** The path an answer already takes, with no new CloudKit field:

1. **Phone** (`RequestView`, `PhoneModel.noteProposal`, `Recorder.proposalNote`). Every proposal's page, one at the
   Mac included, has an Other… button. It opens a section with "Say it" (the voice screen, whose Send hands the words
   over instead of answering) and a text field (the keyboard's dictation works there too). Send asks for Face ID, as
   a command does, since the words go to the orchestrator as his (demo mode skips it). The phone saves an `Answer`
   record on the proposal's ask: its `text` is the words (at most 1,500 characters, `ProposalNote.limit`), its `via`
   `in-app-other` (`ProposalNote.via`). Nothing marks the ask answered: the row stays in Waiting, its notification
   and Live Activity card stay, and the row says "You wrote: <first 120 characters>" until the proposal is answered,
   re-proposed (a new id) or settled at the Mac. The proposal's Waiting card has an Other… button too, after Approve
   and Reject, and its Lock Screen card an Other… link in Voice's place, since a proposal takes no spoken answer and a
   fourth button wrapped Approve onto two lines (task:2026-12-05/584nex); a tap on that card goes there too. Both open
   the page with the section already open and the field focused (`OtherRoute`, the card link `bosunpoc://other`). The
   notification offers no Other….
2. **Relay** (`RelayAnswers.jobs`, `RelayEngine.note`). An answer with `via in-app-other` to a proposal's id runs
   `bosun phone answer <proposal id> --text - --answer <record name>`, the words on standard input, for an answerable
   proposal and one at the Mac alike: words approve nothing, so the scope rule (`approvals.phone_scope_problem`) has
   nothing to guard here. It is its own job, which never sets the ask's outcome, so the Approve or Reject after it
   still runs. An empty, too long or locked note is refused, and so is any other text to a proposal. Exit 1 (the
   ledger takes no writes now) is tried again on the next poll; 0, 3 and 4 are final. bosun records the note once
   per record, so a run cut short and tried again is no second note.
3. **bosun** (`lib/phone_notes.py`, reached from `lib/phone_live.py` for `--text` on a proposal's id, in process,
   under the ledger's write lock):
   - the words are checked as a phone message is (`activity.phone_message_problem`: not empty, not starting with
     `/`, `!` or `#`), and at most 1,500 characters (`NOTE_MAX`, so that the message below fits a phone message's
     2,000): exit 4 otherwise;
   - the proposal's ask id is rebuilt from the live ledger (a proposal, or an offered pre-approval); one that no
     longer rebuilds (approved, rejected, re-proposed, the item closed) is exit 3, nothing recorded;
   - the item's history gets a `phone-note` entry: `{"at", "event": "phone-note", "note": <the words, redacted>,
     "action": <the proposal's action>, "via": "phone", "answer": <record name>}`. A retry with the same record is
     exit 0 and records nothing again. The proposal is untouched: no approval, no `proposal-rejected`, the task's
     state unchanged. Since it holds my words, `phone-note` is in `LOCAL_HISTORY_EVENTS` (`lib/ledger_changes.py`),
     kept on this Mac only as `user-said` is (the store-format digest did not change).
4. **The orchestrator.** With events on, a `phone-answer` event (the lane that wakes it once its turn is over),
   whose line is `you wrote on the phone about the proposal "<action>" (a note, not an approval): <the words>
   (proposal on <item>)`, and `event_summary.PHONE_TAIL` says what to do with it. With events off, the same line as a
   message from the phone to its window (`bosun send --no-item <orchestrator> -` with `BOSUN_VIA_RELAY=1`, so `send`
   notes it as the phone's: mine, never a quote), which `send` may hold back while the window is busy or waiting, the
   note staying in the ledger either way (`confirmed` false). An event line is bosun's paste, never a quote either.
   `policy.md` says: act on it (revise and propose again, answer, or drop the proposal); never record an approval
   from it and never make a proposed call because of it, even when it says "approve".

**Unchanged.** Only the Approve button approves. `bosun phone answer` stays the relay's alone (the guard's
`PHONE_ANSWER_CODE`). A phone message stays words, never a yes.

**The owner's choices (2026-12-05):** with events off the words also go to the orchestrator's window as a phone
message; Other… on proposals at the Mac too; the orchestrator's reply on the phone is a follow-up (what it writes
back shows in its window; a revised proposal does reach the phone).

**Tests.** bosun: `tests/unit/test_phone_notes.py` (the note recorded and no approval, the guard letting nothing
through, the event's line, events off, a proposal at the Mac, a retry, a changed proposal, refused words, redaction,
the update's refusal, the note local) and `tests/unit/test_phone_live.py` (the command's dispatch); the policy's
wording in `tests/llm/cases.py`. Phone: `ProposalNoteTests` (the relay's jobs, refusals, the command, and the engine
leaving the ask open for its Approve) and `ProposalUITests.testOtherSendsWordsAndTheRequestStays` in demo mode.

## Decisions on the phone

**Found (2026-12-06, task:2026-12-06/19qvgk).** A choice put to me in chat never reached the phone. In #172 a repo
window met a choice only I could make (6a or 6b), recorded it as outreach to me, and the orchestrator dropped that
("a decision for the user, not outreach") and asked me in its window. The report's asks come from two places only: a
window waiting at its agent's own prompt (`WindowFacts.ask`) and a pending proposal (`ProposalFacts`). A choice asked
in chat leaves the window idle with no prompt and records no proposal, so nothing was sent. The wording agreed:
repo windows put questions for me in `--open` of their report, and `policy.md` called a question to me "not
outreach" with nowhere else to go.

**The fix: a decision is its own ledger item.** `decision:<parent>/<id>` (`lib/decisions.py`, the kind in
`ledger.KINDS`): a subject, 2 to 6 options or none (a question I answer in my words: the second real case, the
live-run budget asked only in chat, a free answer with no options, which never reached the phone either), details,
its parent. States: `open` → `decided` (my answer, with
evidence) → `applied` (handed to the work); `decided` → `open` when my answer was a question; `dropped` from any.
`bosun ledger decide` records one (a repo window, or the orchestrator for a choice a report or a window's reply
leaves without one), `decided` records my answer in chat (`--evidence 'user: ...'` only), `decisions` lists them,
and `bosun delegate --update <decision id>` hands the answer to the window holding the parent and marks it applied.

Why not a proposal with options (the other way the task offered):

- an item has one proposal slot, and a decision would take the slot a ready or merge proposal on the same PR needs;
- a proposal is a yes to an action behind Face ID, with the approval and quote rules around it; my choice is
  information the orchestrator acts on, never an approval, and keeping it out of the proposal path keeps those rules
  as they are;
- a `question` ask with options is a choice the phone already shows, with buttons and an answer in my own words,
  so the phone needs no new build.

**On the phone.** The report sends each open decision (`lib/phone_decisions.py` `decision_facts`, its entry
`phone_report._decision`) as kind `question`, window the orchestrator's, its options as they are (the ledger refuses
options the phone would cut: over 40 characters, a `|`, fewer than 2 or more than 6), `recommended: null`,
`takesText: true`, category `ASK_CHOICE_NOREC`, the details as its body, "Decision · <the work's title>" as its
subtitle, and the same hold as a window's question. Its id is `decision:<item>:<version>`, the version a digest of
when it was last opened, its subject and options, so a decision put to me again is a new ask. `bosun phone answer
<decision id>` takes `--choice <option>` (a tapped option; matched by position against the redacted labels the
report sent, recorded as the ledger holds it) or `--text -` (my words, at most 1,500 characters, refused as a phone
message's are). Under the ledger's lock it rebuilds the ask, records `decided` with `phone: <the Answer record>` as
evidence and the history entry `via: phone`, and tells the orchestrator: a `phone-answer` event ("you chose on the
phone for the decision ...: <answer> (<decision id>)"), or with events off a phone message. A retry of the same
record is OK; a decision answered, dropped or changed meanwhile is exit 3 with nothing recorded.

The console's "needs you" lists the open decisions, and the work a decision belongs to waits on it until it is
applied: `ledger list` and the console say so, and the ledger refuses to finish the work before (unless forced, the
note naming it); a dropped item takes its open decisions with it.

**Recommended option:** `ledger decide --recommend '<option>'` keeps it on the decision (`recommended`, ledger
format 2), and the report sends it as the ask's 1-based `recommended` with the category `ASK_CHOICE`, so the phone
stars it. From a repo window (`BOSUN_CALLER_WINDOW` other than the orchestrator's), `decide` refuses an option
labelled "as built", recommended or not (`decisions.departure_problem`): a window had offered its departure from
my choice as the recommended default. `decide` also refuses a likely second decision on one question, unless
`--another` says that it is a separate one (`ledger.repeat_problem`): another window has a decision open on the
item (each decision keeps the window that recorded it, `fields.window`; one from a terminal, or from before
bosun kept it, has none and stops nothing), or the orchestrator asks while the window holding the item is `busy`
(a window whose turn is over, with a background command still running, is not). The decision's `--details` is
its recap, and the card shows its first line, as it does a proposal's `--recap` (`proposal.recap`, put first in
the proposal ask's body). **Not yet:** a follow-up.

**Tests.** bosun: `tests/unit/test_decisions.py` (the commands, the option checks, the states, my words only),
`tests/unit/test_phone_decisions.py` (the report's ask, a new ask when reopened, the answer by option and in words,
events on and off, refusals, a retry, a decision settled meanwhile, redaction, the update's refusal), the contract
sample `phone-report-decision.json` (`tools/contract_samples.py`), and `tests/llm/cases.py` D1 (a report's choice
recorded as a decision), D2 (my answer in chat recorded and handed over) and D3 (a repo window leaving a choice for me
as a decision, not outreach). Phone: `RelayReportTests.testTheDecisionSampleIsAChoiceWithItsButtons`.

## One list of what waits on me

**Found (2026-12-16, task:2026-12-16/gfgss6).** My phone's Needs you and the orchestrator's list of what waits on me differed, now and then.
That morning the phone showed a decision the bosun window had put to me at 07:49 (`ledger decide`, on an item it
held, with no report), while the orchestrator listed two proposals and never named the decision. Both read the same
ledger, but differently:

- the phone reads it live: every `bosun phone report` sends each open decision and each proposal that needs me;
- the orchestrator learns of a change from an event, or at the next check-in; `ledger decide` queued no event
  (`event_model.TYPES` had none for it), so a decision a window recorded between reports reached the orchestrator
  only if a later report named it, or a check-in ran `ledger decisions`, and its recap of what "waits from before"
  (`policy.md`) did not name open decisions at all.

The other way had no gap: tk4npc's and PR 259's proposals, pending for about a minute and a half, were in the phone's
report (`phone-sent.json` holds both asks). The orchestrator also lists things the phone leaves out on purpose: a
report's `open:` point or a window's last reply that asks me something until it is recorded as a decision, an
outreach draft until it is proposed, a proposal I approved (once, or ahead with a pre-approval) or approved on a
condition, and a decision I answered that waits to be applied. Those are the ordinary differences.

**The fix.**

- `ledger decide` queues a `decision` event (summary: the subject and its item; detail: the options, the recommended
  one marked, and the details), so the orchestrator hears of it with the usual events delay, like an outreach draft
  or a follow-up task. A decision the orchestrator records itself is its own (dropped as such); one bosun records
  (the worktree offer) reads "bosun put a decision to you".
- `bosun phone waiting` (`lib/phone_waiting.py`, pure) prints the phone's own list from the ledger, one line each,
  made by the very functions the report uses (`phone_proposals.proposal_facts`, `phone_decisions.decision_facts`),
  then what the ledger holds that the phone leaves out, with why (`approvals.label_now`; a decision "decided (<the
  answer>), not yet applied"). `bosun context` prints it, so a check-in's **Needs your approval** is made from the
  phone's list, and any difference comes with its reason. A window waiting at a prompt is on the phone too, from
  the windows rather than the ledger; the context's window list shows its status.
- `policy.md` names a decision among what the event lines bring and among what waits from before, and says a
  decision line is already on my phone: list it, never record it again or answer it for me. `chores.md` step 2
  names the context's list.

**An approved step that waits for the Mac to be unlocked** ([events.md](events.md#the-mac-is-unlocked)) is an ask too,
in the report and in `phone waiting`: kind `dialog`, category `ASK_AT_MAC`, id `unlock:<item>:<version>` with the
approval's time in the version, so one notification per approval, and "Unlock the Mac: <title>" with since when it
waits. It is listed by the last reading `bosun events` made (the report reads no lock itself, so with events off there
is none), from the first locked one after the approval until the Mac is unlocked. No later lock lists it again. A phone
app from before it shows it as any dialog, so it needs no new build.

**An approval in the wrong window** (task:2026-12-30/cda0am, `lib/misplaced_approval.py`). "Approved all", meant for the
orchestrator's list, was typed in a repo window that waited for nothing. It approved nothing there, as it should, and
nine items waited on with nobody saying so. The prompt hook now keeps a notice (`phone-notices.json`) when all three
hold:

1. I typed the prompt, and all of it is a short approval: only words such as "approved", "yes", "to", "all", "both", "re"
   and "item", and numbers, with an "approved" among them, or a "yes" that says to what ("yes to all"). A plain "yes" or
   "go ahead" is left out: it nearly always answers the window it is typed in. There was no approval word matching to
   reuse: whether my words say yes is the orchestrator's judgment, and `lib/approval_words.py` has no word list on
   purpose. This list decides only whether the phone tells me something.
2. The window waits for no word of mine: it holds no ledger item, has no decision of its own open, no prompt or held
   command waits in it, and its last reply asks for nothing. A reply asks when it has a question mark outside code and
   addresses, or speaks of an approval or "your go" ("ready to merge on your approval").
3. At least one proposal or decision waits, counted as the phone's cards are.

The report then sends one ask: kind `dialog`, category `ASK_AT_MAC`, id `notice:<window>:<version>` with the prompt's id
in the version, so one notification per prompt, never held while the Mac is in use. It is listed until one of the items
it counted waits no more, at most a day. A phone app from before it shows it as any dialog: tapping the notification
opens the app, on the waiting cards unless it was left on another tab. The card has the dialog's label, "Needs you at
the Mac", though the items it speaks of can be answered on the phone.

It is information only: no approval, no answer, no quote. Nothing reads `phone-notices.json` but the report, `bosun
phone waiting` does not list it, and `bosun phone answer` finds no ask under its id. What cannot be read counts as a
window that waits, so no notice goes. Why a short approval got none is in the hook's log.

Each agent's own record says what the window had last said before the prompt (`Profile.prompts`,
task:2026-12-30/9rfxmr):

- **Claude Code:** its last reply in the transcript the hook names, written before the hook ran.
- **`agy`** (`lib/agy_said.py`): the last text it showed, or a question of its `ask_question` tool, before the prompt's
  own record in the transcript. It goes by place, since `agy`'s times are whole seconds and an answer can carry the
  prompt's. The hook runs as the prompt is given, so it waits up to 5 seconds for that record.
- **Codex** (`codex_state.said_before`): everything it said since my message before, with the questions and messages of
  its tools, since a question of its tool stays open while it works on. Codex reports a prompt only when its turn ends,
  so the notice comes then, and everything is judged as of when I typed, by the time of the prompt's own record: a
  proposal or decision put to me later does not count, and an item or decision of the window that changed since then
  counts as one it held (it may have reported its item done in that very turn).

A prompt whose own record is not found gets no notice.

**Tests.** `tests/unit/test_ledger_activity.py` (the event, once, with its options; bosun's own),
`tests/unit/test_phone_waiting.py` (both lists, at the Mac or on the phone, what is left out and why, a closed item
in neither), the smoke sections `phone-report` and `context`, and `tests/llm/cases.py` E5b (a decision line listed,
not recorded again, not answered) and E5c (an open decision listed while the lines bring nothing new).

## What settled a request (task:2026-12-14/6km46j)

A request handled elsewhere left the phone's Lock Screen card and History saying only that it was handled at the
Mac. For proposals and decisions, bosun now says what settled it: the answer, where it was given and when.

- **What bosun sends.** The Mac status's `settled` is a list of `{"ask", "answer", "where", "at"}` (and `"choice":
  true` when `answer` is a decision's option or my own words), one per proposal or decision ask that left the
  report in the last day, the newest 50 (and apart the newest 50 of the windows' prompts, below), sorted by ask
  id so that an unchanged list leaves the record unchanged.
  `answer` is a word for a proposal (Approved, Rejected, Accepted, Declined, Applied, Done, Withdrawn, Replaced,
  Pre-approved, Dropped) or the decision's answer, redacted and cut to 60 characters. `where` is `phone` when the
  ledger's settling entry says `via: phone`, else `mac`.
- **How bosun knows which ask it was** (`lib/phone_settled.py`, pure). An ask's id cannot be made again once its
  proposal is settled: a rejected proposal is dropped from its item, and a failed call makes another ask of the same
  proposal. So `bosun phone report` keeps the asks it sent in `phone-sent.json` in the state folder (ask id, item,
  when first sent, when it left the report; written only when that changes, dropped a day after the ask left). What
  settled an ask is the first settling entry in its item's history since the ask was first sent: an `approved`,
  `proposal-*` or pre-approval event, or a transition that settles what was asked (a task accepted or declined, a
  learning change applied or rejected, a decision decided or dropped). An ask that left with nothing settling it
  (an offer that ran out, a proposal a pre-approval covers before anyone answered) gets no entry, and the phone says
  what it said before.
- **No relay change, no CloudKit deploy.** `settled` rides inside the Mac record's `status` text, which the relay
  passes through patching only its own fields (`MacStatusPatch`), as `items` does for Compose. A new field inside it
  needs no schema change: nothing to deploy to the production schema.
- **The phone** decodes it (`MacStatus.settled`, `SettledAsk`, a malformed entry skipped), keeps the Macs' lists in
  the App Group (`settled-asks.json`, written whole with `missed-asks.json` whenever the Macs are read) for the card's
  intents, and says "Approved at the Mac, 09:24", "Rejected on another device, 09:24" or "Answered at the Mac, 09:21:
  6b" (`SettledText`): on the card when a press finds its request closed at the Mac, or an answer came late, and in
  History under a request its Mac closed, while the Mac lists it.
- **A window's own prompt about a call** (task:2026-12-14/pn02be): a permission or a question a window asks, and one
  only the Mac answers that still names its call (an ask with a tool). What settled it is in the window's
  transcript, not the ledger, so the report keeps the call with the ask (`phone-sent.json`: the agent, the
  transcript, the call's id) and, once the ask left, asks the agent's reader how it was answered (`AskReader.ended`;
  Claude Code's is `claude_prompts.call_end` through `claude_state.ask_ended`; Codex and agy say nothing, so their
  windows' asks get no entry). It reads the transcript's tail at each report for 30 minutes after the ask left, until
  it says, and keeps the answer, since the tail moves on. On Claude Code, as recorded on 2.1.332
  (`tests/fixtures/claude/prompts/2.1.332/`): a question's `toolUseResult.answers` is the option chosen or my words
  (" (Recommended)" taken off, redacted, cut to 60 characters, `choice`); `toolUseResult` "User rejected tool use" is
  Denied for a permission and Dismissed for a question; a call's result whose `permissionDecision` is `accept` from a
  source starting `user_` is Allowed. An accept from a settings rule (`config`), a dialog with no call (a window's own
  screen, a subagent's prompt) and a question of several parts get no entry. `at` is when the transcript says,
  bounded by when the ask left, since an allowed call's result lands only when the call ends. `where` is `phone` when
  `bosun phone answer` answered that ask, or pressed a key at it before it gave up (`Ports.answered`, which notes the ask id in `phone-typed.json` under the
  answer's lock, kept a day; a call's other id, `<key>-whole`, counts too), else `mac`. An allow the phone gave
  through Claude Code's hook (`BOSUN_PHONE_BRIDGE`) is recorded as `permissionDecision` `{"decision": "accept",
  "source": "hook"}` (seen live on 2.1.347, task:2026-12-14/pn02be): the record does not say which hook, so such an
  allow counts only when `phone-typed.json` says the phone answered it, and another hook's allow gets no entry. A
  question the hook answered records `toolUseResult.answers` as one answered at the prompt does. Not seen yet: a
  hook's deny, and a key at the Mac on a window with the hook installed.

**Tests.** bosun: `tests/unit/test_phone_settled.py` (decided at the Mac, answered on the phone, dropped, rejected
and proposed again, only what came after the ask, a task's transition before its proposal-done, my words redacted and
cut, the sent file's round trip and pruning, the cache written only on a change or not at all, the cap, the status's
field), `tests/unit/test_phone_settled_calls.py` (each recorded prompt's answer, none before the result or for a
settings rule, a subagent or several questions, read once and kept, given up after 30 minutes, the phone's answer
noted, one prompt under both of its ids), the contract sample `phone-report-decision.json`. Phone: `SettledAskTests` (the sample decoded, the relay's
patch keeping it, malformed entries, the lines, a late answer's card, History).

## Compose on the phone (task:2026-12-07/kyg4gd)

**What it is.** The phone files new work for bosun: a round compose button floating above the tab bar, in the
bottom trailing corner of each tab's screen (task:2026-12-07/8xwv2n; on an iPad's full width, above the bottom edge)
opens a sheet with one text box, the Mac, an optional hint (bosun decides, Task,
Question, Reach out, Note) and an optional project and window, then **Send with Face ID**. The design, its mocks
and the choices taken (all on 2026-12-07) are task:2026-12-07/n7ahsg's write-up: entry point A, Send with Face ID
accepts the task, bosun decides the type (chips are hints), a late compose lands proposed, no priority in v1, the
orchestrator files a Note, and the thread and the items travel in the Mac status JSON (no CloudKit deploy).

**The command.** A `Command` record with action `compose` (`action` and `args` are already strings in the schema, so
no deploy). Its args, each a string:

| Key | | Rule (the phone's `CommandTable` and bosun both check) |
|---|---|---|
| `text` | required | 1 to 2,000 characters, not starting (after blanks) with `/`, `!` or `#`, as a phone message |
| `hint` | optional | `task`, `question`, `reach-out` or `note`; absent: bosun decides |
| `project` | optional | one of the status's `projects` (a name, at most 100 characters, no leading `-`) |
| `window` | optional | one of the status's `windows` (`WindowName.clean`, no leading `-`) |
| `item` | optional | a reply on an item the phone composed (`task:<day>/<id>`): then `text` and `photos` are the only other keys |
| `photos` | optional | how many photos the record's `photos` assets hold, 1 to 4 (task:2026-12-08/1amcsr) |

The relay runs it as `bosun phone compose --command cmd-<commandId> --json [--late]`, the args JSON (sorted keys) on
standard input, with the usual 120 s timeout. With `photos` it first downloads the record's `photos` (`LIST<ASSET>`,
a schema deploy) into `<relay state>/inbox/cmd-<id>/`, adds `--photos <that folder>`, and takes them out of iCloud in
the finish's save ([the composer's design](phone-composer.md#photos-transport-and-how-a-window-reads-them-built)). A compose expires after **24 hours**, not the others' hour: claimed
within an hour of its record's `createdAt` it runs as sent; between an hour and 24 hours it runs with `--late`; after
24 hours it is expired, never run. Only the relay says late, from iCloud's `createdAt`; bosun never reads a time from
the phone. The phone may cancel a compose the Mac has not claimed: a save of state `cancelled` that fails when the
Mac's claim landed first (the relay ignores a `cancelled` record as it ignores a finished one).

**`bosun phone compose`** (`lib/phone_compose.py`; only the relay runs it, as `bosun phone answer`: the
orchestrator's guard refuses it, `PHONE_ONLY`). Under `update_gate.guarded` and the ledger's write lock:

- a new item: a `task:` item, its title the text's first line cut at a word to 80 characters, its `ask` the whole
  text, its `via` `user: Sent from the phone (Face ID)`, and a `phone-compose` history entry (local, as `phone-note`:
  the words, `via: phone`, `command`, and the hint, project and window when given). On time it is moved to
  `accepted` in the same write, evidence `user: Sent from the phone (Face ID)` (`ledger.PHONE_COMPOSE_NOTE`); with
  `--late` it stays `proposed` with a proposal to accept it, which reaches the phone as a task card to Approve.
- a reply (`item`): a `phone-note` entry on that item (my words, never an approval), refused (exit 3) when the item
  is gone or was not composed on the phone.
- a retry of the same command record files nothing again and answers as the first time did.
- then the orchestrator hears of it: a `phone-answer` event ("you sent from the phone (<item>, accepted on the phone;
  hint ...; project ...; window ...): <the words>", and for a reply "you replied on the phone about <item> (a note, not
  an approval): <the words>"), or with events off the same line as a phone message to its window.

It prints one JSON object on every exit: `{"exit", "item", "state", "repeat", "error"}`, `state` being `accepted`,
`proposed` or `noted`. Exits: 0 filed or noted (`repeat: true` for a retry); 1 the ledger takes no writes now (an
update; the relay's next try may land); 2 usage (input that is no JSON object, an unknown key, a bad hint); 3 the
reply's item is gone or not one the phone composed; 4 the text refused; 5 the photos could not be kept (a wrong
count, an empty, oversized or non-JPEG file). The relay's result for the phone is `filed
<item> accepted`, `filed <item> proposed` or `noted <item>`; a failure says what the exit means, never bosun's text.

**The report.** `mac.status` grows, so older phones ignore it:

- `compose: 1`: this bosun takes `compose`, `2` with its photos (`--photos`; the phone offers them only with the
  relay's `composePhotos: 1` too) (the phone offers the button only when the status says so and the relay's
  `actions`, which the relay adds to the status it saves, name `compose`);
- `projects`: the names a compose may hint at (each repo window's folder name), sorted;
- `items`: the items composed on the phone, open or closed in the last 24 hours, newest first, at most 20, each:

  | Key | |
  |---|---|
  | `id`, `command` | the item, and the command record it came from (the phone matches its pending row by it) |
  | `title`, `text` | the item's title; my words, at most 600 characters |
  | `state`, `open` | the ledger's state, and whether it is still open |
  | `hint`, `project`, `window` | what I gave, when I gave it |
  | `workingIn` | the window it was handed to, while it is delegated |
  | `summary` | the last report's summary, at most 300 characters |
  | `needsYou` | a proposal or an open decision on it or one of its children waits on me |
  | `since`, `updated` | when it was filed, and last changed |
  | `children` | at most 10: `id`, `kind`, `title`, `state`, `needsYou`, and `url` for one that has a link (a PR) |
  | `thread` | the last 10 entries, oldest first: `at`, `from` (`bosun` or `you`), `text` (at most 600, redacted) |

**The thread.** The orchestrator writes back with `bosun ledger reply <id> '<text>'`: a `reply` history entry, local
to the Mac as `user-said` is, a quiet FYI shown on the item's page. A question that needs my answer is still a
decision (`ledger decide`), with its push and its card. My reply from the item's page is a compose with `item`: a
`phone-note`, never an approval.

**On the phone** (task:2026-12-08/2mr6nc). The Mac record has no push, so an open item page reads it again on its own
(`ThreadWatch`: every 5 s while a reply is on its way, 10 s for five minutes after a change, then 30 s, only while
the app is in front; a reply on its way, failed or expired ones aside). A reply's faded bubble ("sending", then
"sent") stays until the thread lists it (`FromYou.landed`): its record done, and then a Mac report saved after the
record's `finishedAt`. Each relay pass runs the report before the commands, one pass at a time, both times from the
Mac's clock, so a report saved after `finishedAt` was made after bosun wrote the note, and one saved before cannot
hold it, whatever earlier lines say the same words. A record without `finishedAt` lands on a `you` line with its words
since the send; a Mac the phone could not read lands nothing. Dropping the reply as soon as its record read done had hid it until the next report, and the reads after a send
stopped there too. A wrong "waits on you" seen on 2026-12-08 matched no proposal or decision on the ledger: a stale
copy of the Mac record, which the open page now reads again; bosun's `needsYou` was right (its test:
`test_a_spawned_follow_up_waits_on_me_only_while_its_proposal_does`).

**Trust.** A composed task is accepted without a second yes: I wrote the words, behind Face ID. That is a new path
(today a phone Approve accepts what the Mac proposed; here the content starts on the phone), and a record proves the
iCloud account, not the app. It adds little to what a forged `message` record can do already, and acceptance makes no
outward call: it allows a hand-over under the task rules, and every outward step is still proposed and approved on
its own. It holds only while `bosun phone compose` is the relay's: the guard refuses it to the orchestrator
(`phone compose`, and `lib/phone_compose.py` in `PHONE_ANSWER_CODE`), and a repo session, which has no guard, is the
same gap as `BOSUN_VIA_RELAY` above. The words are never a quote of mine: the genuine-prompt test still refuses
phone text, and the note stays local.

## Diagnostics from the phone (task:2026-12-16/jwtfnb)

When the phone's answers stop reaching iCloud, what the phone knows (the outbox, the failed save's CloudKit code,
its log) stays on the phone, and the owner copied it by hand. Send diagnostics, at the bottom of Diagnostics' Status
page, carries it to the orchestrator.

**The phone.** `DiagnosticsBundle` (`phone/Shared/Codec/Diagnostics.swift`, pure) is the state as one JSON object:
the versions (app, build, iOS), the Status rows (iCloud's account read again, with a 10-second limit), the outbox's
pending items with whether a save of each is in flight and the Retry outbox caption, the last failed save
(`LastSendFailureStore`), the Macs, and the log's last 200 lines, an answer's line keeping its ask id and never its
words. Over 48,000 bytes, the oldest quarter of the log goes until it fits, counted in `logLeftOut`. It goes as a
`diagnostics` command (`CommandAction.diagnostics`, its one argument `bundle`, the JSON as text) to the Mac that
reported last among those whose status lists `diagnostics` in its `actions` (`DiagnosticsSend.target`); an older
relay, which would refuse an action it does not know, is never sent one. The save has the outbox's 30-second limit;
then the phone reads the command back every 3 seconds: done (delivered), failed (the relay's reason), unclaimed
after two minutes, or claimed but not done after the relay's own two minutes and one more. Every ending but
delivered (no Mac that takes it, a failed save with its mapped CloudKit reason, no claim in time, a result it cannot
read) says why on the button's line and offers Share diagnostics… and Copy diagnostics, the same JSON, so a broken
upload path still lets it out.

**The relay.** It runs `bosun phone diagnostics --command cmd-<commandId> --json` with the arguments JSON on stdin,
as for compose (`CommandTable`); its state keeps none of a command's arguments but `photos`, and its log writes
none, so the bundle is never in `relay.launchd.out`. Exit 4 is "bosun refused the diagnostics", 5 "kept on the Mac,
but its orchestrator couldn't be told".

**bosun** (`lib/phone_diagnostics.py`). It takes a JSON object of at most 64,000 bytes, redacts its strings
(`lib/redact.py`), and keeps it in `phone-diagnostics/<record>.json` in the state folder (0700, written whole and
renamed; the newest 20 stay). It then tells the orchestrator: with events on, a `phone-diagnostics` event whose
summary is the headline (iCloud's account, the outbox, the last failed save, the versions) and whose detail names
the file (an event holds 2,000 characters, the bundle up to 48,000); with events off, a phone message to its window
saying the same. It queues the event itself (`ledger.emit` only warns when it cannot), and when the orchestrator
could not be told it keeps the file and exits 5, so that the phone offers Share and Copy instead of Delivered. A
retry of the same record keeps the file it has and tells no one again. It is never mine: not in `YOURS`, no
approval, and the guard refuses `bosun phone diagnostics` and `lib/phone_diagnostics.py` to the orchestrator, as
compose.

## The calls bosun's build made

What the sections above left open, as bosun's side settled it (accepted by the owner, 2026-12-04):

- **Ask ids:** `<call id>:<pid>:<session>`, and `wait-<ms>:<pid>:<session>` for a dialog with no call; any part
  that is not clean is hashed.
- **"No slack back into the earlier turn":** the 30 s slack is for timing only (the hook can land before the session
  record says waiting). It never reaches back past the last Stop, StopFailure or SessionStart.
- **The idle time** is `ioreg`'s `HIDIdleTime`. If it can't be read, the ask is not held.
- **`updateAvailable` and `wakeNeedsPassword`** come from a cache that a detached refresh fills
  (`phone-slow.json`), and are left out until it has an answer. `wakeNeedsPassword` is asked about (`sudo -n` running
  the wake helper's `--check` for the configured days and start, `wake_helper_allowed`) only with `BOSUN_WAKE=1`, and always left out otherwise: bosun sets no wake to warn about.
- **An answer cut short between keys** exits 3, with `partial: true`.
- **The bundle** is placed at `~/.local/share/bosun-relay/BosunRelay.app`, and the relay's state goes to
  `$BOSUN_STATE_DIR/relay/`. `relay off` keeps both; `bosun uninstall` removes them.
- **A phone message is told apart** by `BOSUN_VIA_RELAY=1` in the relay's plist, which `bin/bosun` keeps only for
  `send` and `phone`. The `/` refusal and the 2,000-character limit apply only on that path. A `send --from-phone`
  flag stays a later option.
- **An existing install's deployment id** (`BOSUN_DEPLOYMENT`, from `LocalHostName`, cleaned) is written once, by
  `relay on`.
- **The Login Items switch:** `relay status` says `unknown` until the relay reports `loginItem` (Left for later).
- **Quit and `bosun app remove`** say the relay keeps running; `bosun uninstall` removes it.
- **The transcript's timing** (an open question until then): Claude Code 2.1.332 does not always write a prompt's
  tool call to the transcript before the prompt shows, so an async PreToolUse hook records the call's id. The second
  live run recorded that the newest PreToolUse names the prompt's call (`pre_tool_use_is_call`), for Bash and
  AskUserQuestion; Read, Glob and Grep were not run live.

## Who builds what

The work is split between the two sessions, as the owner decided. The contract between them is `bosun phone report
--json` and the exit codes of `bosun phone answer`. `tools/contract_samples.py` writes its sample into the phone's
test fixtures, as it does for bosun.app.

- **The `bosun` window:**
  - `bosun phone report|answer|relay`;
  - kinds and ids from the transcript and the signals, and the hold;
  - Claude Code's answer keys, with recorded screens;
  - phone messages counting as yours, and the docstrings;
  - the launchd job, its kind and uninstall;
  - the Quit wording and a `bosun doctor` line;
  - `docs/commands.md`, the setup in `docs/phone-app.md`, unit tests and smoke sections.
- **This session** (`phone/`):
  - the relay;
  - `message` in the command table;
  - the phone's unlock rules, the `dialog` card and "Tell a window…";
  - `phone/build.sh relay`, the manual Developer ID export, since the automatic one fails on the cloud-managed
    certificate;
  - `docs/design/phone.md`.

The order:

1. This note.
2. The contract and its sample.
3. Both sides, built against the sample at once.
4. The relay against the real `bosun phone` on the owner's Mac.

## Testing

- **Unit tests for the relay's decisions,** with an injected clock: cadence, the hold, backoff, claims, the closed
  list and when the Closes record is saved, answer mapping and the lock.
- **The relay end to end,** against a fake `bosun` on PATH that prints the contract's sample and records the answers
  and messages it gets.
- **bosun's side:** unit tests and smoke sections, including:
  - a phone answer or message is never a genuine prompt;
  - two prompts in a row get different ids, and one prompt keeps its id.
- **On the owner's Mac** (the VM has no iCloud):
  - CloudKit at login after a restart, the check still pending;
  - an hour of the timer's ticks, on battery with the display asleep;
  - what the relay logs after a 10-minute sleep;
  - a minute offline: each CloudKit call ends within its 60-second bound, the relay shows `offline` and backs off;
  - a day of polling, counting throttle errors;
  - live checks of Claude Code's prompt keys, and of whether the transcript holds a prompt's tool call before the
    prompt shows.
- **Login Items and launchd behaviour** in a Tart clone, with a signed build.

## Left for later

The reviews' items not fixed in the first build, each to check again since some may be moot:

1. **A claim that throws because of a throttle or a missing account** finishes the command as failed, though the
   claim can't have landed. It should drop the `claiming` entry and try again on the next pass.
2. **Two Macs on one deployment:** if the state save after a lost claim race fails, the `claiming` entry left behind
   is finished at the next start, over the other Mac's record.
3. **`storeFailed` stays** after a refused sweep or answers read until that same work next succeeds, and a sweep that
   was throttled, had no account or was refused is still stamped, so it waits a day. Both affect only the status.
4. **Empty options:** `recommended` and the options' positions count the list as bosun sent it, so bosun's report
   must never send an empty option.
5. **A phone message queued over 6 hours** can age out of the phone list before it is delivered, and is then read
   as text bosun did not paste (a known limit). That holds for the orchestrator always, and for repo windows too
   while events are off (`BOSUN_EVENTS_ENABLED=0`, the default): only their prompt hook, installed with events on,
   notes the message again at delivery.
6. **For the phone side, from bosun's reviews:**
   - the relay must never send `bosun phone answer`'s standard error to the phone as `lastError`: the last line of a
     traceback can hold the screen's text. It should send the JSON's `error`, or the exit code's meaning;
   - `relay status --json` should report `loginItem`, the Login Items switch, which `bosun phone relay status`
     shows as `unknown` until then.
7. **Set aside from the final review:** `tools/phone_identity.py`'s hardcoded `.probe`, the state file's growth, the
   status file rewritten on every good pass, a floor under watch events, a log line per health change, SIGTERM
   waiting for a whole pass, and `failUnreadable`'s `try?`.

Smaller items:

- **The report:** a `kind` that isn't a string fails the whole report (it should fail closed to a dialog); no test
  that an unknown `mac.status` field survives; a big integer in `mac.status` passes through `Any`.
- **The engine's tests:** a sent ask that comes back held, a pause beating a wake, a wake or gap skipping the backoff,
  the re-entrant tick guard, a blank id with a name, an empty `mac.name`, a hold with no cap left at the 30 s report
  and a capped one reported every 10 s and right at its `heldUntil`.
- **The bosun runner:** invalid UTF-8 on stderr empties the line; a group member that ignores SIGTERM outlives the
  leader, and the SIGKILL path is untested; an infinite or NaN timeout traps; cancellation is ignored; spawn
  attribute and `fcntl` return codes are dropped.
- **CloudKit:** the create-only save runs atomically in a custom zone, so a whole-request partial failure may be
  missed; cached records are changed in place (safe only with one caller at a time); `finish`'s fetch fallback
  doesn't check the state; the sweep's count drops earlier batches after a later failure; the pure adapters (partial
  failure, the cutoff filter, `deletedCount`) have no tests; CloudKit retrying a save that landed would read as a lost
  claim and leave "Running".
- **The lifecycle:** a missing watch folder is retried only when the list changes, and a folder made again keeps a
  dead watch; a SIGTERM between taking the lock and the hand-over skips the save; the temporary file's name is per
  process only, and a SIGKILL mid-write leaves it; `misconfigured`'s status write uses `try?`; `run` with `--state`
  and no value retries with only a log line, so `status` says `running: false`; a Mac id that turns invalid leaves
  the last good report's asks open, so their answers still run.
- **The phone:** the request page shows the at-the-Mac line without a set effect; a card button refuses only an ask it
  knows; no UI test that the at-the-Mac card's menu lacks "Answer by voice"; an at-the-Mac ask in card mode may wait
  up to 3 s in the notification service; the poll in "Tell a window…" restarts when its row scrolls off screen; its
  error stays after the draft changes; a working window whose cleaned name differs from the Mac's list (over 40
  characters, or `|`) gets no "Tell this window…"; the 2,000-character counter assumes an English locale; a Mac's
  display name can end in a space after the cut; two records for one Mac can show different names on Working and
  elsewhere; the Macs UI test types Return in a multi-line field and reads an error without waiting for it.

## Open questions

- **The `ProcessType`, and whether App Nap slows the timer.** The cadence test answers it.
- **Encrypting a prompt's text in iCloud** with CloudKit's encrypted fields. They can't travel in a push, so the
  phone would fetch every request. It's worth it once requests reach anyone but the owner.
- **Login Items' name for the relay.** Does Login Items need the bundle registered with Launch Services to show the
  relay's name rather than the publisher's?
