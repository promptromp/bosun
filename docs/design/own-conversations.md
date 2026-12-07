# A window resumes only conversations bosun started

Status: built 2026-12-04, and run in the macOS VM with real Claude Code (below). Approved 2026-12-04. Found on the
first real install: the `bosun` window resumed a conversation the person had started by hand in the same folder and
titled `bosun`, then refused to start because it was open in another terminal.

## Why

On Claude Code, `bosun launch` chose the conversation to resume by its title: the newest transcript in the
window's folder whose latest custom title equals the window's conversation name (`claude_state.resolve`). Nothing
said who had started it, so a conversation the person titled the same way (`--name`, `/rename`) was taken over.
Codex and agy never had this: their `resolve` reads only a table bosun writes itself (`codex-sessions.json`,
`agy-sessions.json`). This brings Claude Code to the same rule.

Goals: a window resumes a Claude conversation only when bosun started it, adopted it once on the update that
brings this rule, or was handed it by `bosun adopt` (an id you give, never a title; [commands](../commands.md#adopting-a-conversation-of-yours)); a window keeps its conversation across restarts, `/clear` and an update; the refusal when
bosun's own conversation is open elsewhere stays. Non-goals: changing Codex's or agy's tables (they already hold:
checked against Codex 0.174 and agy 1.5.24); naming conversations differently. Anti-goal: a window that starts
blank where it had a conversation of its own.

## Approaches

1. **bosun picks the id (chosen).** A new conversation starts with `--session-id <uuid>` that bosun made, and the
   id goes in bosun's record before Claude starts. Resume reads only the record. `--name` stays, for display.
2. **Record from a hook only.** A SessionStart hook in bosun's launch settings writes the id once Claude starts.
   No new flag, but the hook is async, so a launch right after could miss the id, and a failed hook loses it.
3. **Mark the transcript.** Tell bosun's conversations apart by something Claude writes (`bridge-session`,
   `agent-name`). Rejected: a person's own conversation can carry the same entries.

The record follows the conversation too: Claude Code gives a conversation a new id on `/clear` (and on no other
start: checked live, below), so the SessionStart hook of approach 2 also runs, and moves the record to the new id.

## Design

**The record.** `claude-sessions.json` in bosun's state folder, the same shape as Codex's `codex-sessions.json`:
`{"<conversation name>": {"id": "<session id>", "cwd": "<realpath>", "window": "<window>"}}`. Written atomically
under a lock. A row in `STATE_FILES` (`lib/file_tables.py`) and in Claude's `PROFILE.state_files`.

**Which conversation a window should run** (`expected_session_name`) is unchanged: the orchestrator's
`<name>-<date>`, a repo window's name, or the fresh one `bosun refresh` started (still kept in
`conversations/<window>`, which says which name a window is on, not who started it). The orchestrator's dated
conversations and refresh's fresh ones are recorded like any other: by name, when bosun starts them.

**Resolve.** `claude_state.resolve(workdir, name)` answers from the record only: the entry for the name whose
`cwd` is the folder's real path and whose transcript exists. It never looks at titles. Its signature stays, so
`launch`, `refresh` and `doctor` call it as before.

**A new conversation.** `run_new` in `lib/launch/claude.sh` makes a UUID, writes `{id, cwd, window}` under the
conversation's name, then starts Claude with `--session-id <uuid> --name <name>`. If Claude refuses the id (already in
use: never for a fresh UUID), the launch fails as any failed start does.

