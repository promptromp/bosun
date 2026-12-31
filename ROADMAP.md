# Roadmap

Plans, open questions and what is done so far. Each entry says why it matters and what we already
know, so whoever picks it up does not start from scratch.

## Architecture building blocks (2026-10-16)

The five parts bosun needs, and where each stands.

### 1. Local watchdog

**Why:** something has to notice when bosun itself fails. Early on the orchestrator sat at a
permission prompt for hours, unnoticed; every check-in skipped it.

**Done (2026-10-16):** `bosun watchdog`, its own launchd agent every 5 minutes, independent
of tmux. One table of checks, each with a de-duplication key: morning run missing or failed, any
window waiting at a prompt, new ERROR lines in the logs, session or check-in loop missing during
awake hours, items stuck in `delegated`, and (with `BOSUN_LEARN_ENABLED=1`) a daily learning
run that is missing, failed, crashed or stalled. Alerts only during scheduled awake hours, once per key,
through `bosun alert`. Checks added since, 20 in all now (`docs/watchdog.md`): among them `events` and
`slack-watch` (with those features on), `login-expired` (below), `long-shell` (2026-10-21: a background
command keeping a window in shell) and `stalled-start` (2026-10-30: an agent stopped at a screen); `bosun orphans` finds the helpers a pane's launch shell leaves behind, and `launch`,
`stop` and the check-in loop stop them. Follow-ups: see "Watchdog follow-ups" and "Urgent watchdog alerts
outside the awake window" below.

**Done: expired Claude Code login.** Once the login was revoked; for more than a day every
check-in and the morning run got only "please run /login" error replies, the
check-in loop logged them as delivered and nothing alerted. Now the transcript's structured error
fields (backed by `claude auth status` and a tiny login check request) drive a morning setup step
(`ensure_claude_login`), a check-in gate that stops sending to a session that only gets login
errors, the watchdog's `login-expired` check, and `bosun status` / `doctor` (`docs/setup.md`,
"Claude Code login"). Since 2026-11-16 a window whose every reply is "Credit balance too low" (an API key
whose organization has no credit that covers Claude Code) is the watchdog's `no-credit` check and `no-credit`
in `bosun status` / `doctor`.

**Done (2026-10-30): Claude Code's own signals.** Async hooks (`bosun hook signal`,
`BOSUN_HOOK_SIGNALS=1`) record each Claude Code window's Notification, PermissionRequest, Stop,
StopFailure, SessionStart and SessionEnd events, and never block it. The watchdog's `waiting` alert
now says what the window was asked, `long-shell` names what is still running, and `spend-limit` also
sees a stop only the StopFailure hook reported. Design note:
[docs/design/signals.md](docs/design/signals.md).

### 2. Cloud watchdog (track only)

**Why:** a machine-local watchdog cannot report that the machine is off, asleep or offline.

**Idea:** a dead-man's switch. The local watchdog sends a heartbeat each cycle during the
scheduled awake window, with a small status summary (last morning run, stuck windows, open alerts).
A remote service that knows the schedule alerts when heartbeats stop, or when a heartbeat reports
a problem.

**Notes:** a hosted heartbeat service (healthchecks.io-style) would work without building a server,
but it is a third-party vendor receiving data from the machine: check it against your
organization's compliance and vendor-review process first, and keep the payload free of work
content either way.

### 3. Ledger as the protocol between sessions

**Why:** long-lived sessions drift into "textual mud" when work items are discussed in free text.
Every message about a work item should reference its ledger id, and outcomes should be recorded as
structured ledger fields, not only as chat.

**Done (2026-10-16):** stable validated ids, per-kind state machines with evidence rules,
per-item history, idempotent Slack processing. `delegate` records the window on each item and
refuses a second hand-over while the first awaits a report (`--again` overrides); `delegate
--update <id>` sends addenda framed with the id, and `--update <id> --window <window>` moves an
item. Repo sessions report outcomes with `ledger report` (summary, results, open points), read
with `ledger reports`. `send -` reads stdin; the guard requires `--id <ledger id>` or `--no-item`
on the orchestrator's sends. Writes take an exclusive `flock`, replace the file atomically and
keep a backup. Two days of interactions, rewritten as fiction in a made-up domain, are replayed
in `tests/fixtures/corpus/`.

