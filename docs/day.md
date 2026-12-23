# How a day runs

What bosun does on its own each day, and when: the morning start, the check-ins through the day, the evening,
and how to stop it and start it again. The times below are the defaults; you change them in the menu bar app's
[Settings](menu-bar-app.md#settings), with `bosun settings set`, or in [Configuration](configuration.md). The
[README](../README.md#a-day-with-bosun) has the short version.

## A day at a glance

| When | What happens | Setting |
|---|---|---|
| 08:00, on your days | The Mac wakes, the morning run checks your logins, the windows start or are refreshed, and the orchestrator runs its morning chores | `BOSUN_START_TIME`, `BOSUN_DAYS` |
| When you log in during your hours | bosun starts, if it is not running and you did not stop it today | `BOSUN_START_AT_LOGIN` |
| Every hour | A check-in: the orchestrator looks at what is new, when something is | `BOSUN_CHECKIN_MINUTES` |
| As things happen | Reports from repo windows, and new Slack mentions, reach the orchestrator (with events on) | `BOSUN_EVENTS_ENABLED` |
| Every 5 minutes | The [watchdog](watchdog.md) checks that everything is alive | |
| 18:30 | The [learning](learning.md) run reviews the day (with learning on) | `BOSUN_LEARN_AT` |
| 20:00 | bosun stops keeping the Mac awake, and the Mac may sleep | `BOSUN_AWAKE_UNTIL` |

## The morning

Every morning on your days, bosun:

1. **Wakes the Mac** with a scheduled wake (`pmset`), and **keeps it awake** until your "awake until" time
   (`caffeinate`).
2. **Checks your logins**: Claude Code's, and any AWS SSO profiles, which it logs in again where it can. A login
   only you can fix is an alert.
3. **Starts the windows** in a tmux session of its own: the orchestrator, one window per repo, and the `checkin`
   window. Each window resumes its named session where it stopped, on Claude Code with **Remote Control** so you
   can drive it from your phone. A window that had work in flight gets a prompt to finish what sleep or a usage
   limit cut off.
4. **Runs the orchestrator's morning chores** in a fresh conversation: it reads Slack and your pull requests,
   records what it finds in the [ledger](ledger.md), hands review and fix tasks to the repo windows, and asks you
   about anything that would go out under your name.

It also looks for [worktrees that are done](#worktrees-that-are-done) and, when any may go, asks you once whether
to remove them.

On later days the tmux session is usually still there, since the Mac only slept. The morning run then refreshes
it window by window instead: it restarts idle windows whose agent was updated or whose model or effort changed,
and leaves busy ones alone ([Steady state](#steady-state-the-session-already-exists) has the rules).

If bosun is not running when you log in (after a restart, say), by default it starts then, on one of your days and
inside your hours, unless you stopped it earlier that day ([Starting at login](menu-bar-app.md#starting-at-login)). With
the [menu bar app](menu-bar-app.md), its icon says all along whether bosun is well, and Start bosun runs the
morning at any hour.

<details class="note" markdown>
<summary>The morning, step by step</summary>

```
pmset wake 08:01 ─> launchd runs the 08:00 job it missed during sleep ──> bosun morning
                   ├─ caffeinate -i -s until 20:00
                   ├─ wait for network
                   ├─ setup.sh: ensure_claude_login, ensure_aws_sso my-dev-profile, ...
                   │    (a sign-in waiting on the browser: the windows start meanwhile; the menu bar says what waits)
                   └─ bosun start ──> tmux -L bosun "bosun"  (exists? -> bosun refresh)
                                           ├─ orchestrator  fresh daily conversation: /bosun:chores morning
                                           │                  ├─ reads Slack, GitHub, Confluence; updates the ledger
                                           │                  ├─ bosun delegate review|fix-my-pr ... --window <repo window>
                                           │                  └─ proposes Slack posts, merges, pushes... -> you approve
                                           ├─ api           claude --resume <uuid> --remote-control api "<drain>"
                                           ├─ web           claude --resume <uuid> --remote-control web "<drain>"
                                           └─ checkin       every 60 min, when the orchestrator is idle:
                                                              /bosun:chores check-in
```

The orchestrator hands review tasks and fixes on your pull requests to the repo windows on its own, each with the
rules for what that kind of task may do (post a review, push to your branch). Anything else other people would
see waits for your approval, which you can give from your phone through Claude Code's Remote Control (a message
from bosun's iPhone app never approves). The ledger's stable ids and state machines make
this safe to run again across runs and days. Repo windows may run on Claude Code, Codex or Antigravity (a
preview); see [Configuration](configuration.md#running-repo-sessions-on-codex).

</details>

### Worktrees that are done

Repo windows work in worktrees beside their repository (`<repo>.worktrees/<branch>`), which pile up: each is a full
checkout, often with its build. With `BOSUN_WORKTREE_PRUNE=1` (the default), the morning run lists those that are
done and, when any are, records one decision for you, "Remove the worktrees bosun found finished?", which reaches
your phone. Nothing is removed before you answer.

With `BOSUN_WORKTREE_PRUNE_AUTO=1` (off by default), the morning run asks nothing: it removes those that are done
itself, by the same rules and with the same check just before each one as after your "Remove them" (below), and
writes each one it removed, and each that changed since it looked and stays, in the day's `worktrees-<date>.log`.
An offer still open when you turn it on is dropped; a "Keep them for now" you gave still holds for its 7 days.
`bosun config env set BOSUN_WORKTREE_PRUNE_AUTO=1` turns it on.

A worktree may go when nothing in it would be lost and nobody works in it:

- **On a branch:** its newest pull request is merged or closed; nothing is uncommitted or untracked; it has no
  commit beyond the pull request's last push; and no process runs in it and no window is set to start there.
  An untracked file that a report named (a window's findings) does not count: the report
  [kept a copy](ledger.md#handing-work-to-an-agent-and-hearing-back) in bosun's state folder, so the file goes with
  the worktree as long as it still matches that copy byte for byte.
- **Detached** (a build's checkout): its name matches one of `BOSUN_WORKTREE_PRUNE_DETACHED`'s globs (`testflight-*
  tf-*`; `*` for any); it was untouched for `BOSUN_WORKTREE_PRUNE_DETACHED_DAYS` (2) days; its commit is on a remote
  branch; and it is clean, with nothing running in it.

A locked worktree (`git worktree lock`) stays, and so does one whose state, pull request or processes could not be
read. `bosun worktrees` lists them all, each with why it may go or why it stays; what the morning's look found is in
the day's `worktrees-<date>.log` in bosun's logs folder.

**Remove them:** the check-in loop carries it out within minutes. It checks each worktree again, deletes the files whose copy bosun keeps (each compared with its copy
again first), and removes it with `git worktree remove` (never `--force`, and the branch stays), then `git worktree
prune`. A worktree that changed
since the offer stays, and the decision's note says which. The orchestrator leaves this decision to bosun: it
hands nothing over and removes nothing itself. **Keep them for now:** nothing goes, and no offer comes
for 7 days. An answer in words, or a dropped decision, removes nothing; the next morning offers again. The
watchdog's [disk checks](watchdog.md) point here when the disk runs full.

## During the day

- **Check-ins.** The `checkin` window asks the orchestrator for `/bosun:chores check-in` every 60 minutes
  (`BOSUN_CHECKIN_MINUTES`), when it is idle and something is new since the last one, or after 4 quiet hours
  (`BOSUN_CHECKIN_MAX_QUIET_HOURS`). See [Orchestrator](orchestrator.md).
- **Events.** With `BOSUN_EVENTS_ENABLED=1`, repo windows' reports and, with the Slack watcher on, new mentions
  and replies reach the orchestrator as they happen instead of at the next check-in. See [Events](events.md).
- **The watchdog** checks every 5 minutes that the windows, the check-in loop and the background jobs are alive,
  and alerts you when something is down or a window has waited at a question too long. See
  [Watchdog](watchdog.md).
- **Approvals.** Whatever would go out under your name waits for your one-line approval. See
  [Permissions](permissions.md).

## The evening

- **18:30, learning** (with `BOSUN_LEARN_ENABLED=1`; `BOSUN_LEARN_AT`): a headless Claude reads the day's
  sessions, the ledger and the logs, and proposes fixes for your approval. See [Learning](learning.md).
- **20:00** (`BOSUN_AWAKE_UNTIL`): bosun stops keeping the Mac awake. The windows stay in tmux, and the next
  morning starts from where they are.

The work follows the session, not the clock. While bosun runs (the Mac awake, or a session you started at the
weekend), the check-ins, events and the Slack watcher go on, the watcher at a slower pace outside your hours. The
clock only decides the automatic starts, the keep-awake's end, when the watchdog holds its alerts, and learning's
time.

## Stopping and starting again

| You want to | In a terminal | In the menu bar app |
|---|---|---|
| Stop bosun until you start it again | `bosun quit --let-finish` (wait for busy windows) or `bosun quit --stop-now` | Stop bosun... |
| ... and keep tomorrow's morning start off too | add `--pause-morning` | the "Pause the morning start" box |
| ... and let the Mac sleep now | add `--sleep` | the "Let this Mac sleep now" box |
| Stop for the rest of today | `bosun stop` | |
| Start bosun now, at any hour | `bosun start`, or `bosun morning --now` for the whole morning run | Start bosun |
| See how bosun is | `bosun status` | the icon |

- **`bosun quit`** ends the windows and the console's background job, and records the quit (`quit.json`), so the
  watchdog and the scheduled learning run skip and nothing restarts what you stopped. Tomorrow's morning run starts
  bosun again, unless you quit with `--pause-morning`. `--let-finish` waits until no window is busy, and exits 3 if
  they still are when its minutes run out (`BOSUN_QUIT_WAIT_MINUTES`, 10), so you can wait longer or stop them.
  `bosun quit --plan` says what a quit would meet, and changes nothing.
- **`bosun stop`** ends only the windows and the keep-awake, for the rest of the day: the watchdog expects no
  session, and logging in does not start bosun again, but tomorrow's morning run does.
- **`bosun start`** brings the windows back and ends a quit, and so does `bosun morning --now`.

### When the windows went without a stop

bosun's tmux server is started by a launchd job of its own (`<label>.tmux`), never by the terminal you typed `bosun
start` in. So quitting or force-quitting that terminal app leaves the windows running. (A server started by an older
bosun, or from a checkout without the jobs, belongs to the app that started it; `bosun doctor` says so. `bosun stop`,
then `bosun start`, moves it to the job.)

If the server goes anyway (a crash, a restart of the Mac), the next `bosun start` or morning run brings back the
windows of the window list, and also the windows you opened with `bosun send --new` that were open when it went. Each
comes back in its folder, on its agent, resuming its conversation. A window you closed, or that was open at a `bosun
stop` or `bosun quit`, does not come back. [The tmux server](design/tmux-server.md) has the details.

The menu bar app's Quit bosun.app only closes the icon and leaves bosun running, unless you choose to stop it too
([Stop, Quit and Start](menu-bar-app.md#stop-quit-and-start)). [Commands](commands.md) has every option.

## How sessions are resumed

A window resumes only a conversation bosun started for it. On Claude Code, `bosun launch` starts a new
conversation with an id it chose (`--session-id`) and writes that id under the conversation's name in its own
record, `claude-sessions.json` in the state folder, before Claude starts. The next launch resumes the id the record
names for that name in that folder, if its transcript is still there, and otherwise starts a new conversation. It
never goes by a conversation's title, so one you start yourself in the same folder under the same name
(`claude --name`, `/rename`) is never taken over. If bosun's conversation is already open in another terminal (per
`~/.claude/sessions/<pid>.json`), it refuses rather than run two copies on one transcript.

The record follows the window's conversation: `/clear` in a window gives it a new id, and bosun's SessionStart hook
(`bosun hook session`, in every Claude window bosun starts) moves the record to it, so the next start resumes the
conversation after the clear. A `/resume` to another conversation inside the window moves nothing.

A window an older bosun launched has no entry yet. It gets one once: when `bosun refresh` (or `bosun update`)
restarts it, the conversation it runs is kept as the window's ("kept <id> as <name>" in the log); when it was not
running, `bosun launch` (or, for an update, `bosun refresh` just before it) takes the newest conversation bosun's own
session-start signals of the window name, in its folder and still titled as the window's ("adopted <id> from its
signals"). Otherwise it starts a new conversation. `bosun refresh --dry-run` says what it would keep or adopt.

A conversation you started yourself becomes a window's only when you say so, with
[`bosun adopt`](commands.md#adopting-a-conversation-of-yours): its first start then resumes it with the adoption
prompt instead of the drain prompt, and if it ever stops resolving the window does not start rather than begin a
blank conversation under its name.

Every repo window on Claude Code gets `--name <name> --remote-control <name>` (the name is for display), plus
`BOSUN_CLAUDE_FLAGS`. A [Codex window](configuration.md#running-repo-sessions-on-codex) resumes from bosun's own
table in the same way, `codex-sessions.json`, and an Antigravity window from `agy-sessions.json`.

## Steady state: the session already exists

After the first day the tmux session normally survives the night, since the Mac only sleeps. Attach to it any time
with `bosun attach`. The morning run never makes a second session: it runs `bosun refresh`, which handles each
window on its own.

| Window | What refresh does |
|---|---|
| Its folder is gone (moved or deleted) | Skips it, as `bosun start` does, and says so in the log, which the watchdog alerts on. It never opens the window in another folder |
| Missing | Creates it and starts its agent |
| Agent not running | Starts it again in the window's folder, resuming its session |
| Still starting (its launch runs, but its agent has no session yet: a start a moment before, as when a second morning run follows the first) | Leaves it alone and says so: there is nothing to start again. One that stays so for 5 minutes is on a screen only you can answer, which the watchdog's `stalled-start` alert says |
| Agent `busy` (in the middle of a turn) | Leaves it alone |
| Agent `waiting` (at a permission prompt or a question to you, or at one of the agent's own screens: a dialog such as auto mode's setup, or folder trust or sign-in before its session) | Leaves it alone: a pasted Enter could answer it |
| Window split into several panes | Leaves it alone and reports it, since restarting could kill the other pane's process |
| Its shell runs a command (its agent gone, and something runs under the pane's shell: a command you typed, or a startup file of your shell that has not finished) | Waits up to 8 seconds for it to end, then leaves the window alone and reports it with an ERROR. The log names what runs there (its pid, how long it has run and its command line), so that a startup file that hangs can be found |
| Agent idle for at least `BOSUN_RESTART_MIN_IDLE_SECONDS` (120), and on an older version than the one installed, or started with another model or effort than the configured one; for the orchestrator also when it is still on yesterday's conversation, and then also in `shell` when only `bosun pr-wait` runs in the background, which today's conversation is handed to start again ([how](design/signals.md#waits-carried-into-todays-conversation)) | Restarts it: SIGTERM (Claude exits cleanly in about 2 seconds, and archives its [entry in the Claude app](getting-started.md#from-your-phone)), then starts it on the installed version with the configured model and effort, in the same conversation (the orchestrator's new-day restart starts today's instead), and on Claude Code with a fresh Remote Control connection |
| A restart stopped the agent, but the pane's shell still runs a command after the settle time (most likely its startup files, which hang or ask something) | Starts nothing, says so, and leaves a mark: the watchdog's [`stalled-start`](watchdog.md) names the window once it has had no agent for 5 minutes. `bosun send --start <window>` starts it once the shell is free |
| Agent idle and due a restart, but someone is typing in it (typed within `BOSUN_SEND_TYPING_MINUTES`, or unsent text in its input box), or a pane beside its input box, or a view in its place, may have the keys (Codex's sidebar) | Puts the restart off and says why, as `send` waits |
| Anything else (idle and current, idle too briefly, or `shell`: its turn over but a background command still running) | Sends the drain prompt, if the window has something in flight (below) |

Windows outside `sessions.yml` that bosun opened (`send --new`, `delegate --new`) get the same, with what their launch
recorded (their folder, `--model`, `--effort` and agent): never moved to the configured model or effort, nor to a fresh
conversation, and one whose agent exited is left as it is: only an update, or `bosun refresh <window>` naming it,
starts it again. A window bosun did not
start, such as a shell you opened in the session, is left as it is, as is an agent you started by hand in one of
these windows, a window split into panes, and one whose folder is gone.

**A window whose agent exited** says so where the agent was. Its exit starts nothing: the agent stays off until you
start it, or until the next `bosun refresh` of every window, such as the morning run's (the table above):

```text
[bosun] Claude Code exited at 10:21 (status 0). To start it again under bosun: bosun refresh acme-api
```

Type that line there or in any other terminal. Typing the agent's own command instead starts one that bosun can
neither read nor send to. A status over 128 names the signal that ended the agent (`status 137, SIGKILL`). Status 0
is an agent that ended in order, which need not have been you: `agy` ends with 0 on its quit keys and `/exit`, and
also when a SIGTERM, SIGHUP or SIGINT ends it. `bosun sessions`, `bosun send --list`, the menu bar app, the console
and the phone show the same time and status until the window's agent runs again. When the window holds open work and
still has no agent after 10 minutes, the watchdog alerts you once and, with [events](events.md) on, tells the
orchestrator ([`agent-exited`](watchdog.md#the-checks)). A window opened before bosun had
this records its exits from its next restart on.

The drain prompt, which a restart also sends, goes only to a window with something in flight: the orchestrator, a
Claude in `shell`, or a window holding a handed-over item whose work is not done (`bosun ledger in-flight
<window>` lists them). Any other window is resumed or left idle without a prompt ("left idle: nothing in
flight"), since every prompt re-reads the whole conversation.

Claude Code updates itself, but a running session keeps the old version until it restarts; `refresh` is how the
windows pick up updates without losing work. The morning run passes `--unless-active`: if you typed in an
attached tmux client within `BOSUN_ACTIVE_CLIENT_MINUTES`, it leaves the windows alone rather than paste into your
draft. Run `bosun refresh` yourself any time, with `--dry-run` to see what it would do.

`BOSUN_ON_EXISTING` picks what a start does to an existing session: `refresh` (the default), `drain` (never
restart) or `restart` (end the whole session and start it again).

<details class="note" markdown>
<summary>Long conversations: fresh conversations and compaction</summary>

Every prompt makes a window re-read its whole conversation, so bosun keeps them from growing without bound:

- **Compaction.** Every Claude Code window starts with `claude --autocompact BOSUN_AUTOCOMPACT_TOKENS` (300000;
  the orchestrator's is `BOSUN_ORCHESTRATOR_AUTOCOMPACT_TOKENS`; a `sessions.yml` entry can set its own
  `autocompact`; empty or 0 leaves Claude Code's default, and `auto` is accepted). Once a conversation passes that
  size, Claude Code compacts it into a summary by itself, in the middle of a task if need be, so no window re-reads
  300k to 900k tokens a turn for the rest of the day. Claude Code's own idle compaction (200k tokens or more, idle
  about an hour) still applies.
- **What compaction keeps.** A summary can drop which ledger items the window holds, so with
  `BOSUN_COMPACT_CONTEXT=1` (the default) each launch adds a SessionStart hook (matcher `compact`,
  `bosun hook compact-context`) that adds them back, in at most `BOSUN_COMPACT_CONTEXT_MAX_CHARS` (1500)
  characters, from `bosun ledger compact-context`: for a repo window its items (in flight first) and how to report;
  for the orchestrator the proposals waiting for your approval and the open items per window.
- **Fresh conversations.** With `BOSUN_FRESH_CONVERSATIONS=1` (off by default), refresh, and so the morning run,
  also starts a fresh conversation for a repo window that is idle for `BOSUN_RESTART_MIN_IDLE_SECONDS`, holds
  nothing in flight, and whose conversation grew past `BOSUN_FRESH_CONTEXT_TOKENS` (200000, the size its latest
  turn read). The new conversation is named `<window>-<date>-<n>` (kept in `conversations/<window>` in the state
  folder, which later launches resume) and starts with a short prompt pointing at its memory notes and `bosun
  ledger list --open`. `refresh --dry-run` names the windows that would get one, even with the setting off. It is
  the backstop to compaction: a window still over `BOSUN_FRESH_CONTEXT_TOKENS` at the morning refresh starts a new
  one.

These settings are read at launch, so a running window picks them up at its next restart. On Codex and Antigravity
bosun sets no compaction: `BOSUN_AUTOCOMPACT_TOKENS`, `autocompact:` and `BOSUN_COMPACT_CONTEXT` do nothing there.

</details>

<details class="note" markdown>
<summary>How bosun knows what a window is doing</summary>

A window's status and version come from Claude Code's own `~/.claude/sessions/<pid>.json`, on Codex from its
session files, and on Antigravity from its hooks and, while it is busy, its screen; the status is read again just
before a restart. With `BOSUN_HOOK_SIGNALS=1` (the default) each Claude Code launch also adds async hooks (`bosun
hook signal`) on Notification, PermissionRequest, Stop, StopFailure, SessionStart and SessionEnd, and on the start
and end of the tool calls a permission can ask for, which record Claude Code's own signals per window in
`signals/<window>.jsonl` in the state folder (at most `BOSUN_SIGNALS_MAX_KB`, 256). With them the watchdog's
`waiting` alert and the events' waiting line say what the window was asked (`Bash: make deploy`), `long-shell` names
what is still running, and `spend-limit` also sees a stop only the StopFailure hook reported. They add to the session
records and transcripts, and never replace them. Design: [design/signals.md](design/signals.md).

</details>