**Following the conversation.** A SessionStart hook (`bosun hook session --window <window> --conversation
<name>`, sync, short timeout, always installed in bosun's Claude launches, not behind `BOSUN_HOOK_SIGNALS`) moves
the entry to the payload's `session_id` only when its `source` is `clear` (compaction keeps the id: checked live)
and the payload's `cwd` is the entry's folder or inside `<folder>.worktrees/` (the window's worktrees folder when
its folder is the repo's top level; compared by path components, both resolved; the entry keeps its folder). So
`/clear` keeps the window on the conversation that followed, while a `/resume` inside the window to some other
conversation (`source: resume`) never hands that conversation to bosun. The hook lives only in bosun's launch
settings, so it never runs in a conversation bosun did not launch.

**Kept.** A recorded conversation that is running in another process: today's refusal and exit 1. A conversation
with no entry, or whose transcript is gone: a new conversation, as now.

**Existing installs.** A window launched by an older bosun has no entry. It gets one once, from the first that
answers, and `resolve` itself stays read-only (doctor and dry runs call it):

1. **the Claude running in the window**, when `bosun refresh` restarts it (the path `bosun update` takes): before
   it stops the agent, refresh asks the agent's module to keep that conversation under the window's conversation
   name (`agent_state keep <harness> <window> <dir> <name> <session id>`; Codex and agy have nothing to do,
   their tables are filled by their hooks);
2. **bosun's own signals**, when `bosun launch` finds no entry (a window that was not running), and before that
   when an update's `bosun refresh --update-restart` starts such a window (so that its decision between the update's
   prompt and a new conversation sees the entry, as keep's does): the newest
   `SessionStart` id in `signals/<window>.jsonl` whose transcript is in the window's folder and still titled the
   conversation's name (`agent_state adopt <harness> <window> <dir> <name>`; those hooks only run in windows bosun
   launched);
3. **nothing:** the window starts a new conversation.

Both act only on a name with no entry at all: an entry whose transcript is not there yet (the id a `/clear` moved it
to has none until its first turn) is never replaced by an older id, so adoption stays once. A dry run (`refresh
--dry-run`) asks the same without writing (`agent_state would-keep` and `would-adopt`), so that it says what the
real run would decide.

Each says so in its log: refresh "kept <id> as <name>" (and before an update's start, "adopted <id> from its signals
as '<name>'"), launch "adopted <id> from its signals as '<name>'", a dry run "would keep" and "would adopt"; a
window with neither starts a new conversation, as any start with no conversation does. The update's summary says
per window whether it resumed its conversation ("restarted", with the update's prompt) or started a new one
("started its next conversation", with that conversation's own prompt): an update's restart starts a new one when the
window's next launch takes up another name, or finds no conversation on record to resume (none kept, or its
transcript gone), so a window never gets "continue what you were doing" in a blank conversation.

**Rollout.** The launch settings of every Claude Code window gained the session hook, so the update that brings this
restarts every Claude window once (its fingerprint changed); refresh keeps the running conversation first, so each
comes back on it.

Accepted limits: a window that was not running and has no `SessionStart` line left (signals off, or the line
trimmed from a long-lived file) starts a new conversation; a conversation of the person's that bosun had already
taken over by title before this version is kept as the window's, until a fresh conversation replaces it.

**Docs.** `docs/day.md` ("How sessions are resumed"), `docs/commands.md` (launch, doctor's line),
`docs/design/harnesses.md` (the flow table, and `keep`/`adopt` in the agent's functions), and the install section
of `ROADMAP.md` (the install-feedback list).

## Changes since the approval in chat

- `conversations/<window>` stays: it says which name a window is on; the record says who started it.
- The update needs no step of its own: refresh keeps the running conversation, launch adopts from signals.
- `/clear` is followed; `/resume` to another conversation is not.

## What the live run settled

`tests/sandbox.sh mac live claude --only windows` (the `windows` part of `tests/sandbox/live.sh`), real Claude Code
in the VM, 2026-12-04: 37 checks passed, none failed.

- `--session-id <uuid>` with `--name <name>` and `--remote-control <name>` starts the window. Checked: each window
  runs the id the record holds for it. Seen in the signals the run prints: the repo window's first SessionStart
  (source `startup`) carries the id bosun recorded before Claude started.
- `--resume <id>` keeps the id: each restart's SessionStart (source `resume`) carries the recorded id.
- `/clear` gives a new id (source `clear`), and the hook moved the record to it; the next restart resumed the
  conversation after the clear.
- `/compact` keeps the id (source `compact`, the same id), so `FOLLOWED_SOURCES` stays `("clear",)`.
- A conversation started by hand in the repo with `claude -p --name exporter`, newer than the window's and titled the
  same, was not taken: the window's restart resumed its recorded conversation.

## Left

- The smoke suite's setups make conversations by title (`make_session`) and also write the record; its fake
  Claudes take `--session-id`. Done.
- The record's lock is claude_state's own (`names_locked`); its file helpers (`read_object`, `write_atomically`)
  are `lib/agent_files.py`'s, as Codex's and agy's are. Done.
- `keep` and `adopt` were checked in the smoke suite and unit tests, not live: the VM installs this version from
  nothing, so it has no window an older bosun launched. A run of an update from a version before this one
  (`tests/sandbox.sh mac work --base <ref>`) would show them through a real update.
- A live check of `/clear` after entering a worktree (the payload's `cwd`, and which project folder Claude Code then
  writes the new transcript in): the hook accepts a `cwd` inside `<folder>.worktrees/`, checked only in unit tests.
  If the transcript lands in another project folder, the payload's `transcript_path` is what to record, so that
  `resolve` finds it.