**Done (2026-10-16): outreach**, what we wait on from other people. Real sessions left product
decisions, another team's contract question and a reply that asked a stakeholder back only in
chat, PR text and Slack, and closed the mentions that started the work. Now each is an `out:` item
(channel, purpose, to, subject, options, every message sent, the reply as evidence) on the item it
blocks, which shows `waiting on ...` and cannot be finished while it is open. The orchestrator
proposes and sends the messages, matches Slack thread replies (`ledger seen`), proposes nudges and
hands replies to the window holding the work (`delegate --update <out-id>`); repo sessions record
outreach instead of asking in chat. The policy maps free text ("ask Dana ...", "ping Priya
again", "Marco answered, go with b") to these steps, checked with the real Claude in
`tests/llm/` (17 cases at first, all passing on two runs each; 36 now). Follow-ups: see "Outreach follow-ups".
Same day, after overlapping drafts in a live session: one-way messages (`fyi`, done once sent),
one message recorded on several items (`sent <id> <id> ...`), a warning on a second open item to
the same person, every item sharing a thread named by `seen`, and the chores merging overlaps.

**Done (2026-10-16): lineage and external tickets.** Work with no artifact of its own (a
colleague's "yes please fix", my "go ahead", a follow-up a session found) was delegated under an
outreach or mention id, or not recorded; once a session opened a PR at my direct request before
the delegation proposal was approved, and the PR got no ledger item at all. Now: a `task` kind
(proposed, accepted only with `user:` evidence, delegated, done), typed links stored once and read
both ways (`spawned_from`, `produces`, `blocked_by`, `duplicate_of`, `folded_into`, `tracks`, `relates_to`),
`ledger spawn/link/unlink/tree/migrate-links`, delegate refusing outreach ids and unaccepted tasks,
and a read-only `ticket` kind for Jira and GitHub issues (`ticket-sync`, a status mapping with
site overrides, `tickets --mismatch` hints that are only ever proposals). Design note:
[docs/design/lineage.md](docs/design/lineage.md).

**Done (2026-10-19), phase 1, off by default: events from repo sessions.** The orchestrator
learned what happened only by polling, hourly. It re-asked me decisions I had given in a repo
window (a message typed while a session is busy is stored as a `queued_command` attachment, so
reading the transcript missed it), `reports --since` showed only the latest report, a report made
a window look free while it kept working, and sessions spawned tasks another task already held.
Now: `reports --since` lists every report; `spawn` warns about a task from the same source or
Slack thread; with `BOSUN_EVENTS_ENABLED=1` a `UserPromptSubmit` hook records what I type in a
repo window (`ledger said`), and the check-in loop pushes reports, what I said, drafts, follow-ups
and windows waiting at a prompt to the idle orchestrator as one debounced summary; `working` shows
which item a window is on. Peer messaging (Claude Code's `SendMessage` between sessions) was
evaluated as the transport and not used: across permission modes it holds every message at an
approval dialog. Design note: [docs/design/events.md](docs/design/events.md).

**Done (2026-10-20): Slack activity pushed, and no Slack gap after a missed morning.** A morning
scanned a fixed 24 hours, so a failed morning run or a day away lost older messages; it now scans
from the last scan when that was longer ago, capped at `BOSUN_SLACK_MAX_LOOKBACK_HOURS` (96).
Between check-ins, with `BOSUN_SLACK_WATCH_ENABLED=1`, the check-in loop runs `bosun
slack-watch` every 15 minutes in the awake window: a headless haiku that Claude Code lets read Slack
and nothing else finds new mentions, DMs and replies in my threads (`is:thread with:<@me>`), code
checks the JSON and drops what the ledger has seen, and each new message becomes an event for the
orchestrator, which runs chores step 1 for it. About $0.02 a quiet call, capped per call and per
day; the watchdog's `slack-watch` check covers stalls, failures and the budget. Design: "Slack
watcher" in [docs/design/events.md](docs/design/events.md#slack-watcher).

**Done (2026-10-21): workstreams.** Nothing said which effort an item served, so a weekly
stand-up, stats per effort and the ontology had to guess. Now: a `workstream` kind
(`ws:<slug>`, active, paused or done, with an epic, channels, repos, dates, an area and aliases),
one `part_of` per item (two levels of workstreams at most), and resolution on read: explicit,
then inherited through lineage, then a tracked ticket's epic (`ticket-sync --parent`), then site
rules in `workstreams.json`, else unassigned. Ambiguity leaves an item unassigned with the
candidates, as a proposal. Commands: `ws`, `assign --dry-run|--apply`, `summary` (a stand-up
draft), `lint`, `list --ws`; the console API filters by workstream and stats roll up per
workstream. Design and research: [docs/design/workstreams.md](docs/design/workstreams.md).
**Next:** the console's workstream filter and stats in the page; saved, dated status updates with
a health rating; context packs per workstream once the ontology has them.

**In progress (2026-12-06): projects** (the plan: `docs/design/projects.md`, in review). Stage C1 is the ledger:
a `project` kind (`proj:<slug>`, proposed until my yes, then active, paused or archived, with its repos, one project
per repo, aliases and an area), the `in_project` link (rules version 2), resolution on read (explicit, repo,
inherited only for an item with no repo, the workstream's tie, else unassigned), `ledger project
add|list|show|set-state|alias|add-repo|remove-repo`, `list --project`, `show`'s `derived.project` and lint. A project
becomes active, or an active one gains a repo, only from a terminal or with a checked quote of my words; validate
and doctor warn of a counted project with no yes on record (an outside edit, another Mac's journal), and
`projects.scope_repos` is only what my yes covers. **Next:** C2 (scope: `scope_repos` plus the mask), C3 (windows know their project), C4 (the orchestrator's wording), then the
console, the ontology and learning.

**Next (Slack):** a real push instead of polling: a Slack app or a cloud trigger that receives
Slack's events API and wakes the orchestrator, which needs a host that is always on (see the cloud
watchdog), and the claude.ai Slack connector as a second source for the watcher.

**Done (2026-12-16): a window's permission prompt answered in the orchestrator's chat, on my words; agy's own
dialog answered by keys.** `agy`'s "Run this command?" dialog (a `git push` or `gh pr create` included) is now a card
on the phone and in the chat, Enter on its "Yes, run command" or Esc, the screen checked first
(`docs/design/prompt-answers.md`, "agy's own dialog, by keys"). `bosun phone asks` (and `bosun context`) lists each
prompt with its id and command; `bosun phone allow|deny <id> --quote
'<my words>'` answers it as the phone would, only from the orchestrator's own session, on my prompt typed after its
reply showed that prompt, one prompt for one ask (`docs/design/prompt-answers.md`, "Answered in the orchestrator's
chat"). Open: a live run on real `agy` (do Enter and Esc do that at its dialog, and how long a command it shows
whole) and on Claude Code through Remote Control.

**Done (2026-12-16): a Codex window's approval of a command reaches the phone and the chat.** In a Codex window
launched to ask (`--ask-for-approval on-request`; bosun's default `--approve-for-me` never asks a person), Codex's
"Would you like to run the following command?" makes the window `waiting`, read from its pane against the session
file's unanswered call (`lib/codex_asks.py`), and the phone or `bosun phone allow|deny` answers it: Enter on "Yes,
proceed" or Esc, the screen checked first (`docs/design/prompt-answers.md`, "Codex's approvals, by keys"). Recorded on
Codex 0.178.0; the live suite's `codex-asks` part answers a real one. Open: the relay sees a Codex ask at its
30-second report, since Codex writes nothing while it asks.

**Done (2026-12-16): Codex's edits and questions reach the phone.** Codex's approval of edits makes
the window `waiting` with a card at the Mac naming the files (the owner's choice: as Claude Code's Edit, the dialog
showing no changes). Its questions are answered from the phone: Plan mode's by the option's digit, the default
mode's (the one bosun's windows meet) by shift-left and the digit, the screen checked before each key
(`lib/codex_questions.py`; `docs/design/prompt-answers.md`, "Codex's edits and questions"). Recorded on Codex
0.178.0. Open: an async question left open after its turn ended reads idle.

**Done (2026-12-16): a window's question is answered from the orchestrator's chat, on my words.** `bosun phone
asks` lists each question the phone answers (Claude Code's and Codex's) with every option, and `bosun phone pick
<id> --option '<label>' --quote '<my words>'` picks one as the phone would, only after a reply that showed the
question and every option, one prompt one ask (`docs/design/prompt-answers.md`, "Answered in the orchestrator's
chat"). The policy's wording is held by the free-text cases H4 to H6.

**Done (2026-12-16): an agy command held for the phone says so in its window, and is answered at the Mac too.**
While the hook holds a command, the window's pane border says it waits for the phone, until when, the command, and
how to answer at the Mac: prefix `A` or `bosun phone at-mac <window>` ends the hold and `agy`'s own dialog asks at
once, approving nothing (`docs/design/prompt-answers.md`, "agy's prompts on the phone").

**Done (2026-12-16): an agy command held for the phone is called that.** While bosun's hook holds an `agy` command
for the phone's Allow or Deny, `agy` shows "Running command..." though the command has not started, so "waiting at a
permission prompt or question" read as a false alarm. The record now says `waitingFor: "phone hook"`, and the
events, the watchdog and the menu bar say the window waits at the phone (`docs/design/prompt-answers.md`, "agy's
prompts on the phone").

**In review (2026-12-16): a loaded Mac no longer drops the phone's cards** (task:2026-12-16/mdv5kr). The report
and the answer read the windows through `bosun sessions --json` within 10 s, and a read that failed counted as no
windows. On a loaded Mac (load average 38) it likely ran longer, so `onepass`'s held commands went unsent for minutes
or closed, and an Allow came back `gone` while bosun's hook still held the command: the phone said "Needs you at
the Mac". The hook, at the window's lowered priority, also had only 5 s to take a handed answer. Now the windows get
20 s, the hook 20 s, and a read that fails fails the report (the relay keeps what it had) or the answer (exit 1,
nothing typed), never "no windows" (`docs/design/phone-relay.md`, "Asks"). agy's note that a hook
waits for the phone also stays now, and its heartbeat puts it back. **Next:** why `bosun sessions --json` takes
3 s on a quiet Mac; an answer that typed nothing is not tried again by the relay, so the phone shows it at the Mac.

**Done (2026-12-05): work asked of a repo window directly is on the ledger.** Work I gave a window straight
away ran on no item for hours (the hook kept recording what I said on no item) and was recorded by hand later.
Now the task rules (`orchestrator/tasks/_common.md`) have the window spawn and accept a task for new work no item
covers, with my words as evidence, and mark itself working on it; chores step 0 spawns and proposes a task for a
prompt `ledger said` still shows on no item. Every Claude Code repo window has the rule from its launch
(`orchestrator/repo-window.md`, its system prompt). **Next:** Codex and agy windows get it only with their first
task, as bosun gives them no system prompt.

**Done (2026-12-16): the orchestrator and the phone list the same waiting items.** A decision a repo window put
to me (`ledger decide`) showed on the phone at once but reached the orchestrator only through a later report or
check-in, so the two lists of what waits on me differed. `ledger decide` now queues a `decision` event, and
`bosun phone waiting`, which `bosun context` prints, lists the phone's own asks from the ledger and what the ledger
holds that the phone leaves out, with why (`docs/design/phone-relay.md`, "One list of what waits on me"). Open: a
window waiting at a prompt is compared only by its status line, not by the phone's ask.

**Done (2026-12-05): events with the orchestrator's own prompts.** A report waited while I talked to the
orchestrator (the paste waits for it to be idle and for me to stop typing): one waited 34 minutes while I
prompted it a minute apart. Now its `UserPromptSubmit` hook (`bosun events --prompt`, `BOSUN_EVENTS_IN_PROMPTS=1`
by default) attaches whatever is pending to the next prompt it takes, at no extra turn; the paste stays for when
nobody prompts it, and a send claims its events so its own paste never brings them twice. Delivering at once and
batching routine events were compared and not chosen (`docs/design/events.md`, "With the orchestrator's own
prompts"). Events stay off by default (`BOSUN_EVENTS_ENABLED=0`).

**Next (events, phase 2):** the window's active item in a waiting event; `refresh` restarting idle
repo sessions whose prompt hook does not match the flag; `user:` evidence taken from a `said`
entry by reference; events for other PR state changes from GitHub (merged, approved).

**Done (2026-10-21): reviews on my PRs.** `bosun pr-threads` reads a PR's review threads and
rounds (read-only; which threads await the author; bots never count), and `bosun review-watch`
raises new reviews on my PRs after their last hand-over as `review-arrived` and, with events on,
`review` events (the check-in loop runs it every `BOSUN_REVIEW_WATCH_MINUTES`).

**Done (2026-12-14): an infrastructure failure tried again without asking.** The standing class
`ci-infra-retry` (off by default) lets the guard re-queue a merge I approved after it left the merge queue
because no runner picked up a job (`bosun queue-watch` now reads the failed run's jobs and records the cause
`infrastructure`), or after a conflict the window took in and reported green, and lets `gh run rerun <id>
--failed --repo <owner/repo>` re-run my PR's run whose failed jobs never got a runner (read from GitHub at the
call); at most `BOSUN_STANDING_INFRA_RETRIES` within `BOSUN_STANDING_INFRA_RETRY_HOURS`. A test that ran and
failed, flaky or not, still comes to me (`docs/design/approvals.md`, section 7). Since 2026-12-15 an
infrastructure drop also says whether the PR's head is still the commit its window reported green on, and
then that the window gets no update; the update that brings the class says how to turn it on (`bosun config
env set`, from a terminal).

**Done (2026-12-05): PRs that left the merge queue.** `bosun queue-watch` raises a `mypr:` item whose
approved merge was run but whose PR is still open and out of the merge queue (a failed queue run, or a
conflict with its base after merges ahead of it) as `queue-dropped` and, with events on, a
`merge-queue` event with the next step (the window takes the base branch, then a fresh merge
proposal); the check-in loop runs it after `review-watch` (`docs/design/events.md`).

**Done (2026-12-17): a PR's update goes by the task that produced it.** The next step of `queue-watch` and
`review-watch` named `bosun delegate --update '<mypr id>'` for a PR that was never handed over itself (its task's
window opened it), which `delegate` refused, while the PR sat out of the queue. Now both name the open task whose
work produced it (`produces`) and its window, and `delegate --update '<mypr id>'` follows the same link, saying
which task it used (`ledger.update_holder`, `ledger delegation --follow-produces`).

**Done (2026-12-19): a restart that finds the shell still busy is a stalled start.** A refresh or an update stopped a
window's agent and then found the pane's shell still running its startup files after the settle time. It started
nothing, and nothing said so until someone looked. Now the restart leaves a mark
(`launches/<session>/<window>.restart-blocked`), and the watchdog's `stalled-start` names the window once it has had
no agent for 5 minutes. A launch there clears the mark.

**Done (2026-12-19): a report nobody acted on stays in front of the check-ins.** A task's report sat for more than
ten check-ins, and a `ledger-stuck` alert, before anyone settled the task (learn:2026-12-18/061btg). Now
`bosun context` lists under **Stuck** each delegated item that reported since its last hand-over or state change, or
that the `ledger-stuck` check finds, with the report's time and `bosun ledger reports --since` (`lib/stuck_items.py`,
over the watchdog's own `stuck_candidates`), and the chores act on each line and count it as pending.

**Done (2026-12-23): so does a task a window took itself and never reported.** A task asked for in a window stays
`accepted`, so nothing above saw one that its idle window held for days (learn:2026-12-22/895j6x). **Stuck** now
lists it after 24 hours with no report, with the `bosun delegate --update` that asks for one, unless it waits:
outreach, a decision, a blocker, or a last update that says to wait.

**Done (2026-12-28): a second decision on one question is refused.** The orchestrator and a repo window both put the
same question to the owner (learn:2026-12-27/v8rwrf). `bosun ledger decide` now refuses when another window has a
decision open on the item, or when the orchestrator asks while the item's window is busy, and says which decision to
use; `--another` records a separate question.

**Done (2026-12-29): a rule learning proposes is tried on the case it cites.** Learning proposed to refuse a second
decision within 30 minutes of the first, for a pair that was 508 minutes apart (learn:2026-12-28/fx7y3n). Its prompt
now applies a threshold or matching rule to the events it cites, or gives no number when the digest lacks their times,
and `bosun delegate` tells the window that builds one to replay it on its own case first. Open: whether the digest
should give an item's creation time when that is older than the digest's window, as it was for the first of that pair.

**Done (2026-12-27): a delegated task told to wait raises no `ledger-stuck` alert.** Only the `accepted` list above
read whether the last update says to wait; the alert, and the delegated lines of **Stuck**, did not, so a task told
"Wait for my go on Monday; no need to report before then" alerted after 8 hours (learn:2026-12-25/r0x7x3). Both now
ask `lib/told_to_wait.py`: a sentence that opens with the wait counts anywhere in the last update, also in one that
asks for a report later (the owner's choice), and a report made meanwhile is still listed.

**Done (2026-12-28): a repo window that stopped on an API error with work unfinished is reported.** Such a window is
idle, so nothing looked at it: one sat half done until an update happened to reach it (learn:2026-12-27/q9vnar). Two
minutes on, one `[bosun events]` line per failed turn now names the window, the item, the error and the command that
asks it to check what is done and carry on, and **Stuck** shows the same line (`lib/failed_turns.py`). Nothing is sent
again by itself. Open: `agy`, whose records we have not seen such an error in.

**Done (2026-12-30): an approval typed in the wrong window is said on the phone.** "Approved all" in a repo window that
waits for nothing approves nothing, and nine items once waited on unnoticed. The prompt hook now has the phone say so
once, with how many wait (`lib/misplaced_approval.py`, [docs/design/phone-relay.md](docs/design/phone-relay.md)), in
Claude Code, Codex and `agy` windows. In the iPhone app it has a card of its own, "For your information", with nothing
to answer, and its notification opens the Waiting list ([docs/design/phone.md](docs/design/phone.md#notices)). It
never hides a request the phone can answer from Siri or the Lock Screen card, and closed it reads "no longer needed"
in History. All of it comes with the next TestFlight build.

**Done (2026-12-29): an approved step that needs the Mac unlocked goes at the unlock.** A TestFlight upload approved
from the phone waited 16 hours, because nothing told the orchestrator that the Mac was unlocked
(learn:2026-12-28/p8bhnb). `bosun ledger propose --needs-unlocked-mac` marks such a step; while one waits, `bosun
events` reads the lock (`ioreg`), and the unlock goes to the orchestrator at once, once per unlock. Until then `bosun
context` says since when it waits, and the phone says once to unlock the Mac (`lib/unlock_watch.py`,
[docs/design/events.md](docs/design/events.md#the-mac-is-unlocked)).

**Done (2026-12-30): a session's own scheduled prompt is not taken for my words.** The prompt hook skips a prompt whose
whole text is that of one of the session's scheduling calls (`claude_state.scheduled_prompts`, and `lib/agy_said.py`
for `agy`; [docs/design/events.md](docs/design/events.md#shape)). Open: Codex, once a scheduled prompt has been seen in
a window's session file.

**Done (2026-12-19): a window refresh leaves alone names what runs there.** One morning's refresh logged "7
window(s) could not be refreshed" (learn:2026-12-18/gg2s4a), read as leftover prompt-theme helpers. Measured on the
Mac, those helpers leave the pane's shell at once (launchd adopts them), and on the mornings before the same restarts
waited about a second. That morning the windows' shells were still in their startup files: the orchestrator's own
launch shell had hung there for hours, and all of them got past them in the same second. A hung startup file is a
command running, so the refusal stands; its log lines now say which process it was, its pid and how long it ran.
It now gets the `stalled-start` alert (the entry above, a restart that finds the shell still busy).

**Done (2026-12-19): worktrees that are done can go without a question.** With `BOSUN_WORKTREE_PRUNE_AUTO=1` (off by
default) the morning run removes the worktrees `bosun worktrees` finds done, by the same rules and the same check just
before each, instead of recording the decision, and logs each one it removed or kept; an offer still open then is
dropped.

**Done (2026-12-19): an answer copied with "(recommended)" is the option.** `bosun ledger decided` keeps an answer
that names an option (with the list's "(recommended)" mark, or another case or spacing) as the option itself, and the
worktree offer's apply reads an older answer the same way; "Remove them (recommended)" had been taken for words, and an
answered offer was dropped with nothing removed. The next morning's offer carries out such a lost "Remove them" for the
worktrees it named.

**Done (2026-12-22): `bosun context` says which bosun is installed and how the last update ended.** An update
started in the background had installed its version while its log was still empty, and the check-ins called it failed
for eleven hours (learn:2026-12-21/yhdvzd). Now `bosun update` records its start and its result
(`update-run.json`, `lib/update_run.py`), `bosun context` prints them in every run with the version installed and the
commits that are not (`lib/installed_version.py`), and the chores read that before they call an update failed.

**Done (2026-12-25): a `sessions.yml` that cannot be read says why, once.** After Homebrew upgraded Ruby, macOS killed
every `ruby` as it started (its library's code signature was refused) until the Mac restarted 16 hours later: 41,000
lines "could not read sessions.yml" with no cause, and 19 alerts (learn:2026-12-24/k4zybq). Now the error names the
cause (`read_sessions` in `lib/common.sh`), the watchdog alerts once per error text, repeats it every 4 hours and
says when it stopped (`lib/log_errors.py`), and `bosun context` lists it under **Morning setup** until it reads.
And such a Ruby no longer keeps the windows from starting: `/usr/bin/ruby` reads the file when the first one on the
PATH does not run, in the shell and in Python (`lib/sessions_file.py`), with a line in the day's log and a warning
from `bosun doctor`.
Since 2026-12-27 a reader that stops at the line it looked for counts as neither: `bosun launch --fingerprint` of the
orchestrator closed the pipe before the windows were printed, which was logged as both Rubies killed by SIGPIPE
(learn:2026-12-25/ve6fvq).

**Done (2026-12-18): a failed setup step stays in front of the check-ins.** Check-ins answered "nothing new" for a
day while the morning's AWS SSO login still waited on a browser approval, though a site policy rule asked for it
(learn:2026-12-17/kxjkpk). Now the setup helpers record each step's last outcome (`lib/setup_steps.py`),
`bosun context` lists under **Morning setup** each step failed today and not succeeded since, and the morning run's
own problems, with the fix and whether it needs the Mac (`lib/morning_setup.py`), and the chores count a line
there as pending.

**Done (2026-12-25): the launchd jobs are written without Ruby.** Their templates were filled in with the first `ruby`
on the PATH, so with one that did not start (macOS killed a freshly upgraded one for 16 hours), an update or a changed
schedule could write no job (task:2026-12-25/w8btxr). Python fills them in now (`lib/fill_template.py`), which bosun
needs for everything else too; the jobs come out the same, byte for byte, so an update reloads none for it.

**Done (2026-12-16): a merged PR names the task it settles.** A task stayed `delegated` for 12 hours after its
PR merged, until a `ledger-stuck` alert, though the policy says to settle it in the same turn. Now `bosun ledger
transition '<mypr id>' merged` prints, for each delegated task that produced the PR and has nothing it produced
still open, the `next:` command that moves it to `done`, saying what its last report left open; a task that still
waits on outreach, a decision or a blocker gets a note instead. It prints, never closes: an open point of the
report may still be work. Open: a `produces` link recorded after the PR merged gets the line only from `ledger
tree`'s hint.

**Done (2026-12-14): a queue run no longer fails for want of a macOS runner.** GitHub gave up 39 macOS jobs in two
weeks without a runner ("not acquired", after 15-45 minutes): 14 of 31 failed merge-group runs and all 7 failed
nightlies, each dropping a PR from the queue or holding the release though nothing was tested. CI now tries a job
that never got a runner once more in the same run (`tools/ci_retry.py`, `docs/development.md` "CI and the merge
queue"); Swift's CodeQL scan no longer runs on every push to main, and Install stops a superseded PR run. The
queue's check timeout went from 60 to 90 minutes (the owner's choice), room for a lost job's second try; groups
built at once stay 5. Seen live on 2026-12-14: a lost smoke shard passed on its second try; with no macOS
runner for over an hour the second tries of `app` and `phone` were lost too and their checks failed, as before.
Since 2026-12-25 `bosun pr-wait` and the guard count a lost job whose second try passed as passed, and
`bosun queue-watch` calls it no fault of the change (`lib/ci_infra.py`). Open: a second try on another pool (Intel macOS) when arm64 has none, not yet probed.

**Done, temporary (2026-12-16): no macOS suite on pull requests or in the merge queue.** Merge groups still waited
hours for macOS runners, so the smoke shards now run only nightly and by hand, `smoke` is not a required check, and
Install's `clean-mac` skips pull requests (the owner's choice: CI fast and cheap for now, the suites run by hand on
occasion). An admin may merge a pull request past the queue (the ruleset's bypass, `pull_request` mode). **Next:**
bring them back once runners or minutes allow (`docs/development.md`, "CI and the merge queue"); meanwhile a nightly
whose smoke failed no longer holds the weekly release.

**Done (2026-12-05): the orchestrator waits without prompts.** It used to write its own waits for PRs
(shell loops around `gh pr view` and `gh run list`), which no allow rule matches, so each stopped at an
Allow-once prompt, which reached the phone only as answer-at-the-Mac (the command was longer than an
ask's body). `bosun pr-wait <url>... [--until ready]` waits instead, read-only over `queue-watch`'s
verdict, and ends at the first PR that needs action; the orchestrator's settings allow it, and the
policy says to use it, never a loop of its own.

**Done (2026-12-07): a permission prompt on the phone says what it is, and a task can carry a file.** A
screenshot path handed to the phone window made it stop at Claude Code's "read outside the working
directories" prompt, which the phone showed as "Read in phone", a bare path and "Needs you at the Mac", read
as a stray task. Such a card now says what the window wants ("phone wants to read a file outside its folder")
and why only the Mac can answer it, from every phone build. `bosun delegate --attach <path>` copies a file
into the window's worktrees folder, which it reads without asking, and the task names the copy; the policy
tells the orchestrator to use it for any file I give with a task.

**Done (2026-12-07): an update never waits without end on a busy window.** One update waited on the busy bosun
window until I pressed Ctrl-C. Its own wait now lasts 10 minutes at most: it brings along the windows that are
ready meanwhile, then leaves the busy ones to the check-in loop, which restarts each at its first tick idle. It
names each window it left and why, in the update's day log too, and `bosun status` and `bosun doctor` list each
window still owed its restart until then.

**In review (2026-12-08): a superseded run does not end `pr-wait --until ready`** (task:2026-12-08/7dnm4e). A
second run of a workflow on the same head cancels the first through its concurrency group, and `pr-wait` took the
cancelled jobs for failed checks and stopped at once (#207). It now judges only each workflow's newest run on the
head (the run id in a check's `detailsUrl`); a cancelled or failed check of the newest run still needs action.

**Done (2026-12-06): only the current queue entry counts.** A PR re-queued after a failed queue run got new runs
on the same queue branch, and `pr-wait` ended on the old failure. Both commands now read the PR's queue entry
from its issue events (in the queue now, and its latest enqueue) and judge only the runs created after that enqueue.

**Done on bosun's side (2026-12-05): long commands answerable from the phone.** A Bash permission whose
command is longer than an ask's 600-character body went to the phone as answer-at-the-Mac. bosun now sends the
whole command (up to 10,000 characters, nothing in it redacted) as the kind `command`, its own record, while the
agent's hook waits at the prompt, and answers it through that hook only, never by keys. The phone app and relay
now show it whole on the request's page, scrollable and monospaced, with Approve and Reject there only, behind Face
ID; the card offers Review command and nothing answers it elsewhere
([the contract](docs/design/phone-relay.md#long-commands)). Before a relay of that build saves one, the `Ask`
record type's new `command` field has to be deployed to the container's Production schema. Left for later: one
notification for a prompt that comes first as a dialog and then as its `-whole` record.

**Done (2026-12-05): events capped per hour, not per day.** After mid-afternoon the orchestrator stopped getting
repo reports by themselves: 30 deliveries a day were spent, and the rest waited for a prompt or a check-in. The cap
is now `BOSUN_EVENTS_MAX_PER_HOUR` (24 in any rolling hour); an update drops a set `BOSUN_EVENTS_MAX_PER_DAY` and
says so.

**Done (2026-12-05): a phone answer reaches the orchestrator like a typed prompt.** Approvals from the phone
waited for my next typed prompt, because the events' daily budget was spent. A pending `phone-answer` now goes
at the dispatcher's next run once the orchestrator's turn is over, past the lanes, the idle wait and the budget
(which does not count it), unless someone is typing in its window, whose prompt brings it through the hook.

**Done (2026-10-30): compaction keeps the window's items.** Every prompt re-reads the whole
conversation, so a window left to grow to 300k-900k tokens cost that much a turn. Claude Code windows
now start with `--autocompact` (`BOSUN_AUTOCOMPACT_TOKENS`, 300000; a `sessions.yml` entry can set its
own), and with `BOSUN_COMPACT_CONTEXT=1` a SessionStart hook adds back, after a compaction, the ledger
items the window holds (the orchestrator: what waits for approval and the open items per window), in
at most `BOSUN_COMPACT_CONTEXT_MAX_CHARS` (1500) characters (`docs/setup.md`).

**Next (lineage, phase 3):**

- **Derived closing.** A task whose PR merged, or a ticket closed while its work is open, is a
  hint today; the plan could carry the exact transition automatically, and a merged task could
  close without asking (a merge is a fact).
- **More backends:** Linear and a site's own tracker (one row in `BACKENDS`), and matching ticket
  keys in PR titles and branch names to propose `tracks` links.
- **Write-sync proposals.** A mismatch proposal that carries the exact tracker call (the issue's
  transition id from the read tools), so an approved change runs as recorded and is synced back.
- **Learning beyond the deterministic checks:** replies on outreach whose text asks for new work
  (left to the analysis, which reads the digest), and findings that should spawn a task.
- **Knowledge tie-in:** tasks and tickets linked to processes and product areas
  ([knowledge.md](docs/design/knowledge.md)).

**Open:** repo sessions started without a hand-over still never got the task rules (see "Repo
sessions started without a hand-over" under "Outreach follow-ups"; the chores now link the PRs
they open); a session waiting at a question still blocks every send to its window.

**P2:** move the store to SQLite when queries, history size or syncing with the cloud watchdog
need it.

### 4. Organizational knowledge (People, Process, Product)

**Why:** the most expensive mistakes of a week of use came from missing knowledge (which checks
a deploy waits on, reviewers who had already approved, a retired environment), mostly facts I had
stated once and that were lost when the conversation ended.

**Done (2026-10-21), MVP 1:** `bosun kg`, a knowledge base in
`$BOSUN_CONFIG_DIR/knowledge/` with its own git history: entities with strong and weak
aliases, an append-only log of atomic facts with sources, authority and two timelines (valid and
recorded), a closed schema whose People predicates are a whitelist, auto-confirmation only for my
verified words, two trusted sources or a profile field, one capped daily review batch answered in
a line ("confirm all except 2b"), lookup, search, neighbours, small cited context packs, lint
(contradictions, staleness, collisions, retention), delete on request, and a dry-run-first
import (with a converter for a survey's tables). Design note:
[docs/design/knowledge.md](docs/design/knowledge.md).

**Done (2026-10-21), MVP 2:** the console's Knowledge view (`#/knowledge`): four axis cards with
search, entity pages (facts with authority, status, dates and sources; history; backlinks;
related ledger items), process flows, a neighbourhood graph, and the review queue, which may
confirm, reject or defer facts (the console's only write, behind the cookie, an Origin check and a
CSRF token).

**Done (2026-10-21), the Ontology page's tabs (then called Knowledge Graph):** four treatments prototyped
on invented data ([docs/design/prototypes/knowledge-treatments/](docs/design/prototypes/knowledge-treatments/README.md));
the **Briefing** is the page's home (facts captured per day, the confirmed share, coverage per
card, this week's changes before -> after and new facts, today's review as a card stack with keys,
drag and undo, the most connected with mini ego graphs; "rediscovery saved" a placeholder until
learning counts rework), the **Constellation** a second tab (the whole knowledge base on a canvas
force layout, hover, facts panel, search, chips, an "as of" slider; capped at 400 entities), and
the overview and entity browser a third, **Raw data**. The Metro map is the next item.

**Done (2026-11-15), MVP 3:** the ontology in the agents' hands behind `BOSUN_KNOWLEDGE_ENABLED`
(`bosun init` recommends it): packs in delegate briefs, the "look before asking" and capture rules for the
orchestrator and Claude windows; and, whatever the key says, a verified quote for confirming from a session and
bounded `kg` output
([design](docs/design/knowledge.md#mvp-3-decisions-2026-11-15)).

**Next:** measurement through a knowledge pass in the learning run (rediscovery and rework episodes, and whether
packs stay the default); Codex's and Antigravity's transcripts, so capture works there; fewer lookups per routing
question (the VM saw 3 lookups and 2 searches for one question, and a wording nudge regressed a case); a
team-shared variant after a privacy review.

### 4a. Ontology: Metro map treatment

**Why:** in the prototype of the Ontology page
([docs/design/prototypes/knowledge-treatments/](docs/design/prototypes/knowledge-treatments/README.md),
treatment B) the processes drawn as metro lines were the clearest picture of how work moves: each
process a line through its steps, the steps, gates, systems and people that several processes share
as interchanges, and gates as marked stations. It answers "what does a deploy go through, and what
else touches that gate" at a glance, which neither the Briefing nor the Constellation does.
Decision of 2026-10-21: keep it, but prototype it more on realistic data first; the console shows
it as a disabled tab.

**What the prototype showed, and the hard part:** its layout is hand-tuned (every station placed on
a grid by hand, seven lines over invented data). An automatic metro layout of real process data is
the work: ordered `has_step` chains of different lengths, stations shared by several lines in
different orders, steps without an order, processes that only `use` a system, and enough lines to
crowd the map. It has to stay readable at up to about 10 lines (more: pick the busiest, or one map
per area), keep lines straight with 45-degree bends, and stay stable as facts are added.

**Plan:** export the real knowledge base's processes (counts and shape only, on this machine) to
measure them: lines, stations, shared stations, step orders. Then prototype automatic layouts in the
same throwaway page: a longest-chain trunk with the other lines placed by shared stations, ordered
layers with crossing reduction, then an octilinear routing pass, and compare them on that real
shape and on a larger invented one. Build the tab only once one layout holds up.

### 5. Continuous learning

**Why:** mishaps (an overnight permission prompt, a message lost in a busy session, duplicate
outreach, the user correcting the same thing twice) were found by accident and their lessons lived
only in chat.

**Done (2026-10-16), MVP, off by default:** `bosun learn` builds a redacted digest of each
bosun window's sessions, the ledger, the logs and the watchdog's alerts, plus deterministic
ledger checks (overlapping or mis-scoped outreach, a second hand-over), and gives it to one
headless Claude with no tools; findings must quote the digest. New proposals become `learn:` ledger
items that wait for approval; `learn apply` writes a memory note or a site rule, other changes are
made by hand. `bosun sessions --json` lists the windows; a launchd agent runs it daily with
`BOSUN_LEARN_ENABLED=1`, and the watchdog's `learn` check alerts when that run is missing,
failed, crashed or stalled. Design note: [docs/design/learning.md](docs/design/learning.md).

**Done (2026-10-24): a bounded digest.** A three-day run sent a 1.1 MB digest and cost twice its
budget, since Claude Code checks `--max-budget-usd` only after a turn. The digest is now capped
(`BOSUN_LEARN_MAX_DIGEST_KB`, leaving out routine history first and saying what it left out),
and a run whose estimated cost exceeds the budget is refused before the call.

**Done (2026-10-29): what learning has produced.** The Impact page's panel of that name
([docs/design/impact.md](docs/design/impact.md)) lists learning's runs with their findings and cost,
the findings that came back in a later run, the `learn:` proposals by state, and the knowledge base's
size and weekly growth.

**Next:** give the analysis the watchdog's checks and the command list (it re-proposed an alert the
watchdog has); check whether an applied change stops its finding from recurring (the panel shows
findings that came back, not yet against when their fix was applied); sandboxed on-demand reads of
transcript excerpts; proposals as diffs to the generic prompts (reviewed as PRs); a second harness
adapter, for Codex windows. `learn apply` checks my yes itself (`--quote`, or a yes on the phone) since
2026-12-06, instead of a permission prompt. Since 2026-12-14 a rule already applied is reworded or taken out with
`bosun config policy replace|remove <learn-id>` on my quoted yes, as are a window in `sessions.yml` and a setting in
`bosun.env` (design: docs/design/config.md). **Open:** a `bosun config history` view of `config-history.jsonl`, and
an undo of one change from its backup.

**Done (2026-12-20): a chat yes to a change made by hand.** `learn apply --quote` on a repo-change, setup, outreach or
ledger learning records my yes (approved, not yet carried out) instead of failing, so the phone stopped asking again
for what I had approved in chat; `learn done` closes it once made. A learning change with a task spawned from it,
while that task is accepted, delegated or done, shows as in progress in that task in every list (`ledger list`,
ledger.md, `learn --status`, the console, the phone) rather than as waiting for me.

### 6. Sync and sharing

**Why:** everything bosun knows lives on one Mac, so losing it loses the ledger and the knowledge
base, and a second Mac starts from nothing. Next after that: teammates' agents that benefit from
what mine has learned, and that see I am already on a review before starting the same one.

**Accepted (2026-11-03); phase 0 built:** every ledger write appends its changes to
a journal on this Mac first, and `ledger.json` is the rebuild of that journal, with ids two Macs
never mint alike, one table that decides which fields may leave the Mac, and `bosun ledger
validate --journal` (also run by `bosun doctor`). Every knowledge base write now goes through a
journal of its own too, with minted fact ids, what names a person kept in a local file, and `kg
forget` leaving placeholders there; its files are that journal's rebuild, with `bosun kg validate`
(also run by `bosun doctor`); the console reads the knowledge base through the same loader. Next: logs
that travel, rebuilt the same way everywhere, with the rules a merge cannot keep shown as
conflicts, through pluggable ports for storage, encryption and signing; the first store is a
dedicated state repository on GitHub, encrypted with `age` by default. Personal data stays on the
Mac. Phases: groundwork, sync and restore for one person, a team board, knowledge sharing, more
backends.
Design note: [docs/design/sync.md](docs/design/sync.md); phase 0 plan:
[docs/plans/sync-phase-0.md](docs/plans/sync-phase-0.md).

## Features

### Installing and uninstalling

**Why:** installing meant cloning, running `install.sh`, editing three files by hand and pasting a
`sudo` line. Taking bosun off took a list from the docs and two flags, and purging deleted every
file in the config folder, yours included.

**Done (2026-10-30): `bosun init`.** It reads the repos you use the agent in, your usual hours and
your logins (where and when, never what), recommends answers and prints the plan before it changes
anything; in a terminal it is a wizard, one key per answer. It writes the config with backups,
trusts the folders and runs `install.sh`. `tests/sandbox.sh` walks a new user's first day in a
throwaway container. Design note: [docs/design/init.md](docs/design/init.md).

**Done (2026-10-30): one-line install.** `curl ... get.sh | sh` puts bosun in
`~/.local/share/bosun` and starts `bosun init`; run again, it updates. `tests/sandbox.sh mac` runs
the install on a throwaway Mac in a Tart VM, and the Install workflow on a clean GitHub macOS runner. Since
2026-12-08 the folders a VM suite keeps on this Mac for a run's screens and pictures
(`~/Library/Logs/bosun-sandbox/<suite>-<when>`, about 18 MB a run) are pruned to the newest five before each run
(`tools/sandbox_keep.py`). Since 2026-12-14 copy and paste work between this Mac and a clone's window (an `agy`
sign-in in `live agy` had timed out without them): `mac setup` adds the Tart Guest Agent, pinned, to
`bosun-mac-dev` only, so the new Mac stays one, and a clone without a window gets no clipboard. A clone's own disk no longer fills mid-run: `mac setup` turns macOS's automatic updates off in both images (one had downloaded a 4 GB update during an `app` run), and a window waits until its clipboard is up.

**Done (2026-12-08): the wizard walked on a real Mac.** The `run` suite's `wizard` part takes bosun off, then
walks `curl | sh`'s `bosun init` in a real terminal (in the VM, Terminal.app on the clone's desktop; on CI's runner a
pty), every question by its title and step, answered with Enter or a real choice, and checks what the answers set up.
A question added, taken away or moved fails it at once with the screen (`tests/sandbox/drive.py`'s `?` steps), as the
advisor question of #175 would have. It keeps each screen in colour (CI's install job uploads them as
`wizard-screens`), and in the VM a picture of Terminal.app at each screen, taken from the host through tart's VNC
server (`tools/vnc_pictures.py`) and brought back with the screens ([docs/development.md](docs/development.md#the-wizard-in-a-real-terminal)).

**Done (2026-10-30): the installer's checks.** A fresh install stalled on first-run screens while
`bosun doctor` said all was well. Now `lib/preflight.sh` lists everything missing and what to do
about it, installs nothing and stops early, with a profile per OS (`lib/platforms/`) and per agent
(`lib/harnesses/`); `init` and `doctor` start with it. Repo sessions default to auto mode, and the
watchdog's `stalled-start` check reports an agent stopped at a screen.

**Done (2026-11-02): `bosun uninstall`.** `./uninstall.sh` now runs it. It says what goes and what
stays and asks before anything changes (Enter is no, and keeps the ledger and the knowledge base);
it deletes only files it lists as bosun's, takes back only the folder trust and memory notes bosun
added (`lib/agent_changes.py`), cancels the wake only when it is bosun's alone, and reports what is
left at the end. Design note: [docs/design/uninstall.md](docs/design/uninstall.md). Since 2026-12-08 it also
undoes what the windows left as they stopped (a worktrees folder a launch still running made on record), which
under load kept the whole install in the sandbox's first day.

**Done (2026-11-08): `bosun update`.** Running `get.sh` again pulled the new code into the folder
everything ran from, backed nothing up and said nothing. Now each version has a folder of its own beside
the others (`~/.local/share/bosun-versions`), and `~/.local/share/bosun` is a link that an update switches
in one step. `bosun update` (also what the install line runs on an existing install) shows its plan,
rehearses the migrations on a copy, holds bosun's own background work, pauses writes briefly to back up,
migrate, switch and check (putting everything back on a failure), then brings each window along: left
alone, asked to re-read, or restarted once its turn is over (after listing its background work, when only
that runs). It ends with a summary. Its first run converted a checkout an older `get.sh` made, at a quiet
moment, until 2026-11-18, when that went: such an install is installed again. Run in the macOS VM: the
conversion of a release (since replaced by an install of the version under test), then a mid-afternoon update
with nothing lost, and the real Claude Code and Codex answering the update's prompts. Writes paused for 612 ms on a
year of data, and a restore put back 28 files and deleted 124 in 198 ms. The runs changed the restore, the orchestrator's
read access to the install and uninstall's wait for what its stopped windows started. Next: the migrations
of kept stores on a fresh install (`init`, with a backup), and a Codex window's background work, which
bosun cannot see, so one whose launch changed is restarted without taking stock. Design note:
[docs/design/update.md](docs/design/update.md). Since then (2026-11-18), for an install that follows `main`
and takes every merge: `bosun update --back` returns to the version the last update came from, restoring
that update's backup only for what the older version cannot read (a store's format or rules, the keys it
wrote to `bosun.env`) and keeping everything else written since; `bosun update --branch <name>` follows a
branch of the origin (a pull request's) and `--branch main` comes back; and every update checks first that
the version it moves to would not read the data older than it is.

**Done (2026-11-09): what a window may reach, and what setup grants.** Every window bosun started got
every MCP server and connector the agent had on the Mac (mail, files, calendars), the recommended setup
ticked up to six repos, and `get.sh --unattended` carried that out with nobody looking: what kept me from
running bosun on my own Mac. Now a window reaches only what its config names: `BOSUN_CONNECTORS` for repo
windows (none by default), `BOSUN_ORCHESTRATOR_CONNECTORS` for the orchestrator (`bosun init` asks), or
`connectors:` per window; Claude Code gets an allow list at launch, and Codex has every other server
switched off. `bosun doctor` shows each window's, and an update keeps an older orchestrator's `all` and
says how to narrow it. The recommendation ticks the one repo I use most, and an unattended first install
sets up no repo windows or connectors. Run in the macOS VM with real Claude Code and Codex windows and local
test servers: the allow lists hold, new and resumed, a repo's own servers included. The runs changed how a
Codex window switches servers off (one inline table, since Codex splits a `-c` key at every dot, so a server
named with a dot stopped every Codex window; a plugin's server only by switching every plugin off, since
Codex says nowhere which plugin a server is from) and turned off Codex's update screen, which stalled a
restart. Codex's built-in servers stay on, as Claude Code's Chrome does. A plugin's server that `installed_plugins.json`
does not list (synced from the account, `--plugin-dir`, managed) is allowed by what `claude mcp list` shows for it.
Claude Code adds up every scope's allow list, so a window whose repo (or my own settings) allows a server its
list does not name refuses to start, saying which file and what to do. A window whose restart in an update
dies at its launch (that refusal, a failed Codex listing, an agent that exits at once) is no longer waited for:
the summary says it did not start, why, and what to do (2026-11-17). Plugins too (2026-11-17): every Claude
Code window loaded all of my plugins, their hooks, skills and commands, so one whose hook asks for a skill before any
reply could stop the orchestrator's unattended chores at a question. Now the orchestrator loads none of mine unless
`BOSUN_ORCHESTRATOR_PLUGINS` names them (an older install keeps `all`), repo windows keep them (`BOSUN_PLUGINS`,
`plugins:` per window), a plugin a window's connectors need stays on, and `bosun doctor` says what each loads. Run
in the macOS VM with real Claude Code and a local plugin's hook. Every headless call bosun makes, learning's analysis,
the Slack watcher's call, the login check and the alert's Slack DM, loads none of my plugins either, whatever the
lists say (the watcher and the alert keep the Slack plugin; 2026-11-18). Design note:
[docs/design/connectors.md](docs/design/connectors.md).

**Done (2026-11-10): a hardening round.** Gaps an inventory of the adversarial cases turned up, each now
handled and tested:

- `bosun update`'s fetch printed a remote's token and could wait for ever on a stalled transfer;
- `bosun refresh` opened a window whose folder was gone in another folder;
- a window whose agent was not installed became a plain shell with nothing to say why;
- two `start` or `refresh` runs at once (the morning job and one you typed) could add windows twice;
- a `start` or `refresh` right after another (a second morning run) counted a window still starting as one
  that could not be relaunched, and the run ended "needs attention" (fixed 2026-12-08: left alone);
- two `bosun init` runs at once wrote over each other;
- a `bosun.env` that did not parse was read up to the error, and `bosun doctor` said nothing of a key
  bosun does not read or a word in a number;
- `start --restart` and `update`, run inside bosun's own windows, stopped or waited on themselves, and
  `stop` there stopped before finishing;
- `sudo bosun` and `sudo` with the install line would write root's files into your folders;
- an install cut short after `~/.local/bin/bosun` was linked was taken for one set up, and never finished;
- after the clock went back, an update's prune could delete the backup it had just taken.

Next: two install lines run at once (their clones race, with git's own error), a full disk end to end, the
Mac sleeping in the middle of an update (its hold lifts after an hour), and commands run with another user's
HOME. A window left at a permission prompt no longer holds its update open or blocks the next one: the update
stops waiting once only such windows are left, and the next one takes them over (2026-11-17).

**The first real install (2026-12-04).** It went smoothly; these came out of it:

1. [x] A window resumes only conversations bosun started. The `bosun` window took over a conversation started by
   hand in the same folder under the same name, then refused to start because it was open in another terminal.
   Now a new conversation starts with an id bosun chose and recorded, the window resumes only what the record
   names, and the record follows `/clear`; a window an older bosun launched is kept on its conversation once.
   Run in the macOS VM with real Claude Code. Design note:
   [docs/design/own-conversations.md](docs/design/own-conversations.md).
2. [x] The model question offers the agent's own default first, recommended on a new install and showing what
   it is now (what `/model` and `/effort` last saved); it leaves the windows' model and effort empty, learning
   keeps `opus`, and an install from before keeps its model. Left for later: each agent's own model names from
   its profile, and an "Another model…" answer typed in.
3. [ ] The repo question's "N prompts" label says what it counts.
4. [ ] A name for each Mac.
5. [ ] The menu bar app: the hours and keep-awake lines with controls to change them, its status lines made
   readable, and "Open Orchestrator" and "Attach to Session" items. The keep-awake controls and the readable lines
   are done (`bosun awake`: Keep Awake Longer, Let the Mac Sleep Now, Change Your Hours…; the lines as sentences in
   their own views), and the two items (built 2026-12-06: Terminal on `bosun attach`, `orchestrator` added to
   `bosun status --json`); left: "Until…" (a chosen time, which needs a dialog with a text field).
6. [x] The installer's look. One look from the install line to the end, as Homebrew and bun print theirs: a
   `==>` heading per phase (getting bosun, the check, the plan, setting up, `bosun doctor`, starting), a mark per
   line (✓ there or done, ! for you to do, - later, ✗ missing), the detail dimmed, the questions' header with a
   progress bar, and a closing line with the commands to know. Colour only on a terminal (`NO_COLOR` turns it
   off), ASCII marks where the locale is not UTF-8. Design note: [docs/design/init.md](docs/design/init.md#the-look).
7. [x] Claude Code's own dialogs read as `waiting`, and as what they are. Auto mode's setup ("Teach auto mode about
   your environment?") already set the record to `waiting`, but bosun called it "a permission prompt or question".
   Claude Code records what it waits at (`waitingFor`; `dialog open` for its own screens, seen live on 2.1.337 with
   `/config`): the watchdog's alert, the events' line and the menu now name a dialog of the agent's own and copy
   nothing of it, and the phone shows it as "needs you at the Mac" with no buttons, whatever calls the turn left
   pending. The screens before a session (folder trust, sign-in, first run) have no record (the trust screen's absence
   checked live), so `bosun sessions` lists an agent that has run 30 seconds without one as `waiting` at its `start
   screen`, and the menu, the console and the phone show it, before the watchdog's `stalled-start` at 5 minutes. bosun
   never answers either kind. Not seen live: auto mode's setup itself (behind a server flag) and a signed-out start;
   both rest on the dialog table and on there being no record before a session.
**Done (2026-12-05): a reload waits for launchd to let go.** `bosun phone relay on` over a running relay printed
"Bootstrap failed: 5: Input/output error" and left the relay off: `reload_job` loaded the job again right after
`launchctl bootout`, which returns while launchd still stops the old process (the relay finishes its pass on
SIGTERM). It now waits up to 15 seconds for the job to be gone, and tries a bootstrap that fails with 5 once more.
Every reload goes through it: `bosun update`, `bosun settings set`, `install.sh`, `bosun app login`.

### Model, effort and the advisor

- Done (2026-12): the effort policy (`orchestrator/effort.md`, replaced by `~/.config/bosun/effort.md`) picks each
  subagent's effort; `BOSUN_ADVISOR_MODEL` sets Claude Code's advisor for bosun's windows, asked by `bosun init`;
  learning's analysis takes the same advisor, the Slack alert none, and `bosun doctor` warns of an advisor less
  capable than a window's model (Claude Code skips it silently).
- Open: the advisor's effort, once Claude Code offers one.

### Docs site

**Done (2026-11-02):** a docs site, <https://promptromp.github.io/bosun/>, built with MkDocs
Material from `docs/` and the root pages (`mkdocs.yml`, `tools/mkdocs_hooks.py`) and published from
`main` by `.github/workflows/docs.yml`. Every pull request builds it with `--strict`.

### The menu bar app

**Why:** nothing on screen says bosun is running, `bosun stop` leaves the launchd jobs and the keep-awake up (and
tomorrow's morning start), and updating or opening the console are commands to remember. Design note:
[docs/design/menu-bar.md](docs/design/menu-bar.md).

**Done (2026-11-13), part 1, the commands the app runs** ([plan](docs/plans/menu-bar-cli.md)): tagged releases
(`v<YYYY.MM.DD>`), which `bosun update` and a first install follow by default (`BOSUN_UPDATE_CHANNEL`; an existing
install keeps following `main`), `bosun update --check` and `--skip`; `bosun quit` (`--let-finish`, `--stop-now`,
`--pause-morning`, `--sleep`) with the record the watchdog, learning and the morning job respect; the console as a
launchd job from `bosun start` to `bosun quit` (`BOSUN_CONSOLE_ALWAYS`); `bosun status --json`;
`bosun morning --now`, and `--background` through its own launchd job; `bosun app install|update|remove|login|status`;
and init, update and the watchdog bringing the app along. Run on a real Mac in the Tart VM
(`tests/sandbox.sh mac run` and `work`).

**Done (2026-11-13), part 2, the app itself** ([plan](docs/plans/menu-bar-app.md)): the Swift menu bar app (`app/`), its
build, CI's `app` job, the release workflow and the VM suite (`tests/sandbox.sh mac app`); the guide is
[The menu bar app](docs/menu-bar-app.md). Released: the publisher's Team ID is in `app/publisher.json`, the
release workflow signs and notarizes each `app-v<version>` tag, and `bosun init` installs the app.

**Done (2026-11-14), the control panel** ([design](docs/design/control-panel.md), [plan](docs/plans/control-panel.md)):
bosun.app 0.1.3 is there from login whatever the hour, with Stop bosun… and Quit bosun.app apart, a Settings window
(General, Schedule) over the new `bosun settings get|set`, and the schedule in the status ("Resting: outside your
hours · next start …"); bosun starts when you log in during your hours (`BOSUN_START_AT_LOGIN`, its own launchd job).
bosun.app 0.1.4 shows a morning run that Start bosun now set going outside your hours as starting (`starting` in the
status: no grey dot, no second Start), and Open at Login as unknown when the app could not tell.

**Done (2026-12-05):** the login job runs the app as an app (`ProcessType` `Interactive`; it ran as a throttled
daemon, and its menu opened late on a busy Mac), and the repository's test runs share a machine-wide cap on their
workers (CPU slots, docs/development.md). Then repo windows run at a lower priority (`BOSUN_WINDOW_NICE`, 10), with
all they start, and the jobs that start bosun run as `Interactive`: the tmux server a morning run started kept the
job's daemon throttling, with every window in it (docs/configuration.md, "Priority"). **Open:** a CPU budget per
window, which macOS has no way to enforce for a window and what it starts.

**Done (2026-12-05), clearing warnings:**

- What's Wrong has Copy, which puts the list on the clipboard.
- It has Clear Warnings while a warning is listed, which runs the new `bosun status --clear`.
- A watchdog finding at warning level stays hidden until a full run no longer finds it; when it recurs, it shows
  again. ERROR lines logged before the clear stop counting.
- An error, and the state bosun is in (the watchdog not running, a part unread), is never cleared.
- `clearable` in `status --json` says how many problems a clear would hide.
- In bosun now; the buttons reach bosun.app with its next release.

**Done (2026-12-06), clearing errors that are over:**

- Each problem says whether it is still going on or over, and when it last happened.
- An error that is over (a morning run that reported problems, no morning run while bosun runs) can be cleared too,
  and shows again when it happens again, even under the same key the same day. The button is now Clear.
- An error still going on is never cleared; nor is a morning run that hangs or crashed.
- Ships with bosun.app 0.1.5, with Copy and Clear.

**Next:** a DMG download of the notarized app, and a Homebrew cask, which carry what part 2 builds.

### The iPhone app

**Why:** bosun waits on you at a prompt or a decision while you are away from the Mac, and the phone (with AirPods,
through Siri) is where you are. Design note: [docs/design/phone.md](docs/design/phone.md); guide:
[docs/phone-app.md](docs/phone-app.md).

**Done (2026-12-03):** the proof of concept moved into `phone/` (#108). It has:

- the TestFlight app and its notification service;
- the Siri phrases;
- the Lock Screen card;
- a Macs page;
- the stand-in Mac, which sent the requests and answered the Macs page's commands (now the relay's test commands);
- CI's `phone` job.

**Done (2026-12-04): Waiting as a to-do list** (#109, [design](docs/design/phone-waiting.md),
[plan](docs/plans/phone-waiting.md)). It brings:

- cards that say what answering does, folded past three;
- snooze, kept on the phone;
- Working, from each Mac's activity;
- no false all-clear when iCloud cannot be read, on the screen or from Siri.

The Ask record gained `effect`.

**Done (2026-12-05): forgetting a Mac.** A grey Mac with no request in the last day can be forgotten from the Macs
tab: swipe its row, or Forget This Mac on its page. Its record leaves iCloud, and a Mac whose relay still runs comes
back with its next report. It is how the stand-in's test Macs, still listed at the first live run, go away. After
the first install it was offered on every Mac (a grey Mac with requests of the last day, and a green one, had no
Forget), and a forget is kept until the Mac reports or asks again.

**Done (2026-12-05): an answer that didn't reach its window.** The relay lists each phone answer it ran that typed
nothing, or may not have, in its Mac record's `missed`, and reports at the next tick. The phone brings such a request
back to Waiting as one at the Mac, with why, and History says it under the answer. At the first live run a question's
answer from the phone typed nothing (`bosun phone answer` exit 3, Claude Code 2.1.337's new question screen) while
the phone showed it as answered. bosun's own fix, telling which prompt a window shows from structured data rather
than the screen, is being designed.

**In review (2026-12-12): an answer counts once it is sent** (task:2026-12-12/mnqp5c). A plan proposal showed on the
phone, was answered there, and left Waiting while its upload never finished, so the Mac never heard of it
(task:2026-12-12/3skyc8). Now a request whose answer is still in the phone's outbox stays in Waiting, "Not sent yet",
with Send now and no second answer; the card says "Not sent yet" until the upload goes, and History says so under the
answer. The outbox is sent again each time the app comes to the front, not only at launch, answers first. What
stopped that upload is not known from the phone: its Status' outbox count and whether a second device runs the app
were not checked.

**In review (2026-12-16): Send now says what happened** (task:2026-12-15/x89grr). After an iOS update two answers
stayed "Not sent yet" and Send now did nothing visible (task:2026-12-15/3y86zh): a save to iCloud had no timeout and
its error went only to Diagnostics. Now each save times out after 30 seconds, Send now says "Sending…" and then why
a try failed ("iCloud didn't answer within 30 seconds", the network, the account, the storage quota, or the CloudKit
code), a retry stops at the first failure that would stop the rest, a save the process lost track of no longer holds
its answer back, and a failed retry leaves the Mac an `outbox-flush … error=<tag>` Event once per kind an hour.
Open: reaches the phone with the next TestFlight build; the Mac shows the phone's Events only through the relay's
own `watch`.
With it (task:2026-12-16/jwtfnb), Send diagnostics at the bottom of Diagnostics' Status page sends the phone's
state (iCloud's account, the outbox, the last failed save, the Macs, the versions, the log) to the orchestrator as a
`phone-diagnostics` event naming a file under the state folder, with Share and Copy when it can't get there. Open:
it needs a TestFlight build, the relay rebuilt and turned on with `relay on --bundle`, and `bosun update`.

**In review (2026-12-14): a card button on a request handled elsewhere says so** (task:2026-12-14/yfcxr4). A Live
Activity button on a request already answered at the Mac did nothing: the press was refused and the card left as it
was. Now every refused press changes the card: "Already handled at the Mac" (or dismissed, or expired), in the
answered layout with Next. An answer that reached iCloud just after the Mac closed its request, which the relay used
to file away while the card said Answered, is now recorded as `late`, listed in the Mac record's `missed`, and the
`Closes` record saved again to wake the phone, whose card then says "Already handled at the Mac" and History "not
used". Needs a TestFlight build and the relay rebuilt. The earlier answer itself (what, where, when) is
task:2026-12-14/6km46j, below. Set aside by the owner (2026-12-14, "Not now",
decision:task:2026-12-14/yfcxr4/1sags5): card updates over APNs from the relay, which need an APNs key on the Mac.

**Done (2026-12-15): what settled a request handled elsewhere** (task:2026-12-14/6km46j, after
task:2026-12-14/yfcxr4). For a proposal or decision, the card's "Already handled at the Mac" and History now say the
answer, where and when ("Approved at the Mac, 09:24", "Answered at the Mac, 09:21: 6b"), from the Mac status's new
`settled` list. It rides in the Mac record's status text: no CloudKit deploy and no relay change; needs `bosun
update` and a TestFlight build. The same for a Claude Code window's own question or permission
(task:2026-12-14/pn02be), read from its transcript ("Allowed at the Mac, 09:24", "Answered at the Mac, 09:21:
Banana"); a bosun change only, needs `bosun update`. A live check on 2.1.347 found the phone's allow through the hook
recorded as a hook's, now counted when bosun noted the phone's answer; the phone's answer to a question worked as
built. Open: a key at the Mac on a window with the phone's hook (the live check's last step, waiting for the owner at
the Mac), a hook's deny, Codex and agy windows (their agents record no answer bosun reads), and checking the
transcript's shapes after a Claude Code update.

**Done (2026-12-05): the Lock Screen card comes back.** Settings' "Show the card" is a setting (off: no card, Siri's
included), and with it on a card starts by itself when bosun is open and a request is waiting that no card has shown;
a swipe means "not now". Set aside: push-to-start from the relay, so that a card starts while the app is closed (an
APNs key on the Mac; CloudKit cannot send that push).

**Built (task:2026-12-16/tk4npc): the card follows Waiting.** An answered card whose request has left Waiting moves
on a minute after its last change (to the newest request still waiting, or idle), and the app brings the card up to
date whenever its own list changes. It stays idle, not ended, when nothing waits (the owner's choice). It reaches the
phone with the next TestFlight build, the same one as task:2026-12-15/x89grr.

**Done (2026-12-05): a request closed at the Mac leaves the card** (branch `phone-closes`). The relay saves a
`Closes` record per Mac whenever its closed list changes, and its silent push wakes the app to take the request off
the Lock Screen card and out of Notification Center without the app being opened; every other background refresh
of the card reads the closes too. Before it is installed: the `Closes` record type and the
`bosun-closes-silent-v1` subscription made in Development and deployed to Production
([the design note](docs/design/phone.md#when-a-request-is-closed-at-the-mac)), and a check on the device, listed
in [the next build](docs/design/phone.md#the-next-build). iOS's limits stay: a silent push comes when iOS chooses
and never to an app swiped closed.

**Done (2026-12-06): a message to a busy window says it was delivered.** Tell a window to a busy agent ended as a
bare "Done", which read as if it waited on the agent's reply. Under the relay, `bosun send` now ends with how it
delivered, and the phone shows "Delivered, it takes it when its turn ends". It never waited on the agent: the
command is final as soon as `send` returns. The relay now also logs each command's request, claim and finish
times in `relay.launchd.out`, so a slow "Sent" can be traced next time. It reaches the phone with a bosun update, a
relay build and a TestFlight build.

**Done (2026-12-06): the app on an iPad** (task:2026-12-06/cnp2kj, branch `phone-ipad`). It ran as an iPhone app,
always upright. It is now an iPhone and iPad app: on an iPad it turns to every orientation and resizes in Stage
Manager and Split View, one window at a time; the iPhone stays upright. It needs a TestFlight build. Left: the
check on the iPad ([the next build](docs/design/phone.md#the-next-build)). Since then (task:2026-12-06/81qfq2 and task:2026-12-06/vye8dx,
branch `phone-ipad-followups`): in a narrow iPad window a card's answers stack rather than cut "Use recommended", and
the whole UI suite runs on an iPad too. The stacked answers need a TestFlight build.

**In review (2026-12-08): the phone's UI tests pass on an iPhone SE** (task:2026-12-08/5dxkmq, branch
`phone-small-screen`). On main with #221 (Waiting's fold), eleven tests failed on the SE. Eight assumed a big screen
and are fixed in the tests: they scroll to what the SE puts off screen, both ways, and wait for its first row. One was
a real fault: the Schedule editor's days were 42 points wide, below Apple's 44-point tap minimum; on a small iPhone
they now sit in two rows (four and three). The two compose tests are #217's (task:2026-12-08/0mtq9a).

**In review (2026-12-08): an item's thread follows while it is open** (task:2026-12-08/2mr6nc, branch
`phone-thread-fixes`). Seen on TestFlight 20261208.434: a reply sent on an item vanished for a while and came back,
bosun's answers and the reply's "filing" did not move until you left the page, and an item read "waits on you" with
nothing waiting. All on the phone: the faded reply now stays until the thread lists it, and an open item page reads
its Mac on its own ([the design](docs/design/phone-relay.md#compose-on-the-phone-task2026-12-07kyg4gd)). It reaches
the phone with a TestFlight build; bosun and the relay are unchanged.

**In review (2026-12-07): Schedule's Edit** (task:2026-12-07/gmqk1t, branch `phone-schedule-edit`). A Mac's page
showed its schedule with day chips and time rows that changed it when pressed, with nothing saying so. The page now only
shows what the Mac reported; Edit in the section's heading opens an editor for the days and the two times, and Review
opens the command sheet with only what changed, sent with Face ID. The Mac's password locks the days and the start time
there too, and a refusal that comes anyway says why in bosun's words. It reaches the phone with a TestFlight build, and
the refusal's words with a relay build; its device check is [the next build](docs/design/phone.md#the-next-build)'s
item 10.

**In review (2026-12-13): the wake without a password** (task:2026-12-13/1xsmb9, branch `wake-helper`, [the
design](docs/design/control-panel.md#the-wake-without-a-password)). The phone's Edit could change only Awake until:
the days and the start time move the Mac's wake, which needs `sudo`, and with no terminal bosun asked `sudo -n -l`
about the exact `pmset` command, which only a hand-written rule for those very values passed. `bosun settings
allow-wake`, once in Terminal, installs a root-owned helper that runs only `pmset repeat wakeorpoweron` for checked
days and a time, and a sudoers rule for exactly it; `settings set` then moves the wake with no password, so the phone
and the app change all three. `--off`, `bosun uninstall` and a `bosun doctor` line go with it. The phone's lock note
names the command (a TestFlight build). Left: the app's Save still opens Terminal for a wake change.

**In review (2026-12-08): the phone's lines say "you" once** (task:2026-12-08/j56fv8). A task composed on the phone
reached the orchestrator as "you you sent from the phone (task:..., accepted on the phone): ... (proposal on
task:...)". Compose's summary now starts at its verb, as every other phone answer's does, the line names no proposal
when it names the item already, a reply sent with events off says "you", and a decision's line ends "(decision:...)"
instead of "(decision decision:...)".

**In review (2026-12-07): compose on the phone** (task:2026-12-07/kyg4gd, with task:2026-12-07/1yrvs7's iPad button;
branches `phone-compose`, bosun's side, and `phone-compose-app`, the relay and the app; [the
contract](docs/design/phone-relay.md#compose-on-the-phone-task2026-12-07kyg4gd)). New work said or typed on the phone:
a round button floating above the tab bar (task:2026-12-07/8xwv2n, in review, which replaced the tab bar's slot; on the iPad, in the
content's bottom corner) opens a sheet, and Send behind
Face ID files it. bosun files it itself, `bosun phone compose` (which only the relay runs), as a task accepted on the
phone, or proposed when it reaches the Mac an hour or more late; the orchestrator retitles it, hands it over, answers
a question in its thread (`bosun ledger reply`) or files a note. Waiting's "From you" lists what I sent with what it
started and its thread, where a reply is a note, never an approval. It reaches the phone with a bosun update, a relay
build and a TestFlight build; its device checks are [the next build](docs/design/phone.md#the-next-build)'s item 9.
Not in it: the Siri shortcut (task:2026-12-07/z6kxgm, below) and the badge colour (task:2026-12-07/k5kakx).

**In review (2026-12-07): compose by voice** (task:2026-12-07/z6kxgm, branch `phone-siri-compose`, [the
guide](docs/phone-app.md#compose-by-voice)). "Tell bosun" (or "New task for bosun"), Siri asks what bosun should do,
then Face ID, and the words go as the compose sheet's Send sends them, to the Mac that reported last of those that
take compose; Siri says "Sent to Home" or why not. Also in Spotlight and Shortcuts as "New for bosun". It needs a
TestFlight build; its device checks are [the next build](docs/design/phone.md#the-next-build)'s item 11 (whether Face
ID shows over Siri, and whether Messages claims "Tell bosun").

**In review (2026-12-08): one chat composer** (task:2026-12-08/kpgg7q, branch `phone-composer`,
[design](docs/design/phone-composer.md)). The item thread's reply box and the compose sheet's editor, Dictate pill
and Send bar became one `ChatComposer`, the card the owner chose: the field across the whole width, growing to eight
lines (fewer at the largest sizes), the mic and Send under it, at the foot of both. Left: photos, by the owner's
choice later (task:2026-12-08/1amcsr: + at the tool row's left end, CloudKit assets, the relay's inbox, the window's
copy; its open questions first), since done (below). It needs a TestFlight build.

**Done (2026-12-09): photos in the composer** (task:2026-12-08/1amcsr, #227,
[design](docs/design/phone-composer.md#photos-transport-and-how-a-window-reads-them-built)). + in the composer (library
or camera), up to four photos, 2048 px without metadata; the relay fetches them after its claim and clears them from
iCloud in the finish; bosun keeps them with the item, the orchestrator reads them, `bosun delegate` copies them to a
Claude Code or Codex window (agy refused), and the morning prunes them 14 days after the item ends. Live on
2026-12-09: the CloudKit schema (`Command.photos`), bosun 99843f9, relay 20261209.937 and TestFlight 20261209.1027;
the device checks passed ([the next build](docs/design/phone.md#the-next-build)'s item 12, which says what was not
checked on a device).

**In review (2026-12-08): the phone's layout checks** (task:2026-12-08/xwtm96, branch `phone-layout-stress`,
[design](docs/design/phone-layout.md)). Overflowing pills and cut text reached TestFlight because the demo's names
are short and nobody looked at the largest text size. Now: a stress fixture of the longest names bosun sends; the
app's DEBUG measuring and the UI tests' column and overlap rules, `phone/build.sh layout`, on the iPhone SE and the
iPad's narrow column; `phone/build.sh gallery`, one page of every screen to send; shared one-line `Pill`,
`CountBadge`, `PillBeside` and `oneLineControl`; and the rule that a phone UI pull request is ready once the checks
pass and the gallery was sent. Left: the faults other tasks fix (task:2026-12-08/0mtq9a the From you pill, the To
picker and the circle; task:2026-12-08/kpgg7q the Dictate button; task:2026-12-08/2mr6nc the reply field), each
removing its line from `LayoutScreens.known` with its fix. It needs a TestFlight build for History's pill.

**Done (2026-12-05): proposals answered from the phone** (branch `phone-proposals`). The relay knows the kind
`proposal`: an answerable one (a task to accept, a plan on a task already accepted, a learning change, `gh pr ready` or `merge` on my own PR) is Approve
and Reject behind Face ID, in the app, the notification and the card, with its subtitle under the title; every other
proposal stays at the Mac. Before it is installed: the `subtitle` field on `Ask`, in the same Console pass as the
`Closes` type ([the design note](docs/design/phone.md#the-records)). Left: `change` on tap, swipe to hide until the
id changes, and `--answer` with the Answer record's name.

**Done (2026-12-05): Other… on a proposal** (task:2026-12-05/x176jk, branch `phone-proposal-other`,
[design](docs/design/phone-relay.md#other-your-own-words-about-a-proposal-built-task2026-12-05x176jk)). Besides
Approve and Reject, my own words about a proposal (typed or dictated, behind Face ID, at the Mac's proposals too)
reach the orchestrator as a `phone-note` on the item and a `phone-answer` event, or with events off as a phone message
to its window; never an approval. Left: the orchestrator's reply shown on the phone, and the check on the device.

**Done (2026-12-06): decisions reach the phone** (task:2026-12-06/19qvgk, branch `phone-choices`,
[design](docs/design/phone-relay.md#decisions-on-the-phone)). A choice put to me in chat (#172's 6a or 6b) never
reached the phone: the report sends only a window's own prompt and pending proposals. A choice only I can make is
now a `decision:` ledger item (`bosun ledger decide`, recorded by the repo window or the orchestrator), sent to the
phone as a question with its options as buttons, answered there or in chat, and handed to the work with `bosun
delegate --update`; it approves nothing. No phone build needed. Since then (task:2026-12-06/9sd47n, branch
`decision-followups`): the console's "needs you" lists open decisions, and the work they belong to waits on them
(`ledger list`, the console, a finish refused until they are applied; a drop takes them along). Then
(task:2026-12-06/sx1z9e and task:2026-12-06/971nnp, branch `decision-recommended`, ledger format 2): a decision's
recommended option (`decide --recommend`, the phone's ★) and a proposal's recap (`propose --recap`, at most 400
characters on 4 lines), whose first line the Waiting card shows under the title, as a decision's `--details`; it
needs a TestFlight build. Left: the check on the device.

**Done (2026-12-05): answers through Claude Code's own hook** ([design](docs/design/prompt-answers.md)). A question
whose title wraps on the screen (Claude Code 2.1.337 draws a bar before it) read as gone. Now a Claude Code window
started with the relay on takes the phone's answer to a question or a Bash command through its PermissionRequest
hook (`bosun hook decide`, `BOSUN_PHONE_BRIDGE`), with no keys; the keys stay the fallback, their check reading a
wrapped title, and `phone answer --json` names a `reason` on exits 3 and 4. Left for later: other tools' permissions
and cut or redacted commands through the hook (scope kept at today's limits), and the same bridge for Codex once it has a
decision hook (agy's: below, under agy).

**Done (2026-12-05): a request that comes late arrives quietly** (branch `phone-late-asks`,
[design](docs/design/phone.md#a-request-that-comes-late)). A request more than 10 minutes past its `sentAt` (the relay
just started, the Mac slept) gets its own text and buttons, passive with no sound, and the card updates without
alerting; a backlog never bursts; a push with nothing new arrives quietly; only a failed fetch keeps the loud generic
alert. Left: the check on the device (the next TestFlight build), and the filtering entitlement that would hide a push with
nothing new (requested from Apple 2026-12-05).

**Done (2026-12-05): #114's review minors.** `bosun init` can take a set Mac name away (`n`); a phone answer's reads
stay within its 50 s budget; a long session's signal file keeps its SessionStart line through a trim, which
`claude_state.adopt` needs; the design note says how a two-line Bash command reads on the screen check; `ledger spawn`'s
one-line error no longer names `--details`. Two agy dialogs of one model call sharing a phone ask id: below, under agy.

**In progress (2026-12-05): bosun's own look** ([design](docs/design/apps-look.md)). The knot without its light-blue
fill is in, on every picture made from it. On the phone so far: the colours (warm neutrals, navy ink, teal for the one
primary action, amber only where something waits on you), Waiting as an open list, the header with the knot and a
gear that opens Settings (three tabs), the card's colours, and the fonts (Atkinson Hyperlegible Next for titles, the
wordmark in Fredoka). Then short answer buttons on a choice with a recommendation: the button says Use
recommended, and the row (and the Lock Screen card) shows the option itself, with More opening the other options in
place. Then (#146) Waiting's sections with one meaning per colour (navy actions, teal only for working) and bosun's
ground on every screen in dark mode; and (branch `phone-look-followups`) the empty and error screens on that ground
too, an Appearance row in Settings (System, Light, Dark; System by default) and a launch screen with the knot and
the wordmark; and (branch `phone-logo-knockout`) the knot knocked out on the phone, its outline cut away, so it has
no bright rim on dark (the owner's pick of four options, 2026-12-05; check on the device with the next TestFlight
build). Still to come: `DESIGN.md` with its generated tokens, and the Mac app (bosun's window).

**Next, in order:**

1. **bosun's Mac side: the phone relay** ([design](docs/design/phone-relay.md), approved 2026-12-04). **Both sides
   are built:** the relay's phone side (pull request #111: `phone/Relay`, unlock-first answers, the "Needs you at the
   Mac" card and "Tell a window…") and bosun's (branch `phone-relay-mac`: `bosun phone report|answer|relay`, phone
   messages, the launchd job, and quit, `app remove` and `bosun doctor` naming the relay). The relay, a signed helper
   kept running by launchd, carries records between iCloud and bosun. With it:
   - a Claude Code window at a prompt appears on the phone, and your Approve, Deny, choice or reply reaches it;
   - a window takes a message from the phone;
   - Start works while bosun is quit.

   Its live runs passed on 2026-12-05: the Mac VM's relay part, and a phone answer typed into a real Claude Code
   prompt. Setup: [Setting up the Mac](docs/phone-app.md#setting-up-the-mac).

   It needs **a name for each Mac** (the owner's request, 2026-12-04, part of the install feedback). This item stays
   open for one part of it:

   - **Built:** `bosun init` asks for a display name (`BOSUN_MAC_NAME`), defaulting to the macOS computer name, and
     `bosun settings set` changes it. A fixed identifier (`BOSUN_DEPLOYMENT`) is set once, by `init` or by the first
     `bosun phone relay on`, so a rename never splits a Mac's records. The phone shows "From <name>: …".
   - **Open:** the name's field in bosun.app's Settings window, which waits for install-feedback item 4.

   Next and later:

   - the orchestrator's proposals approved from the phone, an approval of its own kind (the design's
     [Proposals on the phone](docs/design/phone-relay.md#proposals-on-the-phone)). Step 1 is built: each proposal
     that needs you is an ask of kind `proposal`, shown "Needs you at the Mac". Step 2 is built on bosun's side:
     Approve and Reject behind Face ID for `gh pr ready|merge` on my own PRs, task acceptance, plans on accepted tasks
     and learning changes (`answerable: true`; each card says what Approve does;
     `bosun phone answer --choice Approve|Reject`); the phone and relay still have to learn the kind (the design's
     "What the phone and relay need for step 2"). Later: a signed record of the approval, and a wider scope;
   - encrypting a prompt's text in iCloud;
   - the relay's release and a notarized install for other Macs;
   - the reviews' items left for later, listed in the design note's
     [Left for later](docs/design/phone-relay.md#left-for-later).
2. **The first end-to-end run:** bosun installed and running on a real Mac, a real request on the phone, answered
   there. Done on the owner's Mac (task:2026-12-05/s5k3zh, 2026-12-05, checked again 2026-12-14 on relay
   20261209.937): a question and a message both ways, CloudKit at login after a restart, 13 hours of polling with
   one throttle (its 30 s wait honoured). Left: what the relay logs after a 10-minute sleep, an hour on battery with
   the display asleep, and a minute offline. Since 2026-12-14 the relay's log dates every line and records its
   health changes, throttles and errors (task:2026-12-14/z2fag9), so these can be read from `relay.launchd.out`; it
   reaches the Mac with a relay build.
3. **The next build's list** in [docs/design/phone.md](docs/design/phone.md#the-next-build):
   - History's own source checked on a device (built in D3);
   - the card at large text sizes;
   - card mode's quiet path on a device, the card coming back, and the closes push;
   - a lost reply when saving a command;
   - recent commands on a Mac's page.

   Smaller items are listed there too.

4. **Before anyone else uses it:**
   - the product iCloud container and App IDs;
   - CodeQL over `phone/`;
   - an upload from CI.

### Other agents and other operating systems

**Done (2026-10-30): repo sessions on Codex.** A window runs Codex with `harness: codex` in
`sessions.yml`, or all of them with `BOSUN_HARNESS=codex`; the orchestrator stays on Claude Code.
Shared code goes through one interface (`Agent` and the `AGENTS` table in `lib/agent_state.py`), and
what differs at launch is in `lib/launch/<harness>.sh`. `tests/sandbox.sh mac live` runs both real
agents on a clean Mac. Design note: [docs/design/harnesses.md](docs/design/harnesses.md). The
installer's checks are split by OS and by agent ([docs/design/init.md](docs/design/init.md)).

**Done (2026-12-16): one window with fewer checks.** `permissions: skip` in a window's `sessions.yml` entry starts
its agent with its own flag for no permission checks (on `agy` bosun's hook then approves every command and holds
none for the phone), and `allow: [<prefix>, ...]` lists commands it runs without asking (Claude Code and `agy`;
Codex refuses it). Only by hand, shown on the window's border, in `bosun context` and `bosun doctor`
([docs/permissions.md](docs/permissions.md#one-window-with-fewer-checks)). Open: whether the orchestrator's guard
should also refuse a write to `sessions.yml` that adds either key (today `bosun config` refuses both keys).

**Done (2026-11-11): agents that say what they can do.** Each agent declares a `Profile` (its keys, statuses,
screens, connectors, turn-end report and setup text), so shared code names no agent and a test keeps it so
([docs/design/antigravity.md](docs/design/antigravity.md), Part 1). Behaviour is unchanged.

**Done (2026-11-12), as a preview: repo sessions on Antigravity.** A window runs `agy` with `harness: agy`, in
its `auto` mode, with a small plugin of bosun's installed into `agy` for its hooks and for letting allow-listed
`git`, `gh` and `bosun` commands past its sandbox; a window `agy` would start an unlisted MCP server in is
refused. Built and tested against a stand-in, in the smoke and Docker suites. **Next for `agy`:** the live run
on the real `agy` (`tests/sandbox.sh mac live agy`, which needs a person to sign in inside the throwaway VM),
which has not passed yet; until it does, windows on `agy` stay a preview. Then OpenCode and GitHub Copilot CLI.

**Done (2026-12-16): fewer `agy` dialogs.** A window's own `bosun ledger report`, as `agy` writes it (bosun by its
full path, one option a line, `\$` in its text), passes bosun's hook. Families of commands I name for a window
(`relaxed:` or `BOSUN_RELAXED`: `aws-read`, `aws-spot`, and `git-local` for bundles and local git chains) run
without asking, set only by me, with `git`, `gh` and `bosun` kept to their shapes
([design](docs/design/prompt-answers.md#relaxed-commands)). bosun's own git rules no longer approve what throws
uncommitted work or a stash away (`reset --hard`, a forced or path `checkout`, `stash drop`), so `agy` asks;
`git restore` stays approved (both decided 2026-12-16). Read-only lookups (`which`, `command -v`, `type`,
`kpsewhich` of TeX sources, a listed tool's `--version`), alone or chained, with `2>&1` and `|| true`, run with
the sandbox kept and never wait for the phone; `python -c` stays `agy`'s to ask about, since an import runs code.
`terminate-instances` and S3 writes stay in no family (decided 2026-12-16).

**Done (2026-12-16): `agy`'s prompts on the phone.** With the relay on, a command bosun's plugin leaves to `agy` is
asked of the phone first: its PreToolUse hook holds it (plugin 1.1.0, an hour's timeout) for up to
`BOSUN_PHONE_HOOK_WAIT_SECONDS`, Allow runs it once, Deny refuses it, and no answer leaves `agy`'s own dialog
([design](docs/design/prompt-answers.md#agys-prompts-on-the-phone)). A live run on `agy` 1.5.32 measured how long a
hook may wait and what each answer does after one. **Next:** a subagent's commands, and the same for Codex once
it has a decision hook.

**Done (2026-12-05), against the stand-in: each `agy` dialog has its own wait.** A waiting `agy` window said it
waited since its last model call, so two commands of one model call that `agy` asked about shared a phone ask id
and the second never reached the phone. bosun's PreToolUse hook now writes when it left a command to `agy`
(`askedAt`), and a dialog dates from the later of the two. Left for the live run: whether real `agy` fires the
second command's PreToolUse only after the first dialog is answered, which this relies on.

**Done (2026-12-06): what Codex does with a conversation bosun did not start** (stage A0 of adopting one). The live
suite's `adopt-facts` part recorded it on Codex 0.174.0 (`tests/sandbox.sh mac live codex --only adopt-facts`), in
[Agents](docs/design/harnesses.md#what-codex-0174-showed). Two of its facts are for the stages after it:

- a second writer gets a lock screen (bosun reads it as a question, so `bosun send` types nothing into it);
- a fork's turn-end reports list its parent's prompts.

Still open: which order of two writers makes that screen, and whether the background server takes part in it.

**Done (2026-12-06): recognising a person's Codex session** (stage A1). One rule, `persons_conversation` in
`lib/codex_state.py`, says whether a session file is a person's (`thread_source` `user` with `source` `cli` or
`vscode`; `cli` in a file from before `thread_source`), by the first lines A0 recorded. `vscode` is what a terminal
session says on a Mac whose Codex runs through its background server, which bosun took for no one's before. Every
reading of which session is a window's goes through it. The question is behind the agent table, `whose_conversation`
in `Agent`: Claude Code answers from its transcripts, `agy` says unsupported for now, and `bosun adopt` (A2) asks the
table ([Agents](docs/design/harnesses.md#whose-a-session-is)). The live run on 0.174 found two more 0.174 facts: the
input box ends at a rule (fixed with A1), and a repo's own MCP server switched off stopped the window (fixed in the
pull request stacked on A1's). Open: `agy`'s answer, once its conversation files are understood. The whole run on both fixes (89 of 98 passed)
failed the hand-over and the update's Codex parts because a Codex 0.174 window's shell tool timed out. The cause was
macOS holding the first launch of Codex's code-mode host, which Homebrew marks as downloaded, when a window started
it (most likely for a prompt on the VM's screen). A new marked file was held again, and so was a marked `codex`
itself, as a Homebrew upgrade leaves it. **Now `bosun launch` takes the mark off Codex's programs before a window starts
them**, each only once `codesign` confirms Apple notarized it for the team that signed `codex`; in the VM a host
with the mark taken off first started in 1 s, from a window ([Agents](docs/design/harnesses.md#the-code-mode-hosts-first-launch)).
`BOSUN_CLEAR_DOWNLOAD_MARKS=0` leaves the marks, and `bosun doctor` warns of one bosun cannot take off. The live suite
no longer opens the host first. In the VM a fresh install's windows and a window restarted after `brew reinstall`
ran their first commands at once. Claude Code from Homebrew's cask is held the same way (a marked copy in the VM), so `bosun launch` takes its
mark off too. Still open: a real Mac with Gatekeeper's assessments on, and a real `brew upgrade`. The update's Codex part has not passed
live yet: on the check of #196, the orchestrator's Anthropic key answered "Credit balance too low", and the update
waited out its 600 s.

**In review (2026-12-21): a live VM run stops before it boots on a refused key** (task:2026-12-21/zx382k). From
2026-12-16 every live run (Claude Code, Codex and agy) failed "the orchestrator reaches a session", after passing
on 2026-12-14. On 2026-12-21 the orchestrator's screen showed its first turn (`/bosun:chores morning`) stopped on
"Invalid API key", reading busy for about 250 s, and the sandbox's Anthropic key answers 401. `tests/sandbox.sh mac
live|try` now checks each key with its service before a clone boots, and the check, on every agent, shows the end of
the orchestrator's screen and the statuses it read. With a new key stored, live agy passed whole on 2026-12-21
(136 checks, this one among them). Whether the 2026-12-16 to 2026-12-20 failures were the same key is not on record.

**In review (2026-12-15): a `bosun pr-wait` no longer holds the day's start back** (learn:2026-12-14/408ekd). From
00:09 the orchestrator stayed on yesterday's conversation for hours only because a pr-wait ran in the background
(`shell`), which refresh never restarts. When its background work is only `bosun pr-wait` runs (the last Stop
signal's list, whole commands now kept there), today's conversation starts anyway, the waits saved for it, and the
check-in loop hands them over once its first turn is over (`lib/carried_waits.py`; design:
`docs/design/signals.md`). Still open: whether Claude Code's real Stop payload gives a background Bash its whole
`command` (the stand-in does; a live run shows it), and whether the restart ends the background shell as an update's
restart assumes.

**Done (2026-12-14): `bosun pr-wait --until ready` waits for a new pull request's checks.** Right after `gh pr
create` GitHub listed no checks yet, and the wait read that as every check passed (seen on #243). A PR with no checks
listed now waits for them; only one with none 5 minutes into the wait (`NO_CHECKS_GRACE`, `lib/pr_wait.py`) counts as
getting none, and is ready once mergeable.

**Done (2026-12-14): a yes on a condition is recorded as one** (learn:2026-12-13/3evxd5). `bosun ledger approve <id>
--quote '<words>' --once '<condition>'` and `bosun learn approve-once` record it in the item's history; `ledger list`,
`bosun context`, ledger.md and `learn --status` list it apart under FYI as approved once <condition>; `ledger approve
<id> --met` turns it into the approval of a plan or a learning change, and sends an exact call back to waiting on a
fresh yes. Design: `docs/design/approvals.md`.

**Done (2026-12-13): the morning refresh brings windows outside the window list along.** `bosun refresh` (and so the
morning's) went over `sessions.yml`'s windows only, so three windows `delegate --new` had opened stayed on an older
Claude Code while the rest moved on, and `bosun refresh <window>` on one of them printed nothing. It now goes over every
window open in the session: one bosun launched is restarted when idle and outdated, by its launch record (folder,
`--model`/`--effort`, agent), never moved to the configured model or a fresh conversation; one it did not launch (or
whose agent it did not start), whose agent exited, that is split into panes or whose folder is gone is left, saying so; a name neither listed nor open fails. A restart, listed or not, now also waits
while someone is typing in the window ([commands](docs/commands.md#bosun-refresh-and-bosun-launch)).

**Done (2026-12-12): `bosun window set`.** A listed window's model and effort are now changed by a command, not by
editing `sessions.yml` by hand: `bosun window set <window> --model M --effort E` (`-` for the default). It writes only
those lines, after a backup and only when the file reads back as that one change, keeps `adopted.json`'s copy of an
adopted window's entry in step, prints the undo (the same command with the old values), and leaves the restart to
`bosun refresh <window>` ([commands](docs/commands.md#changing-a-windows-model)). It came up switching an adopted
Codex window to a new model. Open: a window's other keys (`connectors`, `plugins`), if they are wanted by command too.

**Done (2026-12-12): a Codex window's version is the program's it runs**, not the session file's first `cli_version`,
which a resume keeps. A conversation started on 0.172.0 and resumed on 0.174.0 read as outdated, so every `bosun
refresh` would have restarted its window ([Agents](docs/design/harnesses.md#which-version-a-window-runs)). Codex
0.177.3's facts are recorded beside it ([Agents](docs/design/harnesses.md#what-codex-0177-changed)); the live VM ran
its windows and connectors parts on it with `gpt-6.3-astra`.

**Next: Codex launches without `-c`.** Codex 0.175 deprecated `-c` and keeps it only for a frozen list of legacy
keys. Every key a launch passes is on that list (`lib/launch/codex.sh`: the writable roots, network access, the
update check, `notify`, the effort and `mcp_servers`), and nothing warns. When Codex removes `-c`, though, every
Codex window stops starting. The task is to move each key to its dedicated flag or profile, and to the configuration
Codex reads where it has none, before then. Each step gets a live VM run.

**Done (2026-12-06), against the stand-ins: `bosun adopt`** (stage A2, and A3's config steps as bosun commands).
`bosun adopt <window> <id> [--harness <agent>] [--add] [--replace] [--dry-run]` and `adopt --forget` hand a
conversation you started yourself to a repo window: the read-only preflight (`--dry-run`: whose it is, no process
holding it, its folder and origin, the agent logged in, the mask), the claim through the agent table (Codex and
Claude Code; `agy` refuses until B5), `--add` writing the window's `sessions.yml` entry after a backup and only when
nothing else in the file changes, the adoption prompt at the window's first start, and a lost conversation refused
rather than started blank. `bosun settings set` takes `BOSUN_REPO_MASK`, and every set says its backup and its undo.
So A3 is commands only ([projects.md](docs/design/projects.md#stage-a3-the-window-goes-live-your-steps-tier-2)).
Open: the paid live check (`mac live codex --only adopt`); how to close one window remotely before an adopt
(`bosun adopt` refuses while the window is open in bosun's session, and there is no `bosun close <window>`).

**Done (2026-12-14), against the stand-in and a read of agy 1.5.30 on a Mac: `bosun adopt --harness agy`** (stage
B5). Whose an `agy` conversation is and its folder come from `agy`'s own index (`conversation_summaries.db`, read
read-only), who holds it from `lsof` on its file and presence lock, and the claim is an entry in `agy-sessions.json`
under a lock. `agy`'s hooks go by the conversation a subagent serves (`rootConversationId`, its changelog's 1.5.22),
so a subagent's turn in a resumed window is not stopped as a wrong resume and never takes the window's name. A
skill's files in `~/.agents/skills/` no longer refuse every `agy` window. Open: the live run (`mac live agy`) with an
adopt step and a recorded subagent payload, and B4's allowlist decisions (`git worktree`, `gh pr ready`, the update's
note).

**Done (2026-12-06), against the stand-ins: the three agents side by side** (stage B1 of the projects plan). One
`sessions.yml` with a Claude Code, a Codex and an `agy` window, started together, listed, sent to, each handed a
task that is reported, refreshed and restarted for an update in the conversation it had: the smoke section
`three-agents` and the Docker first day's `the_first_day_mixed`. It made the Codex stand-in read a paste as one
prompt (bracketed paste, as Codex does) and the `agy` stand-in act on a hand-over's ask alone, and a task moved to a
Codex or `agy` window no longer tells it to use a subagent, which only Claude Code has. Its follow-up made the Claude
Code stand-in read a paste as one prompt too, and the Claude Code and Codex stand-ins run a hand-over's ask as the `agy`
stand-in does, so each window files its own report; the section keeps only the restarts no other section makes (refresh's
of the Codex window, Codex's and `agy`'s for an update), about half its time (158 s to 74 s, run back to back).

**Done (2026-12-20), from Codex 0.179's source, against the stand-in and a live Codex 0.179: a Codex window with its
sidebar open.**
0.179 draws its sidebar (a file it shows, a side chat) and its Command Center beside the conversation, behind a dim
`│` on every row. `send` and `refresh --restart-idle` read the box's row with the sidebar's text on it as unsent
text, and refused until the sidebar was closed by hand. bosun now reads the box in its own pane, and pastes only
while every pane beside it says at its foot that the conversation has the keys: a sidebar with them takes a paste
in its search, so then `send` refuses and says why. In a pane narrower than 100 columns the sidebar with the keys
fills the screen; there, and with any other view in the box's place, `send` refuses too ([Agents](docs/design/harnesses.md#what-codex-0179-showed-a-sidebar-beside-the-conversation)).
The phone's readers of a window's dialogs and questions read them in the pane that shows them too, and press a key
only while the sidebar lacks the keys ([Prompt answers](docs/design/prompt-answers.md#codexs-edits-and-questions)).
Open: what the Command Center and a side chat say at their foot (until then `send` and the phone refuse beside
them, but beside the default mode's question panel, which keeps the keys while open: there the phone answers
unless the pane beside it names keys of its own).

**Done (2026-12-21), from a real agy 1.6.1 window, read only, and against the stand-in: agy 1.6.1's placeholder is
no unsent text.** 1.6.1 draws in true colour, and in the Solarized dark scheme its faint placeholder ("Auto mode:
...") is no grey, so `send` and `delegate --update` refused an idle window for unsent text. The box now holds only
the placeholder when all its text is in the colour that ends the footer and the footer shows its hint, in any colour
scheme; the banner 1.6.1 shows above the box changes nothing in the reading ([Antigravity](docs/design/antigravity.md)).
The live run on a key (`BOSUN_SANDBOX_AGY_ONLY=screens`) showed typed text in the default colour, which `send` will
not paste onto, and a pasted prompt run; on a key agy runs in its default mode, with no placeholder and no banner.
Open, for a signed-in run (a person signs in): the Auto mode placeholder after a turn, and a paste and Enter with
the banner up.

**Done (2026-12-21): an agent typed in a window's shell reads as one started outside bosun, not as no agent.** agy
1.6.1 exited in a window and was started again there by hand (`agy --conversation=<id>`), with none of bosun's launch
mark, hooks or settings: `send --list` said `no-agent`, `send` and `delegate --update` refused "not running an
agent", `refresh` would have counted a failed relaunch, and the watchdog guessed at a trust screen. Such an agent is
now `started outside bosun` in `bosun sessions` (from each module's `launch_settings`), `agy:outside` in `send
--list`, and `send`, `refresh` and the watchdog each say to quit it there and run `bosun refresh <window>`
([Antigravity](docs/design/antigravity.md)). bosun still never adopts it. Open: why agy 1.6.1 exited at 10:21 that
day (its log says only "CLI program exited", which it says for its quit keys and for a SIGTERM alike; it may have been
quit by hand).

**Done (2026-12-22): an agent that exits in a window leaves its time and status, and the line that starts it again.**
Nothing recorded why a window had no agent, and the shell left there invited typing the agent's own command, which
starts one outside bosun. The window's launch command now goes on to `bosun hook agent-exit`, which records the time
and the exit status and prints `bosun refresh <window>` there; `bosun sessions`, `send`, the menu bar app, the
console and the phone show it (`lib/agent_exit.py`; [Agents](docs/design/harnesses.md#an-agent-that-exits)). The
exit itself starts nothing; the morning run starts a listed window's agent again, as before.

**Done (2026-12-23): the orchestrator is told when an agent exited in a window that holds open work.** The exit was
shown only to whoever looked, so handed-over work could sit in a window with no agent. The watchdog's `agent-exited`
check now sends one alert and queues one event per exit, 10 minutes after it, if the window still has no agent and
holds an open ledger item. It starts nothing ([Watchdog](docs/watchdog.md#the-checks)).

**Done (2026-12-25): an `agy` window is not taken for one of the same name under another bosun.** bosun found a running
`agy` by its window's name alone, so an `agy` of that name under another state folder (a second smoke suite's, side by
side) counted as this window's, and its restart was refused (task:2026-12-25/0vmam7). The launch now writes down the
window's log file, and only a process with that path is the window ([Antigravity](docs/design/antigravity.md)).

**Done (2026-12-22): a permission dialog left open for 15 minutes alerts once, also in an agent started outside
bosun.** Such an agent has no record and no hook, so a dialog in its window stopped unattended work for hours with no
alert. The watchdog's `waiting` check now reads the dialog from the window's screen (`Screen.permission`, one reader
per agent; `lib/dialog_waits.py`), names the window, the command and the wait, and queues the same line once for the
orchestrator ([Watchdog](docs/watchdog.md#the-checks)). Open: `agy`'s dialogs about a file, a URL or a tool are read
by the words in its program, never seen live.

**Next on Codex:** the orchestrator (a system prompt, chores without a plugin, the guard and approvals on its
own hooks and sandbox; hooks stop at a review screen, so this needs thought); noticing a revoked login;
its sessions in the Impact stats and the learning digest (`Harness` in `lib/learn_digest.py`); a real GitHub
login inside a session, which so far has only been run with a stand-in `gh`; per-task effort on a running
session; running without Claude Code at all (`bosun init`, `install.sh` and `bosun doctor` still need it).

**Planned (2026-12-06): windows on any mix of agents, and a person's own conversation adopted.** Stages A0 to A3
bring a repo outside the mask under bosun as a Codex window that resumes a conversation started by hand (Codex 0.174's
facts live, recognising a person's Codex session, `bosun adopt`, then the owner's steps); B1 to B6 make Claude Code,
Codex and `agy` dependable side by side (the three in the smoke and Docker suites, wording per agent, Codex
`waiting`, `agy` out of preview and its window adopted, `bosun init` asking an agent per repo). Design note and the
decisions taken: [docs/design/projects.md](docs/design/projects.md). Paid live runs: 10 dollars in all, about 6 of it for A0 to A2.

**Next OS: Linux.** `lib/platforms/linux.sh` is the easy part. What else assumes macOS: `install.sh` and the
launchd templates (and the jobs `bosun update` reloads), `pmset` and the wake, `caffeinate`, `osascript` alerts, `dscl`, `date -j` and `lsof`'s flags.

### Projects

**Planned (2026-12-06): Project as a first-class type.** A project has one or more repos (one each today) and on
each Mac the windows that work on it; it is a ledger kind (`proj:<slug>`), an item's project is computed from its
repo, and workstreams stay as they are, layered under projects. Stages C1 to C7: the ledger kind and its commands,
the scope (the projects' repos plus `BOSUN_REPO_MASK`, which keeps working), windows that know their project, a
project made for new work (the orchestrator with my quoted words, else a proposal), the console's filter, the
ontology's `project/<slug>` and learning by project. D1 to D4 bring the project and the agent to the phone's cards,
Live Activity and notifications (a new `Ask` field, after a CloudKit schema deploy), and History with a search bar,
grouped by project, over a year and 5,000 entries. Design note:
[docs/design/projects.md](docs/design/projects.md).

### Impact (productivity) stats

**Why:** after a week or two of real use the question is no longer what bosun did but what it
changed: do I deliver more, faster, for how many of my own hours and at what cost, and what did
the learning and the knowledge base save? The Stats view counts activity; it cannot answer that.

**What we know:** design in [docs/design/impact.md](docs/design/impact.md) (accepted 2026-10-26):
honesty principles (measured and estimated look different, sample sizes everywhere, my own
baseline from before bosun as a band, confounders named, drill-down to the items, people as
counts only), every metric's definition, a daily read-only collector and an Impact page. Merged PRs
per week and time to merge can move apart, so the page must show both.

**Phases:**

- **A.** `bosun impact collect` (a GitHub and transcript snapshot) and the first Impact page:
  PRs merged per week against the baseline, time to merge, reviews given, agent busy time against
  my touch time (leverage, an estimate), tokens and cost per week and per merged PR, where agent
  time went. Plan: [docs/plans/impact-phase-a.md](docs/plans/impact-phase-a.md).
- **B0. Cost per task** (next, ahead of B; added 2026-10-27). Subagents carry about two thirds of
  all spend, so overhead is the smaller lever: attribute every session and subagent turn's cost to
  the ledger item it worked on (the item a hand-over or report names, else the window's active
  item), and show cost per item, per task type and per outcome (done, merged, dropped), with the
  most expensive items and types against what they produced. This shows which kinds of work are
  costly for what they deliver, before any tuning (effort, model, subagent use) is chosen.
- **B.** Lead time from merge to production and deploy frequency, from the site's deploy
  announcements; quality next to speed (review rounds per PR, CI passing on the first push, reverts
  and follow-up fixes); the flow funnel from ask to production with the median time at each step.
- **C.** Instrumentation for what learning and knowledge save: a class on each learn finding and
  recurrences of that class before and after its fix, events for each use of the knowledge base or
  a memory note, and time saved as a calibrated range. Collect from C's launch; show after two to
  four weeks.
- **D.** Polish, a weekly summary for the Monday standup draft, maybe a monthly report.
- **Overhead.** What bosun itself costs (check-ins, events, notifications, resumes, messages
  between sessions) against the work, the context each window re-reads, guardrails that show the
  work holds, and watchdog warnings; then measure the overhead fixes before and after. Plan:
  [docs/plans/impact-overhead.md](docs/plans/impact-overhead.md).

**Status:** Phase A merged (2026-10-27; daily collection with `BOSUN_IMPACT_COLLECT=1`); overhead panel and guardrails merged
(2026-10-27); overhead fixes merged (2026-10-27/28). B0, cost per task, built (2026-10-28, plan:
[docs/plans/impact-cost-per-task.md](docs/plans/impact-cost-per-task.md)). Page rework (2026-10-29):
"Your time and agent time" with leverage before and since, "What learning has produced" from what
learning and the knowledge base already record, and the overhead diagnostics moved to
`#/impact/internals`. Next: Phase B.

### Approvals for outward calls

**Why:** every outward call of the orchestrator opened a permission prompt after I had approved it
in chat (over a hundred in six days), and an unanswered prompt blocked everything, once overnight.

**Built (2026-10-21, `BOSUN_APPROVALS_ENABLED`, design: [approvals.md](docs/design/approvals.md)):**
proposals carry the exact call; `ledger approve --quote` with my words lets exactly that call
through once (a PermissionRequest hook checks my words in the session's own prompts); unapproved
outward calls are denied at once instead of waiting; standing classes `pr-review-traffic` and
`pr-housekeeping` for routine traffic on my own PRs, listed in the check-in. Since then
(2026-10-21 to 10-23): a PostToolUse hook closes the proposal an approved call carried out (a
failure records `approval-failed`); a re-review request is checked against the live PR first (no
thread awaiting me, no newer review; bot reviews never count); the guard judges the command a
wrapper (`timeout`, `env`, `xargs`, ...) runs, and denies an approved command with more around it.
Since 2026-12-05 my yes to a plan counts for a proposal recorded right after it when the plan showed exactly
that call for that item (since 2026-12-14 a plan with no spec by its own text, which crashed `ledger approve`
before); and what my words approve is the orchestrator's judgment by its instructions
(`policy.md`), no longer a word list (`lib/approval_words.py` checks only that the quote is my words, typed
after the proposal). And a Stop hook (`bosun guard --stop`, `lib/plan_check.py`) sends the orchestrator's turn
back once while its plan shows an outward call that is not a pending proposal as shown; an entry
that names only pending learning changes is skipped, since the commands it quotes are what to avoid (2026-12-12). Next: a runner for the
eval set `evals/approvals/cases.jsonl`, which today only collects the cases (real replies, the plan they
answered, what each approves). Also since 2026-12-05, approving ahead of time: `bosun ledger pre-approve <mypr
id>... --quote` records a grant for merges (and marking ready) of named PRs of mine, until a time and for a number of runs each;
the guard then lets a proposed `gh pr merge|ready <its URL>` through without a new yes once the PR is ready, and a
re-queue after a merge-queue drop (`bosun queue-watch`) the same way; the phone can give one behind Face ID, from a
card listing the PRs and when it ends (`--offer`) (design: approvals.md, section 6).
Since 2026-12-13 my yes in chat to a plan (a proposal with no exact call) is recorded too: `ledger approve
--quote` ties it to the plan's text, as a yes on the phone is, lets no call through, and `ledger resolve <id> done`
closes the plan (it had refused, and two yeses to plans went unrecorded: learn:2026-12-12/8vqc82). A plan is
done once the outward calls it needs are proposed, each then waiting as its own proposal (decision a1hs02); the
free-text cases A11 and A14 check that it is resolved then, not left open until the message is sent.

A PR counts as ready only on a report with `--ci green` and nothing open after its last hand-over. Since 2026-12-23 a
pre-approval also takes a report of `--ci none` with nothing open, in a repository without CI, once the guard sees on
GitHub that the PR gets no checks (approvals.md, section 6; task:2026-12-23/4g62kb). Standing approvals do not.

Since 2026-12-16 the guard also denies the orchestrator a write to `sessions.yml` or `bosun.env`, and setting what
widens a window or points bosun at other such files (`BOSUN_*_FLAGS`, connectors, plugins, `BOSUN_RELAXED`,
`BOSUN_SESSIONS_FILE`, `BOSUN_CONFIG_DIR`), even for one command, as far as it reads them (task:2026-12-16/2eztgg,
task:2026-12-16/evjyec). Reading them passes; code that names them asks.

**Next:**

- Make it hard to show an outward call that is not recorded: a Stop hook on the orchestrator that checks
  each numbered line under *Needs your approval* that holds an outward command against the pending
  proposals, and sends it back to record them before the reply ends (2026-12-05: twice shown unrecorded;
  a yes to such a plan now counts when the call is recorded exactly as shown).
- Pre-approvals: revisit the defaults (24 hours, 3 runs) after a week of use (decided 2026-12-05 to keep them
  until then); a live grant's own card on the phone (today `ledger pre-approvals` lists it); more calls than
  merge and ready only by a new decision (messages never).
- After a week of `ledger approvals --auto` data, revisit the standing classes (kept strict for
  now): re-review bumps after an addendum, "reviewed" notes on other people's PRs.
- The same hooks for repo sessions that run in a prompting mode (`repo_session_settings`), if a
  site needs it. Repo sessions run in auto mode by default (`--permission-mode auto --chrome`, see
  [docs/permissions.md](docs/permissions.md)), which prompts only after blocking several actions in
  a row; a site that sets `--dangerously-skip-permissions` never gets a prompt.

### Local web console

**Why:** the ledger, the state directory, the logs and the prompt files are only reachable through
`bosun ledger`, tmux panes and asking the orchestrator. That works for one item at a time and
poorly for questions across many: what is open and who it waits on, what last week produced,
which learnings were applied, what the policy says right now.

**What we know:** design in [docs/design/console.md](docs/design/console.md) (accepted
2026-10-20). A read-only, local-only (`127.0.0.1`, a token) page served by `bosun
console` with stdlib `http.server` and one static page, no build step and no new dependencies.
It reads the ledger as a snapshot (never its lock) and never touches the panes. Views: Ledger,
Sessions, Stats, Learning, Library; a graph of the ledger is phase 2. Write actions are out of the
MVP; later ones only queue an instruction to the orchestrator. (Since built: the Knowledge view,
whose review decisions are the console's one direct write, local data only; Learning and Library
are now titled Improvements and Config.)

**Steps:** (1) skeleton and security, (2) ledger list, item page and "needs you", (3) sessions and
health, (4) stats, (5) learning and library, (6) polish; then the graph, code-volume stats and
site-file editing.

**Status:** steps 1 to 3 built (2026-10-20): `bosun console` with the security rules, the
shell page and `/api/version`; the Ledger list (state groups, filters, search, sorting, in the URL),
the "needs you" strip and the item page (lineage, links out, outreach, said, history), with
`/api/items`, `/api/items/<id>` and `/api/needs-you`; the Sessions view (a card per window) and the
health panel (watchdog checks, morning and chores runs, events, Slack watcher, login, flags), with
`/api/sessions` and `/api/health`, and windows waiting at a prompt in "needs you". The page got a
small design system (light and dark, state colours, a sticky top bar with the "Needs you" count).
Step 4 (stats) built: `/api/stats?days=7|30|90` with each metric defined in the design note, inline
SVG charts, and a node-based check of `app.js` in a fake DOM (skipped without node). Step 5
(learning and library) built: `/api/learn` (runs, `learn:` items, findings remembered, reports by
key), `/api/library` (repo and site files by opaque key, config masked, effective task types,
memory notes opt-in) and a safe Markdown renderer. The Knowledge view (knowledge MVP 2) built: its
review queue is the console's one write. The Ontology page got its tabs (2026-10-21):
Briefing (the home), Constellation and Raw data, with the Metro map on the roadmap (4a). Next: step
6, polish.

### Confluence mentions for tech-design reviews

**Why:** the chores find tech-design (TD) review requests only through Slack. Jira and Confluence
notifications reach Slack as app DMs whose text the Slack search tools do not return, so a request
made only by @-mentioning someone on a Confluence page or comment is missed.

**Idea:** in step 3 of `orchestrator/plugin/commands/chores.md`, also search Confluence for pages
and comments in the scan window that mention me (CQL along the lines of
`mention = currentUser() AND lastmodified >= now("-24h")`), and upsert `td:<page-id>` items for
them like the Slack path does.

**To check first:** that the Confluence MCP server's search tool accepts that CQL with the
configured credentials, and how to get my account id if `currentUser()` is not supported. Add the
search tool to the `allow` list of the site settings file (`BOSUN_ORCHESTRATOR_SETTINGS`).

### Outreach follow-ups

**Why:** outreach (`out:` items) shipped with Slack fully handled and the other channels handled
by procedure, not code.

**Open:**

- **Reply detection beyond Slack.** Only Slack replies are matched in code (`ledger seen` finds the
  thread or DM of a sent message). For GitHub and Jira the chores read the comments after the ref;
  Confluence likewise; for email they ask me. Next: match comment URLs (GitHub, Jira) the way
  Slack threads are matched, and read and send email through an email MCP server if one is
  configured (then `email` stops meaning "you send this").
- **Moving outreach to another item.** Work often starts as a mention and continues as a PR
  (`mypr:`). Outreach stays on the mention, which therefore cannot be closed until it is answered;
  a `ledger reparent <out-id> <item>` would move it. (The work itself now moves on as a task
  spawned from the mention, which helps; the outreach's parent is still fixed, since it scopes its
  id.)
- **Repo sessions started without a hand-over** are invisible to the ledger and never got the
  task rules, so they do not know outreach. A short rule in the drain prompt, or a site `CLAUDE.md`, would cover them.
- **One reply for several items.** `ledger sent` takes several ids (one message, recorded on
  each); `ledger replied` does not, since each item needs its own one-line answer. Today: one
  `replied` per item with the same `--evidence`; `record-source` links the permalink to one of
  them. Worth a multi-id form only if that turns out common.
- **Overlap by thread.** `reach-out` warns on the same parent and person; a draft has no thread
  until its message is proposed, so drafts meant for the same thread under different parents are
  only caught by the chores' comparison (step 5).
- **Follow-ups are counted as nudges.** Every message after the first (`ledger sent` on an item
  already sent) counts towards `max_nudges`, also a follow-up that adds to the question rather than
  chasing a reply, so it uses up the nudges. Record which messages are nudges and count only those.
- **Expected-by dates.** `expect_by` is shown, not acted on. If wanted, the chores could propose a
  nudge once it passes, whatever the business-day rule says.
- **More free-text cases:** ambiguous parents (several items fit), the last nudge turning into a
  proposal to give up (`no-reply`), and replies that answer only part of the question.
- **When things happened, beyond outreach.** `ledger sent` and `replied` take `--at` (and a
  Slack ref's own time). Other facts are recorded hours late too: two days of real sessions had
  PR merges, approvals and change requests recorded 1 to 16 hours after GitHub's time, and
  messages posted by a repo session or by me recorded at the next check-in. They only live in the
  note today, and nothing computes on them; a `transition --at` (kept as `happened_at` in the
  history entry) is worth it once a report or a rule reads state times.

### Unattended AWS SSO browser approval

**Why:** `ensure_aws_sso` skips the login while credentials work, and profiles on a shared
`[sso-session]` refresh silently. But when the Identity Center session itself expires, `aws sso
login` opens a browser page that needs a click. Unattended, the morning step times out after
`BOSUN_LOGIN_TIMEOUT` and posts a macOS notification.

**Options considered:**

- **Approve from the phone:** run `aws sso login --use-device-code --no-browser`, capture the
  verification URL and code, and send them to me (for example a Slack DM to myself, or via the
  orchestrator's Remote Control session). This needs no browser automation, and the approval
  still happens with me present. Preferred.
- **Click the button automatically:** drive Chrome, either through AppleScript JavaScript (needs
  Chrome's "Allow JavaScript from Apple Events", which may be blocked by device management) or
  through a headless Claude `--chrome` session. More moving parts, and the identity-provider login
  in front of it (password, MFA) cannot and should not be automated.

**Status:** punted; it only matters when the Identity Center session expires, which the
shared-session setup made rare. On an early run the session had expired and `aws sso
login` still completed unattended in seconds, because the browser was signed in to the
access portal. A click is needed only when that browser session has expired too.

### Windows first, sign-ins after (2026-12-14)

**Why:** after a restart, the login start ran setup before `bosun start`, and an AWS SSO login waited its whole
`BOSUN_LOGIN_TIMEOUT` (5 minutes) for a browser click with no tmux session at all.

**Done:** `bosun morning` runs setup in the background and starts the windows once setup is done or one of its steps
says it waits for you (`setup_waits_on_you` in `lib/setup-helpers.sh`: `ensure_aws_sso`'s browser login and the new
`run_sign_in`); it logs and notifies what waits and until when, and its failure is still the run's problem.

**Done, after it:** `bosun status --json` and the menu bar name a sign-in that still waits once the windows are up
(`setup_waits`, a field added under contract 1, and a detail line "Setup waits for you: ..., until HH:MM"), from
`setup-waits-<session>.txt`, the record the morning keeps in the state folder while setup runs (`lib/setup_waits.py`).

### Hard enforcement for opening new windows

**Why:** starting a Claude session (`bosun delegate ... --new|--start`, which use
`bosun send --new|--start`) is approval-only by policy, not by a permission rule, to avoid a
second prompt after approving the plan. If the orchestrator ignores
the policy, nothing stops it.

**Idea:** make `send --new` require a matching pending ledger proposal (and resolve it), or cap
new windows per day in `bosun send`.

### The tmux server outlives the terminal app (2026-12-06)

**Why:** a force-quit terminal app took bosun's tmux server and every window with it: macOS ends every process
of an app's coalition, and a server a terminal's shell started stays in it. `bosun start` then brought back only
the window list's windows; the ones opened with `send --new` were opened again by hand.

**Done:** launchd's job `<label>.tmux` starts the server, which `bosun start` kickstarts when it finds none; the
launch records say which windows are open (tmux's `window-unlinked` hook marks a window closed, `bosun stop` all of
them), and `bosun start` reopens the `--new` windows a loss took, never one closed or open at a stop. `bosun doctor`
warns about a server that belongs to an app. Design: `docs/design/tmux-server.md`.

**Open:**

- An install already running keeps its server in the terminal's coalition until the server next starts (`bosun
  stop`, then `bosun start`, or a restart of the Mac). `bosun update` could say so in its summary, or restart the
  server itself when no window is busy.
- Whether a SIGKILL of the whole coalition (rather than a SIGTERM) leaves anything the reopen needs: the launch
  records are written before the loss, so it should not; no real force-quit has been tried against the new server.

### Disk space and finished worktrees (2026-12-09)

**Why:** the worktrees folders and the Mac VM suites' kept runs filled the disk with nothing to say so; a cleanup by
hand found dozens of finished worktrees, each a full checkout.

**Done:** the watchdog's `disk-low` (below `BOSUN_DISK_WARN_GB`, 20 GB) and `disk-critical` (below
`BOSUN_DISK_CRITICAL_GB`, 5 GB), naming bosun's biggest folders; `bosun worktrees`, which lists the windows'
worktrees and which are done (merged or closed, clean, nothing beyond the pull request, no process or window in it;
detached builds named like `BOSUN_WORKTREE_PRUNE_DETACHED` after 2 days); the morning run's one decision to remove
them, carried out by the check-in loop only after you answer, each worktree checked again, never `--force`; the
orchestrator's policy leaves a decision bosun carries out itself to bosun (free-text cases D7 and D8). A file a
report names is kept in bosun's state folder (`findings/`, lib/findings.py) and the report names the copy, so a
worktree held only by its findings file may go too (`ledger keep-findings` for the reports from before).

**Open:**

- Worktrees beside repositories no window names (an old repo window's) are not looked at.
- Findings files no report named (written but never reported) still keep their worktree; `bosun worktrees` lists
  them as untracked files. The files reports named in the main checkout itself are copied too but stay there.
- `bosun ledger prune` removes old items but not their `findings/<item>/` folders.
- The VM suites' kept runs are pruned to the newest five by `tests/sandbox/mac.sh`; the disk alert names their
  folder but nothing offers to remove more.

### Repo windows start on the current default branch (2026-12-20)

**Why:** a repo window reads `CLAUDE.md` and its project settings (hooks) from the checkout it starts in; the bosun
window's checkout sat a week behind `main` on `main`, so it never ran the edit hook merged in between, and broke the
line limit again. Design: [design/window-checkouts.md](docs/design/window-checkouts.md).

**Done:** `bosun launch` fetches a repo window's default branch and fast-forwards its checkout before the agent
starts (`lib/window_checkout.py`; on its default branch only, no changes in tracked files, never the folder bosun
runs from; `BOSUN_FAST_FORWARD_CHECKOUTS`, on by default, your choice of 2026-12-20); `bosun doctor` warns of a
checkout behind its default branch. `fast_forward: false` in a window's `sessions.yml` entry keeps a checkout that
something else runs from (a scheduled job) where it is (2026-12-24), and `bosun config sessions` sets it on your yes
(2026-12-25).

**Open:**

- A window that runs for days still reads the files it started with; nothing restarts it when `main` moves (a
  `bosun refresh` does, and fast-forwards on the way).
- A checkout on another branch is never touched, whatever it is behind; a finished branch left checked out keeps
  its window on it until you switch.

### Watchdog follow-ups

**Why:** the watchdog (`lib/watchdog.py`) started deliberately narrow, to keep false alarms out.

**Open:**

- `ledger-stuck` watches `delegated` (review requests and tasks), counted from the hand-over or
  the latest report, and skips items waiting on open outreach or tasks whose PRs all wait on
  review. `my-pr` items in `addressing` are the same situation for fix-my-pr tasks; add the state
  to `STUCK_STATES` once the threshold has proved quiet. Better: the ledger knows when any
  hand-over awaits a report (`ledger delegation <id>`: `awaiting_report`, `at`, `window`), for
  every kind; `ledger-stuck` could alert on that instead of on states.
- A second sink (for example a webhook URL) is one more function in `SINKS`.
- A watchdog that crashes cannot alert about itself; `bosun doctor` reports a stale last run,
  and its output is in `watchdog.launchd.err`.

### Urgent watchdog alerts outside the awake window (P2)

**Why:** the watchdog sends alerts only on scheduled days between `BOSUN_START_TIME` and
`BOSUN_AWAKE_UNTIL`; anything it finds outside that window is held until the window opens (for
example 08:00). That keeps nights quiet, but some problems may be worth hearing about at once,
such as a Claude window waiting at a prompt while I am still at the desk in the evening.

**Idea:** a config key naming the checks that alert immediately, whatever the time, for example
`BOSUN_WATCHDOG_ALERT_ANYTIME="waiting,ledger-stuck"` (check names from
`bosun watchdog --list`; empty, the default, keeps today's behaviour). The awake-window test
in `lib/watchdog.py` would skip those checks; de-duplication already keeps them to one alert per
problem. The watchdog only runs while the Mac is awake, so this cannot reach me during sleep.
`login-expired` is the first candidate: an expired Claude Code login found in the evening or
on a weekend now alerts only when the window opens (with the morning run's own failure), so
the time until then is lost.

**Status:** not urgent; recorded only.

### Closed lid and API stalls (P2)

**Why:** with the lid closed and no external display, macOS sleeps whatever `caffeinate` asserts,
and only wakes briefly in the background (dark wake). Over one weekend the hourly check-ins kept running in
those brief wakes, and several orchestrator replies in one night ended in "No response from API"
after hanging for minutes each. The
morning run's SSO login then timed out because no browser approval was possible. Nothing failed
loudly: the watchdog saw the orchestrator as `busy`, not stalled, and `bosun doctor` checks the
lid only when run by hand.

**Idea:**

- Check-ins skip while the lid is closed (`ioreg -r -k AppleClamshellState`) or the network is
  unreachable, and log why, instead of starting a turn that hangs on the API.
- A watchdog check: lid closed while sessions run, alerting once per closure, so I know bosun is
  effectively paused (held until the awake window like other alerts).
- A watchdog check for API stalls: a streak of API errors in a window's transcript (read through
  `lib/claude_state.py`), or a window `busy` far longer than a check-in normally takes.
- The morning run skips the SSO browser login when the lid is closed, and says so in its alert.

**Status:** recorded only.

### Request usage credits when a spend cap stops the sessions (P2)

**Why:** a spend cap stops every session and headless call at once: the orchestrator, the repo
windows, background agents and the Slack watcher all wait until someone notices. If your
organization approves `/usage-credits` requests automatically, bosun could ask once per episode
instead of waiting for someone to notice.

**What we know (research 2026-10-21):**

- `/usage-credits` asks for confirmation in a dialog, then notifies the admins. It sends nothing in
  print mode (`claude -p`) or from Remote Control ("run it in an interactive session"), and there
  is no CLI subcommand or API for it. Asking again while a request is pending replies "already
  sent" instead of sending a duplicate.
- Detection: the transcript's synthetic error reply carries `apiError: "usage_limit_reached"` with
  `quotaLimits.rateLimitType: "overage"` (and `overageDisabledReason`), which tells a spend cap
  apart from session or weekly limits that reset on their own. The first normal reply afterwards
  ends the episode.
- Route: a short-lived, dedicated tmux window running plain interactive `claude` (no MCP, no
  Remote Control, a pre-trusted scratch folder): paste `/usage-credits`, press the confirm key only
  on an exact match of the dialog text, read the result line, close the window. Never in a working
  window.

**Idea:** off by default; one request per episode (none while one is pending or within N hours,
only in the awake window, never a retry after an unexpected screen); check-ins and events pause
while capped, like the login gate; a watchdog check alerts "capped at X, credits requested at Y",
and again if still capped later. Needs one supervised real run (with my consent) to record the
dialog's text and key before it can be switched on.

**Status:** researched; deferred as P2 (2026-10-21). Since built: the watchdog's `spend-limit` check
([docs/watchdog.md](docs/watchdog.md)) names a window, or a subagent of its, stopped on a usage limit
(from the transcript, or a StopFailure [hook signal](docs/design/signals.md)) with the ledger items it
holds. While it is stopped, the watchdog makes the login check request at most every 30 minutes
(`LIMIT_PROBE_MINUTES`), and once the limit is lifted it sends the window one resume prompt. Still
open: requesting credits automatically, and pausing check-ins and events while capped.

### SQLite ledger (P2)

**Why:** `ledger.json` is rewritten whole on every write under one file lock. That is safe
(verified: 20 concurrent writers of mixed commands lose nothing) and fast at today's size (about
60 KB for 20 items after two days), but every write costs a full rewrite plus a backup link, and
history, reports and sources only grow until `prune`.

**Idea:** move items, history, sources and runs to SQLite (`$BOSUN_STATE_DIR/ledger.db`, WAL
mode), keep the CLI and `ledger.md` as they are, and make `ledger show` / `diff` read the same
shapes. History becomes an append-only table, so trimming (now: the last 200 entries per item)
and per-event queries (`reports --since`) are plain SQL.

**When:** only if writes contend (check-ins and several repo sessions reporting at once), the file
passes a few MB, or we need queries the JSON shape makes awkward.

## Code review backlog (2026-10-15)

From a three-part review (correctness, architecture, tests and docs). Ids are stable; mark items
`[x]` with the commit that fixed them. `[ ]` open, `[~]` partly done.

### A. Safety fixes

Done 2026-10-15; covered by new checks in `tests/smoke.sh`.

- [x] **A1. Never paste into a session that is waiting for you.** Claude Code has a `waiting` status
  (permission prompt or question). `refresh` drained everything not `busy`, and `send` checked no
  status, so the morning drain could press Enter on a pending "post to Slack?" / "merge?" prompt.
  Deliver only to `idle`, `busy` (queued) or `shell`; refuse `waiting` and unknown statuses.
- [x] **A2. One paste buffer per send, and check the paste.** All sends shared one tmux buffer, so
  overlapping sends could deliver the wrong text; paste failures were reported as "delivered" and
  Enter was still pressed.
- [x] **A3. Never relaunch into a split window.** With two panes, the "is anything else running?"
  check failed silently (awk error on a two-line pid list) and `respawn-pane -k` could kill the
  other pane's process. Refuse windows with more than one pane; target the pane explicitly.
- [x] **A4. Reject unknown arguments everywhere.** `stop`, `setup`, `attach`, `status` ignored them:
  `bosun stop --dry-run` closed the session; `setup --dryrun` ran real logins.
- [x] **A5. Stop leaking a frozen config into sessions.** `load_config` exported every setting; Claude
  sessions and the tmux server inherited them, and nested commands treated them as overrides that
  beat `bosun.env`. Edits were ignored until a restart, tests run from inside a session read the
  real `sessions.yml`, and multi-line values were cut to one line.
- [x] **A6. Session lookup must fail closed.** A resolver crash looked like "not found", so `launch`
  started a blank session under the real name; a stale session record with a reused pid made
  `launch` refuse forever.
- [x] **A7. Relaunch in the manifest directory,** not wherever the leftover shell was `cd`'d.
- [x] **A8. The morning run reports window failures** instead of "Sessions ready".
- [x] **A9. Prompts starting with `-`** are parsed as Claude options; pass `--` before the prompt.

### B. Orchestrator logic

B1-B5 done 2026-10-15. B5 also added `bosun guard`, a PreToolUse hook that asks before any
MCP write tool and denies force pushes and `--admin` merges (verified end to end with Claude Code).

- [x] **B1. New-day rollover for the orchestrator** independent of the version-restart path: today
  it stays on yesterday's conversation (with the generic drain prompt) when busy, briefly idle,
  `--drain-only`, or skipped by `--unless-active`.
- [x] **B2. A way out of `addressing`:** after fixes are pushed and re-review is requested, move to
  `awaiting-review` so nudges can fire. Transition to `delegated` before delegating (race).
- [x] **B3. `ledger mark-run` prints the check-in scan start** (later of last check-in and morning
  run), so `chores.md` step 0 is computable.
- [x] **B4. Validate ledger ids against kinds and Slack classes** (`upsert review:x#1 --kind mention`
  succeeds today); `delegate` checks the kind, not only the prefix; `ledger kinds` prints id formats.
- [x] **B5. Permission coverage:** add missing write tools to the `ask` list (Confluence create and
  section update, Jira create/update/edit comment, Slack create conversation, claude.ai Slack canvas
  tools) and have `doctor` flag write-verb MCP tools that are not covered; describe `deny` rules as
  prefix matches (best effort) in the README.
- [x] **B6. Quote `delegate` arguments safely:** the policy shows double quotes around Slack-derived
  text, so `$(...)` would run; use single quotes or a stdin/file option for free text.

### C. Tests

C1 done 2026-10-15: `tests/unit/` (58 tests), run by `tests/smoke.sh`.

- [x] **C1. Python unit tests** for `ledger.py` (proposal lifecycle, dismissed/reopen, evidence rules,
  bad fields, corrupt file), `delegate.py` (render, id checks, malformed task files) and
  `bosun-resolve` (renamed sessions, stale registry, unreadable transcripts).
- [x] **C2. Bash function tests:** schedule maths (`shift_time` past midnight, `seconds_until`,
  launchd calendar for all days/Sunday), the "you are typing" guards, `repo_slug_of_dir` URL forms.
- [x] **C3. Untested paths:** (all but a real, non-dry-run morning run, which would start caffeinate) real paste delivery into a running Claude, `trust` preserving the rest
  of `~/.claude.json` (and mode 600), morning/setup/keep-awake with fake `aws`/`curl`/`caffeinate`,
  `start --restart` and `ON_EXISTING` modes, `chores` option errors, `delegate --window/--start`,
  `pr-threads`, `install.sh`/`uninstall.sh` with fake `launchctl`/`pmset`.
- [~] **C4. Smoke-suite hygiene:** (done except independent sections: they still share state set up by earlier ones) show output of failed checks; make "should fail" checks assert the
  error text; poll instead of fixed sleeps; independent sections; two-way README table check; fix
  the possibly vacuous "restart relaunches in the same window" check; compile `delegate.py`.

### D. Structure and docs

- [x] **D1. One window spec** (name, dir, kind) used by the template, `refresh`, `morning --dry-run`
  and `doctor`; `refresh` recreates a missing `checkin` window; one launch path (consider dropping
  tmuxinator for `new-session` + `build_launch_command`); one env passthrough list.
- [x] **D2. One module for Claude Code internals** (sessions registry, transcripts, trust) and one
  repo-mask implementation, instead of copies in bash and Python; `chores --dry-run` diffs the
  ledger through `ledger.py`, not by reading its JSON.
- [x] **D3. Shared `--help` helper** that prints the leading comment block (seven commands print
  the wrong lines today); consistent exit codes (2 for usage errors).
- [x] **D4. Config docs:** the generic example lists every key (12 missing); other examples
  hold only overrides; rename `BOSUN_DRY_RUN` (setup) to a defaulted, consistent name.
- [x] **D5. Doc fixes:** README ledger commands, `resolve <dir> --list` form, `gh` in
  requirements, `install.sh --with-wake`, restart on any version difference, nudge rule is
  prompt-only; `chores.md` vs `review.md` on `delegated`; `send` help on busy delivery; policy on
  trust errors; `LOGIN_TIMEOUT` comment. (The examples' "label" comment is part of D4.)
- [x] **D6. Dead code:** (the tmuxinator copy went with D1; tmuxinator is no longer used) the review `prepared` state, the unused `~/.config/tmuxinator` copy, the
  duplicated keep-awake pidfile path, `ledger.py`'s own `STATE_DIR` default.
- [x] **D7. Site overlays:** let the config dir add task types and an extra policy file, so a second
  user or team does not need to fork.

## To verify

- **Messages to a busy session:** once a message sent with `bosun send` while the
  session was busy and you were also typing to it (from the phone or tmux) never reached the
  conversation. Another message sent while busy, with nobody typing, arrived mid-turn. Reproduce
  with two senders; if it is a race with the input box, make `send` wait for `idle`, or check the
  transcript afterwards and retry.

- **Phone approvals:** whether permission prompts raised by the orchestrator's `ask` rules can be
  answered from the Claude mobile app through Remote Control. Approving in chat works either way;
  with approvals off, the hard gate depends on this (with `BOSUN_APPROVALS_ENABLED=1` the guard
  is the gate, and a prompt appears only when a hook fails or decides nothing).
- **Remote Control after sleep:** whether a session reconnects after a long sleep without a
  restart. Sessions that `bosun refresh` restarts get a fresh connection.
