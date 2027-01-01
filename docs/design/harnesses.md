# Agents: Claude Code, Codex and Antigravity

bosun runs coding agents in tmux windows and needs to know a few things about each: how to start and
resume it, whether it is busy, whether it can take a message, what it is allowed to do. An agent is called
a *harness* in the code. There are three today; Antigravity (`agy`) is a preview, built and tested against a
stand-in but with its live run on the real `agy` still to pass ([its design note](antigravity.md)).

| | Claude Code | Codex | Antigravity (`agy`) |
|---|---|---|---|
| Repo sessions | Yes | Yes | Yes (preview) |
| The orchestrator | Yes | Not yet: it stands on Claude Code's hooks, plugins and permission settings | No: `agy` takes plugins, rules and hooks only globally, and has no system prompt flag |
| Chosen by | The default | `BOSUN_HARNESS=codex`, or `harness: codex` on a window in `sessions.yml` | `BOSUN_HARNESS=agy`, or `harness: agy` |
| Unattended flags | `BOSUN_CLAUDE_FLAGS`: `--permission-mode auto --chrome` | `BOSUN_CODEX_FLAGS`: `--no-daemon --approve-for-me` | `auto` mode, from `--settings` for that session; `BOSUN_AGY_FLAGS` adds flags |
| Model | `BOSUN_MODEL`, or the window's `model:` | `BOSUN_CODEX_MODEL` (empty: Codex's own default), or the window's `model:` | `BOSUN_AGY_MODEL` (empty: `agy`'s own default), or the window's `model:` |
| Its files, read through | `lib/claude_state.py` | `lib/codex_state.py` | `lib/agy_state.py` |

A setup can mix them window by window.

## How it is built

Shared code never asks which agent it has. Each layer has one place per agent, and one table or flow over them:

| Layer | Shared | Per agent |
|---|---|---|
| Checking a machine | `lib/preflight.sh`, the flow | `lib/harnesses/<harness>.sh`, a profile |
| Starting a window | `libexec/bosun-launch`, the flow: adopt a conversation an older bosun started (once), resolve the session from the agent's record of the conversations bosun started, refuse a second copy, start or resume | `lib/launch/<harness>.sh`: `build_agent_args`, `first_prompt`, `run_new` (on Claude Code with an id bosun chose and recorded, `--session-id`), `run_resumed` |
| A running session | `lib/agent_state.py`: the `Agent` interface and the `AGENTS` table. `lib/agents.sh` is its shell side | `lib/claude_state.py`, `lib/codex_state.py`, `lib/agy_state.py`, each a module with `Agent`'s functions (`mypy` checks they match). Among them `resolve` (the conversation bosun recorded under a name, from the agent's own table: `claude-sessions.json`, `codex-sessions.json`, `agy-sessions.json`), `keep` (`bosun refresh`, before it stops an agent: the running conversation recorded as the window's when its name has no entry) and `adopt` (`bosun launch`, and `bosun refresh` before an update's start, when the name has no entry: Claude Code's from bosun's own SessionStart signals; [own conversations](own-conversations.md)); with `dry_run` each answers without writing (`would-keep`, `would-adopt`). Codex's and agy's `keep` and `adopt` do nothing: their tables are filled by their hooks |
| What an agent is and can do | `lib/agent_state.py profiles` prints one tab-separated line per agent, checked in as `lib/agent_profiles.tsv` (written again with `python3 lib/agent_state.py profiles >lib/agent_profiles.tsv`; `tests/unit/test_agent_profiles.py` fails while it differs), which `lib/agents.sh` reads with no Python started (`profile_field`, `known_harnesses`, `agent_bin_env`, `harness_bin`, `harness_default_model`) | A `Profile` in each adapter (`PROFILE`, `lib/agent_files.py`): its config keys, whether its name for a session comes from the agent, which statuses it reports, Remote Control, autocompact, per-task subagents, its state files, and how `bosun init` shows it |
| Reading a screen | `lib/pane_input.py` asks the `AGENTS` table; `lib/screen_text.py` has the helpers readers share | A `Screen` in its profile: `typed`, `question`, `rejected`, and `queued_hint` for an agent that shows one in its empty box while messages are queued (`lib/agent_files.py`) |
| Holding a window to its connectors | `lib/connectors.py`: reading a list, the report's helpers, and `doctor`, which imports the module the window's profile names | `lib/connectors_<harness>.py`, named by `Profile.connectors`: `main` (its launch command line) and `doctor_line` |
| Which of my plugins a window loads | `lib/plugins.py`: the list, the doctor's words, Claude Code's plan, and `doctor`, which imports the module the window's profile names | The module named by `Profile.plugins` (`lib/plugins_claude.py`, or the agent's connectors module): `plugins_doctor_line`; its launch limits plugins per plugin, switches them all off, or refuses a list ([connectors](connectors.md#plugins)) |
| The end of a turn | `lib/hook.py`'s `turn-end --harness <agent>`: the update gate, events, the log | A `TurnEnd` in its profile, or none (`lib/agent_files.py`): `report` (what its JSON says: `TurnReport`, or why it is ignored) and `remember` (the name its session goes by) |

`window_specs` is the one source of which agent a window runs: `window_harness` and `harnesses_in_use` read it.

`bosun launch` refuses an agent that has no profile (`no agent '<h>': bosun knows claude, codex, agy`). Delegation
asks the profile whether a window can take a per-task subagent, and `bosun init`'s agent question and plan
take each agent's name, preview and notes from its profile.

A running agent's record has the fields of Claude Code's running-session record, plus `harness`, so what goes
by a window's status (`send`, `sessions`, check-ins, the watchdog) works for every agent without knowing which it
has. Adapters share `lib/agent_files.py`, and neither imports the other. A waiting record's `waitingFor` says when
the agent waits at a screen of its own (`agent_files.OWN_SCREENS`): Claude Code writes `dialog open` itself, and
`bosun sessions` lists any agent that has run `START_SCREEN_SECONDS` (30) without a record as waiting at its
`start screen` (folder trust, sign-in, first run), so that the menu, the console and the phone show it. One of an
agent that has a record only under bosun's launch (`Profile.records_only_launched`: `agy`) that its module's
`launch_settings` says bosun did not start (no mark of bosun's on its command line: typed in the window's shell) is
listed at once, at `started outside bosun`: it runs none of bosun's hooks, so `send` refuses it, `refresh` leaves it alone and the watchdog says how it
comes back under bosun (quit it there, then `bosun refresh <window>`).

What only one agent has stays out of the interface and is called by name: Claude Code's login checks
(`lib/login.py`), its bypass warning, and the transcripts Impact and learning read.

A command bosun runs for an answer (a login check, a version, a listing) never gets the terminal as its input:
`stdin=subprocess.DEVNULL` in the adapters, `</dev/null` in the preflight profiles. Claude Code runs on Bun,
which cannot watch `/dev/tty` on macOS (kqueue: `EINVAL`) and ends before it answers, and `get.sh` starts
`bosun init` with its input on `/dev/tty`: its login check read as logged out on the first real `curl | sh`
(2026-11-14). `tests/unit/test_agent_input.py` fails on a call in an adapter or `lib/init_detect.py` that
does not say what its input is, and `tests/sandbox/claude-stand-in` fails on `/dev/tty` as Claude Code does.

## What Codex needed

All of this was found by running real Codex 0.166.0 on a real Mac, and none of it is a public API.

**`--no-daemon`.** By default the terminal attaches to a shared background daemon, which holds the session
file. With this flag each process holds its own, which is how bosun tells which session runs in a window.
(Codex 0.174 did not show the daemon holding it: [below](#what-codex-0174-showed).)

**`--approve-for-me`, not a bare sandbox.** Under `--sandbox workspace-write` a session cannot read the
Keychain, so a stored GitHub login is out of reach. This flag keeps the sandbox and adds an automatic
reviewer that decides when a command may go past it, with no prompt. It is the closest thing to Claude Code's
auto mode. On top of that, `lib/launch/codex.sh` adds what a task always needs:

- the repo's `.git` as a writable root, since Codex keeps it read-only and nothing could be committed
- bosun's state and log folders as writable roots, for `bosun ledger report`
- the window's worktrees folder beside its repository (`<repo>.worktrees`, which the launch makes before Codex
  starts) as a writable root, for the worktree a new-work task makes there
- network access, for `git` and `gh`

**What a window reaches.** A Codex window starts with the MCP servers its connectors list names, as a
Claude Code window does ([connectors](connectors.md)). At launch `lib/launch/codex.sh` has
`lib/connectors_codex.py` list the servers Codex would start in that folder (`codex mcp list --json`, names
only: a stdio server's entry holds its environment in plain text), once with plugins and once with
`--disable plugins`, so a server only in the first is a plugin's. It adds one `-c
mcp_servers={<name>={enabled=false},...}` for every configured server the list does not name, each name a
bare TOML key or a TOML basic string; `--disable plugins` when the list does not name one of the plugins'
servers, since a plugin's server is not an `mcp_servers` table (naming one there stops Codex) and nothing
Codex prints says which plugin it is from, so every plugin goes, a plugin server the list names too; and
`--disable apps` to switch ChatGPT's connectors off; nothing for `all`. A window whose plugin list is not
`all` gets `--disable plugins` too, alone for the connectors `all` ([plugins](connectors.md#plugins)). One inline table, because Codex splits a `-c` path at every dot, quotes included (`config/src/overrides.rs`), so
`-c mcp_servers."a.b".enabled=false` names a server `"a` and Codex exits at start (`invalid transport`); a
table in the value is read as TOML and merges into the configuration. The Mac VM (`tests/sandbox.sh mac live
codex`, Codex 0.166.0) showed it for a user's server, a project's and one named with a dot, new and after
`codex resume` (`/mcp` shows each `disabled (0 tools)`), and that `--disable apps` is taken
([connectors](connectors.md#what-the-vm-showed)). Codex's built-in servers (`codex_worktrees`, and
`codex_apps` without `--disable apps`) are not in the listing and stay on, as Claude Code's Chrome and
computer-use do: they are local, and a list cannot name them. A listing that fails, or arguments of any other
shape than `[-c mcp_servers={...}] [--disable plugins] --disable apps`, keep the window from starting: bosun cannot tell which servers to
switch off, and it would rather not start the window than start it with all of them. A launch looks up
once, however many times it builds its arguments: one lookup of two listings (with plugins, and with
`--disable plugins`). `launch --fingerprint` lists too, since the fingerprint holds
these arguments; when that fails during an update, the window reads as changed and its restart refuses to
start it.

**No update screen.** Once Codex has seen a newer version of itself, a start shows "Update available" and
waits for a key (seen in the Mac VM on 0.166.0), which stalls an unattended start, and the Enter that `bosun
send` presses would answer it. The launch passes `-c check_for_update_on_startup=false`, the key Codex
documents for centrally managed updates; Codex is updated the way it was installed (`brew upgrade`).

**A first prompt, always.** Codex writes no session file until its first prompt. A Codex with no file looks
just like one stopped at a screen, so `bosun launch` gives a new session a short prompt if it has nothing
to do yet. That costs one small request, once per session.

**Trust lives in `config.toml`.** `[projects."<dir>"]` with `trust_level = "trusted"`, which `bosun trust`
writes. Passing it with `-c` does not skip the screen. On that screen Enter accepts, unlike Claude Code's,
where Enter exits, so `send` must never reach it (below).

**Names are bosun's.** Codex has no way to name a session from outside, so bosun keeps a table in
`codex-sessions.json`, filled in by what Codex runs at the end of a turn (`notify=`, `bosun hook
turn-end --harness codex`; `codex-turn-end` is the same, kept for windows started before). That report has two traps, both found only by running the real thing:

- It also fires for Codex's hidden helpers, such as the one that writes a session's title, each under an
  id of its own. A thread only counts if it has a session file that is a person's (below).
- `input-messages` lists the prompts Codex still has in its history, on every turn: those of earlier turns
  too, but not the ones a compaction dropped. A compaction keeps your newest prompts up to a limit, so in a long
  session the list gets shorter. bosun used to count what it had seen, and so missed prompts typed in a turn that
  compacted (2026-12-20: three of nine). The session file keeps every prompt under an id of its own, so bosun
  remembers the id of the newest one it has seen and takes what comes after it. Where that id is not known (the
  first report of a session, the first one after the update to this, a record without an id), it counts.

**A turn** is `task_started` to `task_complete` or `turn_aborted` in the session file. The reviewer has
session files of its own, marked as such.

**Questions are on the screen only.** A session asking for approval still reads as busy, because the file
does not record the question, and Enter would answer it. So `bosun send` reads the screen first and refuses
(`lib/pane_input.py`). With the default flags Codex does not ask, so this is a guard, not a usual path.

### What Codex 0.174 showed

The live suite's `adopt-facts` part (`tests/sandbox.sh mac live codex --only adopt-facts`; [development](../development.md))
records what Codex does with a conversation bosun did not start, before bosun adopts one. It ran twice on Codex
0.174.0 on 2026-12-06. In the first run the OpenAI key had expired, so every turn ended in a 401. The second run,
on `gpt-6-luna`, got replies. Both found the same for everything that needs no reply.

- **First lines.**
  - A session from the terminal, with `--no-daemon` or without, and a fork: `source` `cli`, `thread_source`
    `user`, `originator` `codex-tui`, `agent_role` null.
  - `codex exec`'s: `source` `exec`, `originator` `codex_exec`.
  - A fork's names its parent in `forked_from_id`.
  - The automatic reviewer's: `source` `{"subagent": {"other": "guardian"}}`, `thread_source` `guardian_review`.
  - A subagent's (`spawn_agent`): `source` `{"subagent": {"thread_spawn": {"parent_thread_id": <id>, "depth":
    1, "agent_path": ..., "agent_nickname": ...}}}`, `thread_source` `subagent`.
  - So the reviewer's and a subagent's sources are objects, and `codex exec`'s is `exec`, but `codex exec`'s
    `thread_source` is `user` too: that field alone does not tell a person's session.
  - A file Codex 0.166.0 wrote reads the same (`cli`, `codex-tui`, `user`), with its own `cli_version`, so the
    minimum version stays 0.166.0.
- **Resume.**
  - `codex resume --no-daemon <id>` appends to the same file: same path and inode, its old bytes and first line
    kept, no new session file. That holds for a file 0.166.0 wrote too.
  - The resuming process holds the file, before the first prompt and after.
  - Beside the file Codex keeps `thread-writer-locks/<id>.lock` (empty) while a process writes the session, and
    removes it once none does. It also keeps `tui-thread-reference-capabilities/<id>` and
    `shell_snapshots/<id>.<n>.sh`.
- **The turn-end report** (`notify`):
  - After a resume, its `thread-id` is the resumed session's, and `input-messages` lists the prompts of the
    conversation from before the resume too.
  - A fork's report has the fork's id, and its `input-messages` list the parent's prompts before the fork's own.
    So counting what was seen per session id would take the parent's prompts as new ones.
  - A subagent's turn reports too, under its own id, with no `input-messages`.
  - The reviewer's turn does not report.
  - The title-writing helper reports, as before.
  - The `notify` in `config.toml` reported for `codex exec`, which the part started without `-c notify=`. The
    terminal sessions, started with `-c notify=`, reported through that alone, not also through the file's.
- **The background server.**
  - A session started without `--no-daemon` started no server, although `daemon_auto_start` is on.
  - `codex app-server daemon start` starts one: `codex app-server --listen unix:// --managed-daemon`, with its
    socket at `$CODEX_HOME/app-server-control/app-server-control.sock`.
  - With the server running, a session started without `--no-daemon` still had its file held by the terminal's
    own process, never by the server.
  - Once the windows quit nothing held the file, and `daemon stop` stopped the server.
- **Two writers.** While a `--no-daemon` resume held the conversation, a second resume of it without
  `--no-daemon` did not write. It showed a lock screen instead: "🔒 This conversation is open in another app.
  Close it there and press R to continue here.", with `r retry  f fork  ←/esc command center  ⌃c/q exit`. The
  first writer went on, and its file stayed whole (every line parses).
  - bosun reads that screen as a question with no input box (`CODEX_QUESTIONS` in `lib/codex_state.py`, tested over
    `tests/fixtures/codex/screens/open-elsewhere-0.174.0.*`), so `bosun send` never types into it, where `r`, `f`
    and `q` are keys. Its plain capture still shows an earlier prompt behind the input mark, which is not typed text.
  - The other order is open: a person's Codex holds the conversation first, then bosun resumes it.
- **Settings.**
  - Every turn records a `thread_settings_applied` event (model, `approval_policy`, `approvals_reviewer`,
    `reasoning_effort`, `permission_profile`, ...) and a `turn_context`, both before its request. In the first
    turn they come after `task_started`, in a later one before it, and a resume's first turn has two.
  - A resume's flags replace the settings the conversation last ran with:
    - started with full access, approvals `never`, effort high;
    - resumed `-s read-only -a never`, effort low: read-only and low. A command it was asked to run did not run,
      and the reply said the session is read-only;
    - resumed with bosun's flags (no `-a`), effort medium: workspace-write, approvals `on-request`,
      `approvals_reviewer` `auto_review` (which only this resume, the one with `--approve-for-me`, showed), and
      medium. Whether `on-request` is Codex's default or `--approve-for-me`'s, these runs cannot tell.
- **The automatic reviewer** let a command past the sandbox run (a `touch` outside the workspace) with no prompt.
- **Fork.** `codex fork --no-daemon <id>` writes a new session with a new id and leaves the parent's file
  untouched. Its file has 15 lines, one of them naming the parent, and none quotes the parent's prompts.
- **Nothing moved or rewritten.** `codex migrate-rollouts --json` reports every file `already_paginated`,
  before and after, also the 0.166.0 one.
- **A failed turn still ends.** The 401 ended each turn in `task_complete`, with `error` set and
  `last_agent_message` null, and `notify` did not run for it. So a window reads such a turn as ended, and bosun
  gets no turn-end report for it. `bosun events` and `bosun context` read that `error` (`failed_turn` in
  `lib/codex_state.py`) when the window still holds unfinished work ([events](events.md#a-turn-that-ended-on-an-api-error)).
- **Bracketed paste.** Codex asks for it: two lines pasted the way `bosun send` pastes them (`paste-buffer -p`,
  then Enter) arrived as one prompt holding both lines, as the stand-in has done since #183.
- **A repo's own MCP server switched off.** 0.174.0's terminal reads `-c` over the user's configuration without
  a trusted project's `.codex/config.toml`, so `-c mcp_servers={<server>={enabled=false}}` for a server of that
  file stopped the window ("invalid transport in mcp_servers.<server>"). Each entry the launch switches off now
  carries a stand-in transport of the server's own kind (`docs/design/connectors.md`, "What the VM showed").
- **Screens.** These are kept in `tests/fixtures/codex/screens/` (`<name>-0.174.0.txt` plain, `.ansi` as
  `capture-pane -e` gives it), and the question reader knows the first two:
  - The trust screen says "Folder access", "Trust this folder?", `› 1. Trust and continue`, `2. Back to Agent
    Command Center`, `enter continue · esc back · ⌃c quit`. Enter trusts (written to `config.toml`).
  - An approval question says "Would you like to run the following command?", with `Environment`, `Reason`, the
    command, then `1. Yes, proceed (y)`, `2. Yes, and don't ask again for commands that start with ... (p)`, `3.
    No, and tell Codex what to do differently (esc)` and `Press enter to confirm or esc to cancel`. Esc
    interrupts the turn ("Conversation interrupted"), and the command does not run.
  - The lock screen above.
  - The two-line paste in the box, and the box when it is empty (`idle-0.174.0.ansi`). 0.174.0 draws the box
    between two rules, with the status lines (the model, the folder, the conversation's title, `← for agents · ?
    for shortcuts`) right under the lower rule and no blank line between, where 0.166.0 left a blank line. The
    box reader (`codex_typed_text`) ends the box at whichever comes first; before it did, the first live run on
    0.174.0 read the status lines as unsent text, and `bosun send` never pasted into the repo window. The
    stand-in draws the same box, so the smoke section `three-agents` fails on a reader that ends it at a blank
    line only.

Still open: which order of two writers makes the lock screen (only a second writer without `--no-daemon` was
seen, while one with it held the conversation), whether a second `--no-daemon` writer gets it too, and whether the
background server takes part in it at all (it never held the file).

The stand-in (`tests/sandbox/codex-stand-in`) does the first lines, the settings event and a resume's flags
replacing it, fork and its report, the failed turn, bracketed paste, 0.174's input box between two rules and the
trust screen's words. It also holds
the reviewer's session file open beside the window's (opened first), and after each turn a subagent reports,
under an id with a file of its own and no prompts. It does not do `exec`, the server, the lock screen,
`migrate-rollouts` or the writer lock.

#### The code-mode host's first launch

The whole live run on Codex 0.174 (2026-12-06) failed the hand-over and the update's Codex parts because every
shell call of a Codex window failed. Each one waited about 40 s, then ended with `gRPC code-mode host timed out
waiting for session opening response`.

- **How 0.174 runs a command.** It goes through code mode: the model sends `exec` a script, and Codex runs it in a
  second program, `codex-code-mode-host`, which sits beside `codex` in its Homebrew folder. Codex starts it at the
  first command.
- **Homebrew marks it as downloaded** (`com.apple.quarantine`, as it does for every cask).
- **What holds it.** macOS holds the program's first launch when a window of bosun's tmux server starts it. That
  server is a launchd job (`templates/launchd-tmux.plist`, since #192), and that held even when `bosun start` was
  run over ssh. The process sits at `_dyld_start` with no CPU.
- **Seen in the log, not on the screen.** syspolicyd's log shows a Gatekeeper scan (`GK evaluateScanResult: 2`),
  then a `TCCAccessRequest`, and CoreServicesUIAgent, which shows such prompts, wakes. So it is most likely a prompt
  waiting on the VM's screen, which nobody answers. The screen was not captured (`screencapture` over ssh could not
  read it).
- **While the prompt is open,** every launch of that file waits, from every context, the ssh shell included.
- **What lets it through.** A first launch from an ssh shell goes through at once (about 1 s). After that, the
  windows' launches go through too, in about 0.05 s, though the mark stays.
- **A copy without the mark** starts at once, even from a window.
- **Not the cause.** The window's nice value, Codex's launch flags, its environment and the first prompt were each
  ruled out (`--no-daemon`, `--approve-for-me`, the sandbox settings, `notify`, `--disable apps`, resume).

The VM image runs with Gatekeeper's assessments off (`spctl`: `override=security disabled`) and still showed the
hold. **Not yet tried:**

- a real Mac with assessments on;
- a first launch from Terminal (only ssh was tried);
- whether a person can answer the prompt on the screen.

Expect the same hold at a Codex window's first command after Codex is installed. A window nobody watches then fails
every command.

**Taking the mark off first lets it through** (probe 16, the VM, 2026-12-09, without a model). Each case was a fresh
copy of one of Homebrew's Codex 0.174.0 programs with a new mark of Homebrew's shape, launched from a new window of
bosun's tmux server:

| Case | Result |
| --- | --- |
| A marked host, its first launch | held, killed at 60 s |
| The same, with the mark taken off in place first | started in 1 s |
| The mark taken off while a launch is already held, then a second launch | both held (60 s and 120 s): too late |
| `codex` itself, marked, as a `brew upgrade` leaves it | held, 60 s |
| `codex` itself with the mark taken off first | started in 4 s |
| `codex-exec-server`, marked | held, 60 s |

So after a Homebrew upgrade a window would not even start Codex until someone answered macOS. The mark has to come
off before the first launch from a window.

What bosun does about it:

- **`bosun launch` takes the mark off Codex's programs before the window starts Codex** (`let_agent_through` in
  `libexec/bosun-launch`; `let_through` in `lib/codex_state.py`, asked through the agent table as `agent_state.py
  let-through`; the check in `lib/download_marks.py`). Codex's programs are `codex` and the `codex-*` programs beside
  it (0.174: the code-mode host and `codex-exec-server`), resolved through Homebrew's link. For each one that
  carries the mark:
  - **The check.** codesign must confirm a valid signature that meets `notarized and anchor apple generic and
    certificate leaf[subject.OU] = "<team>"`, where the team is the one that signed `codex` itself: Apple notarized
    it, and it comes from Codex's own publisher. It is codesign's own check of a requirement; nothing is read from its
    text but the team the requirement names. Gatekeeper's `spctl --assess --type execute` refuses a bare program ("does
    not seem to be an app"), so it cannot do this. The check asks Apple over the network and took 0.3 to 1.3 s in the
    VM; it gives up after 30 s.
  - **Confirmed:** the mark comes off (`xattr -d`), which is what a person's answer to the prompt would allow.
  - **Not confirmed,** or the mark cannot be taken off: it stays, and the launch goes on. The window's first
    command may then wait as before, and doctor warns.
  - **Each line it says goes to the launch log.** A dry run only says what it would take off.
  - Every window launch does this, so a fresh install, each Homebrew upgrade (new files in a new version folder) and
    each restart are covered. A window already running when Codex is upgraded keeps the programs it started with.
  - `BOSUN_CLEAR_DOWNLOAD_MARKS=0` leaves the marks.
  - Uninstall does not put the marks back: that would bring the hold back, and an upgrade replaces the files anyway.
  - **Claude Code does the same** (`let_through` in `lib/claude_state.py`): a cask install carries the mark too, and
    a marked copy of it was held (probe 20, below). Its own program is the only one, with its own team. `agy`'s module
    takes nothing off: no launch of its was seen held.
- `bosun doctor` has a line for it, under the tools, from Codex's module (`install_finding` in
  `lib/codex_state.py`, asked through the agent table as `agent_state.py install-finding`). It looks at the host
  beside the `codex` the windows run. It never starts the host or changes its mark.
  - **No download mark:** fine. Codex's own installer leaves only `com.apple.provenance`, which holds nothing; on
    a Mac with that install, its hosts carry no other mark, and one had run for days.
  - **A mark, and the host running now with some CPU time used:** fine, since macOS let it start. A launch macOS
    holds sits before its first instruction with no CPU time, so it does not count.
  - **A mark the next window's launch will take off** (the same check, run without changing anything): fine.
  - **Otherwise a warning**, saying why bosun leaves the mark (the check failed, or `BOSUN_CLEAR_DOWNLOAD_MARKS=0`)
    and what to do: have Codex run one command in a terminal, or take the mark off. Whether a marked host was ever
    let through is kept where only root reads it (syspolicyd's `ExecPolicy`), and a launch over ssh left the mark
    as it was.
- The live suite no longer opens the host first: it checks that the window's launch took the mark off and said so
  (`codex_marks_taken_off` in `tests/sandbox/live.sh`), and the windows' commands working is the rest of the proof.
- The stand-in has no code-mode host. This is macOS's behaviour, not Codex's screens. The smoke and Docker
  sandboxes have `xattr` and `codesign` stand-ins (`tests/sandbox/macos/`); the codesign stand-in confirms nothing of
  a bare program, so there the launch leaves the mark and says so. The VM's `app-tools` part runs the real tools
  (`doctor_reads_marks` in `tests/install_e2e.sh`).

**This branch's launch, in the VM** (2026-12-09, `tests/sandbox.sh mac try --from checkout codex`, a fresh Homebrew
Codex and nothing opened from ssh first; Gatekeeper's assessments off there, as in every probe):

| Probe | What happened |
|---|---|
| 17 and 18: the windows' first start | the launch took the three marks off; the window's first shell command answered in 15 to 28 s |
| 17: windows launching side by side | the ones that lost the race logged "could not take ... No such xattr"; a mark another launch took off meanwhile is now no line (18: one window's lines only) |
| 19: `brew reinstall --cask codex` (all three new and marked, the old host still running), then `bosun refresh --restart-idle` with `BOSUN_RESTART_MIN_IDLE_SECONDS=0` | the restart's launch took the three marks off the new files; a new host process started and the first command answered in 17 s |

A plain `bosun refresh` leaves an idle, up-to-date window running, so after an upgrade a window keeps the old
programs until its next restart (the morning's, an update's or one by hand), which takes the marks off then.

`brew reinstall` writes back the mark it had before, the same quarantine event (Homebrew's cached download), and
probe 20 below shows a file with that mark was not held again. So probe 19's reinstall did not bring a fresh mark;
a real upgrade downloads anew, and its fresh mark stands in a copy marked anew (probes 16 and 20), which was held.

**Claude Code from Homebrew's cask is held the same way** (probe 20, the VM, 2026-12-09, Claude Code 2.1.332 by
`brew install --cask claude-code`, no model calls):

| Case | Result |
|---|---|
| A copy of the cask's `claude` with a fresh mark, `claude --version` from a new window of bosun's tmux server | held, killed at 60 s |
| The same with no mark | started in 6.3 s |
| The check on a marked copy (team of `claude` itself) | confirmed, in 1.4 s |
| `brew reinstall --cask claude-code` (the same mark back), then a restart of a Claude window | started: no fresh mark |

The installed `claude` kept its mark and still ran from the windows: something launched it outside a window first
(the setup's ssh runs, as with Codex's host). On a Mac, a person installs it and runs it in a terminal first; a
`brew upgrade` brings a new file with a fresh mark, which the windows restarted afterwards (the morning's, an
update's) would start first. Claude Code's native installer, which updates itself, downloads with no mark.

Not yet tried: a real Mac with Gatekeeper's assessments on; a real `brew upgrade` to a new version folder; whether a host held before this step (a prompt left open by a window
that failed) is let through once its held launches end.

**A new marked file is held again** (seen in the VM, 2026-12-06, without a model). After the Homebrew host had been let
through, a new marked file was held again on its first launch from a window, for 60 s until killed. Two cases:

- the same file copied to a new path, with a new mark of Homebrew's shape;
- 0.173.0's host, from its release, marked the same way.

Both marks were written by hand (`xattr -w`), in Homebrew's shape; a real `brew upgrade` was not run. So letting a
host through covers that file only. A Homebrew upgrade puts a new marked file in a new version folder, so expect
the hold at each upgrade. Codex's own installer marks nothing, so its upgrades never hold.

### Which version a window runs

A Codex record's `version` is the version of the program the process runs, as `lsof` lists its executable
(`running_version` in `lib/codex_state.py`). The release folder names it: the standalone install's
`releases/<version>-<target>/bin/codex`, or Homebrew's `Caskroom/codex/<version>/`. A program whose folder does
not name it (the Codex app's `releases/local-<hash>-<target>/`) is asked with `--version`, and only an answer of
Codex's own shape (`codex-cli 0.177.3`) counts. A script standing in for Codex runs under its interpreter, so that
yields nothing. Only when `lsof` cannot say does the record fall back to the session file's `cli_version`.

That field is the wrong answer anywhere else. The session file's first line is written once, and a resume keeps it
(as 0.174 showed, above). So a conversation the Codex app started on 0.172.0 and a window resumed on 0.174.0 still
said 0.172.0. `bosun refresh` compares the record's version with `codex --version` and found the window outdated, so
it would have restarted the window on every run. It was seen on 2026-12-12.

### What Codex 0.177 changed

Codex 0.177.3 was read in its source against 0.174.0, and the live VM's `windows` and `connectors` parts ran on it
with `gpt-6.3-astra`, which only 0.177.0 and later offer. That run had 61 passes and 0 failures, on 2026-12-12.

- **`-c` is kept only for legacy keys.** 0.175.0 deprecated `-c`/`--config` and froze the keys it still takes
  (`codex-rs/utils/cli/src/legacy_fields.rs`). Any other key is refused, inside an inline table too. Every key a
  launch passes is on the list: `sandbox_workspace_write.writable_roots` and `.network_access`,
  `check_for_update_on_startup`, `notify`, `model_reasoning_effort`, `mcp_servers.<name>.enabled`, `.command` and
  `.url`, and `features`, which `--disable` writes. Using one only counts in Codex's analytics; it prints nothing.
  When Codex removes `-c`, every launch breaks, so moving to dedicated flags is on the roadmap.
- **The flags are unchanged.** `--no-daemon` on a resume and `--approve-for-me` remain. The latter still sets
  `approvals_reviewer` `auto_review`, `approval_policy` `on-request` and `sandbox_mode` `workspace-write`, so 0.176's
  manual approval review by default does not reach a window. 0.175 scoped `--approve-for-me` to the conversation a
  launch starts, resumes or forks, which is the window's.
- **The files are unchanged.** The notify payload's shape on macOS is the same, as are `SessionMeta` and the state
  database's migrations.
- **The live suite installs the current Codex.** Before, `HOMEBREW_NO_AUTO_UPDATE` kept the base image's cask list,
  so a run tested whatever Codex was current when the image was made. `tests/sandbox/live.sh` now runs `brew update`
  before `brew install codex`, and prints the version it installed.

### What Codex 0.178 showed: its approval of a command

The live suite's `adopt-facts` question probe (`BOSUN_SANDBOX_CODEX_FX_ONLY=question`) ran Codex 0.178.0 in a mode
that asks a person (`--sandbox workspace-write --ask-for-approval on-request`) and asked it to run a command outside
its folder, on 2026-12-16. The recorded screens and rollouts are in `tests/fixtures/codex/`.

- **The session file says a call is pending, not that Codex asks.** While the dialog is up, the rollout's last entry
  of the turn is a `custom_tool_call` named `exec` whose input is JavaScript (`tools.exec_command({cmd: "...",
  sandbox_permissions: "require_escalated", justification: "..."})`), with no `custom_tool_call_output` for its call
  id yet. The file does not grow while Codex asks. A command that runs long looks the same, so the screen decides.
- **The dialog.** "Would you like to run the following command?", "Reason: ...", the command after `$ ` (wrapped over
  lines when long), the rows "1. Yes, proceed (y)", "2. Yes, and don't ask again ... (p)", "3. No, and tell Codex
  what to do differently (esc)", and the footer "Press enter to confirm or esc to cancel" last.
- **The keys.** Enter runs the command once ("You approved codex to run ... this time"). Esc cancels it ("You
  canceled the request to run ...") and interrupts the turn, so the command never runs. Two asks in one turn have
  two call ids.
- **What bosun does with it.** `bosun launch` records a Codex window's tmux pane (`codex_state.py launched`, in
  `$BOSUN_STATE_DIR/codex/<window>.json`), and a busy window whose turn has an unanswered call reads `waiting` when
  its pane shows the dialog with that call's command at its end (`lib/codex_asks.py`; one command only, else it
  stays busy). The phone answers it by keys (`docs/design/prompt-answers.md`, "Codex's approvals, by keys"). A Codex
  window started before this change has no pane on record and reads busy as before, until it restarts.

### What Codex 0.178 showed: its edits and its questions

The same probe's edits and questions parts (`BOSUN_SANDBOX_CODEX_FX_ONLY=edits` and `questions`), on 2026-12-16.
The recorded screens and rollouts are in `tests/fixtures/codex/` (`edits-*`, `question-*`).

- **Edits.** `apply_patch` outside the folder is a pending `exec` call whose JavaScript is `tools.apply_patch("***
  Begin Patch ...")`; two files are one patch with two `*** Add File:` lines. The dialog: "Would you like to make the
  following edits?", "Description: Apply proposed file edits", a "Destination: <absolute path>" line per file, "1.
  Yes, proceed (y)", "2. Yes, and don't ask again for these files (a)", "3. No, and tell Codex what to do
  differently (esc)" and the same footer as a command's. The diff shows above it. Enter writes the files; Esc writes
  none. In a short pane the whole dialog still shows. The file does not grow while Codex asks.
- **Plan mode's question** (`/plan` turns Plan mode on; its tool exists only there): a pending `exec` call,
  `tools.message_user__request_user_input({questions: [{header, id, question, options: [{label, description}]}]})`,
  and a panel: "Question 1/1 (1 unanswered)", the question, the options numbered with "None of the above" last, and
  "tab to add notes | enter to submit answer | esc to interrupt". A digit picks that option and submits it in one
  key. Its output is `{"answers": {"<id>": {"answers": ["<label>"]}}}`; Esc ends it with "aborted by user".
- **The default mode's question** (`request_user_input_async`): a `function_call` whose JSON arguments are
  `{"questions": [{"title", "options": [<strings>]}]}`, answered at once with `{"accepted":true}`; the model then
  sleeps (`sleep` calls). The transcript shows "? <question>" and its options as bullets, and above the input box,
  which stays open, "? 1 question" and "⇧← to answer". Shift-left opens a panel (the question, the options numbered
  with "Other" last, "enter submit   ⌃] skip   ⇧→ main prompt"), and a digit picks and submits. The answer arrives
  as a user message, `<send_user_message_question_reply>` with `[{"answer", "question", "questionItemId":
  "[\"request_user_input_async\",\"<call id>\",0]"}]`, and interrupts the sleep.
- **What bosun does with them.** A busy window whose turn has a pending call or an open question reads `waiting`
  when its pane shows that dialog or question (`lib/codex_asks.py`, `lib/codex_questions.py`). The phone answers
  questions by their digit and leaves edits at the Mac (`docs/design/prompt-answers.md`, "Codex's edits and
  questions").

### What Codex 0.179 showed: a sidebar beside the conversation

Codex 0.179's sidebar (a file it shows, in tabs, opened from a link in the conversation or by the model; a side chat;
its chooser) and its Command Center (the agents' list) are panes beside the conversation, each behind a `│` drawn dim
on every row of the screen (`paint_divider`, in its `tui/src/app/side_pane.rs`), with one column of padding after it.
A capture of the pane gives each row whole, the conversation's text and then the sidebar's. On 2026-12-20 a window with
`Findings.md` in its sidebar refused every `bosun send` and `refresh --restart-idle`, saying its input line held unsent
text: the box's placeholder and the divider are dim, so the box's row read as the sidebar's table row beside it, until
the sidebar was closed by hand.

Which pane takes the keys is the focus, and the screen shows it only at the sidebar's foot: without the keys it says how
to give it them (`⌃x s focus sidebar`), with them it names its own (`esc close · c copy path`, `esc back`), and the
conversation's composer looks the same either way. A paste while a file in the sidebar has the keys goes to that file's
search (`TuiEvent::Paste` in its `tui/src/app/sidebar_document.rs`), and Enter follows a link; a side chat has a
composer of its own. So bosun splits a screen at a column that holds `│` on nearly every row and on its last row with
anything on it (`panes` in `lib/screen_text.py`; a table in the conversation stops above the box), reads the box in the
pane that holds it and a question pane by pane (`codex_typed_text`, `codex_question` in `lib/codex_state.py`), and
pastes only while exactly one pane holds a box and every other pane says at its foot that it does not have the keys
(`codex_keys_elsewhere`, the agent's `Screen.elsewhere`). Otherwise `pane_input.py typed` exits 5 with the reason, and
`send` waits and then refuses, and `refresh` puts the restart off, saying that a pane beside the input box may have the
keys. What the Command Center and a side chat say at their foot is not known yet, so bosun refuses beside them too.

A pane narrower than 100 columns (`MIN_SPLIT_WIDTH`) never shows the two side by side: the sidebar is hidden while the
conversation has the keys, and fills the screen once it has them, with no box in sight and its keys at its foot
(`enter open · esc back · ↑/↓ move · ⌃x - hide pane` for its chooser). The live suite saw what a paste does there: with
the chooser filling an 80-column pane, a `bosun send` (whose reader found no box) went to the chooser, and its Enter
opened a side chat with the prompt; once a `/` typed there had opened its find field, a paste went into the search.
Codex draws its box whenever the box has the keys, so a screen of a Codex window with no box and no question is
refused (`BOX_HIDDEN`): a view of Codex's has the keys there. `send`, `refresh` and the events pass the window's agent to
the reader (`paste_blocker <window> [pane] [agent]`); a reader asked with no agent judges only an agent whose box
it sees, since a screen without one says nothing of whose it is.

The screens in the unit tests are built from that source, one whole frame from Codex's own snapshots
(`tests/fixtures/codex/screens/sidebar-chooser-0.179.0.txt`), and the screens the live suite recorded: the sidebar
beside the conversation at 180 columns, without and with the keys (`sidebar-beside-0.179.0.ansi`,
`sidebar-beside-focused-0.179.0.ansi`), and filling an 80-column pane (`sidebar-full-0.179.0.ansi`, its chooser;
`sidebar-file-full-0.179.0.ansi`, a file). The live `codex-asks` part opens a file in a real Codex's sidebar, side
by side at 180 columns and filling the screen at 80, and checks that send delivers beside it and refuses once it has
the keys, side by side and filling the screen; its screens are facts of the run.

The phone's readers (`lib/codex_asks.py`, [Prompt answers](prompt-answers.md#codexs-edits-and-questions)) read
Codex's dialog and its questions pane by pane too, and press a key only while the pane that shows the ask has the
keys by the same rule, which `lib/codex_panes.py` holds for both (`others_without_keys`). The live `codex-asks` part
showed what else to know there: the approval dialog is drawn over the whole screen, the sidebar hidden, and Esc and
Enter reach it even after `⌃x s` gave the hidden sidebar the keys (Codex routes keys to its own dialogs and panels
first); afterwards the sidebar comes back, with the keys or without. Plan mode's question panel hides it the same
way. The default mode's question stays beside the sidebar, and once its panel is open the panel keeps the keys
(`⌃x s` there only types its `s` into the panel's Other answer) and the sidebar drops its hint, the file's rows
taking its place. So beside that panel a pane counts as one without the keys unless its foot names keys of its
own (`esc close`); anywhere else, and for `send`, only a foot that says so counts. The part answers the approval
with the sidebar open, and both questions beside it, the sidebar's file longer than the screen; its screens are
fixtures (`approval-sidebar-open-0.179.0.ansi`, `question-aside-sidebar-0.179.0.ansi`,
`question-aside-open-sidebar-0.179.0.ansi`, `question-aside-long-sidebar-0.179.0.ansi`,
`question-aside-open-long-sidebar-0.179.0.ansi`, `question-plan-sidebar-0.179.0.ansi`).

### What Codex 0.180 showed: a prompt and what came before it

Read in two working windows' session files on a Mac (2026-12-30, 399 messages), for the notice of an approval typed in
the wrong window ([phone-relay.md](phone-relay.md), "An approval in the wrong window"):

- Each message to Codex is an `item_completed` record with an item `UserMessage`, its text in `content` and the time in
  `timestamp`; each of its own is an `AgentMessage`, a comment (`commentary`) or the answer (`final_answer`).
- It also speaks through tools: `request_user_input_async` asks a question and lets the turn go on, and
  `send_message_to_user_async` says something. An answer to such a question is a `UserMessage` that starts with
  `<send_user_message_question_reply>`, which bosun does not take for typed words, as before.
- A file of 550 MB took 3 seconds to read through from its end.
- No scheduled prompt was in either file. The source (`rust-v0.180.0`) sends a scheduled heartbeat as a message
  wrapped in `<heartbeat>`, which bosun already skips; not seen live.

### Whose a session is

One question every agent answers (`whose_conversation` in `Agent`, `lib/agent_state.py`; `agent_state.py whose
<agent> <id>`): whose is the conversation the agent keeps under an id? The answer is a `Conversation`
(`lib/agent_files.py`): a person's, a helper's of the agent's own (with what it is, in words a refusal can quote),
none, or unsupported, which an agent says when bosun cannot tell yet. `bosun adopt` (stage A2 of
[the projects plan](projects.md)) asks it through the table, never an agent by name.

`bosun adopt` asks each agent six more things (`lib/adopt.py`): `find_conversation` (a `Found`: whose it is, the
folder it was started in, its file, the processes that hold that file now, how to close it where it is open, and a
problem of the agent's own that stops it being adopted), `claim` (record it under the window's conversation name in
the agent's table, raising `ClaimError` when the agent cannot), `on_record` (what the table has under a name, its
raw entry too), `names_of` (the names the table records an id under, so that one conversation never runs in two
windows), `restore` (an entry put back as it was, for `--forget` after `--replace`) and `unclaim` (take that entry
out, only when it records that id; Claude Code leaves a `{"forgotten": <id>}` mark, so that its launch's adoption
from signals never takes the conversation back). Codex reads the session file's first line alone,
bounded at 4 MB, and asks `lsof` for the processes holding the file, whatever their command line (an editor's
Codex too); `claim` writes `codex-sessions.json` with no `prompts`, so the first turn's report takes only its last
prompt as new. Claude Code gets its holder from its running-session records and claims under its table's lock.
`agy`'s is an entry in `agy-sessions.json`, from `agy`'s own index of conversations (stage B5). What bosun adopted is also in its own record,
`adopted.json` (`lib/adoption.py`), which the launch reads for the adoption prompt and the refusal to start a blank
conversation in place of an adopted one that no longer resolves.

- **Codex** goes by the session file's first line, in one function, `persons_conversation` (`lib/codex_state.py`):
  a person's when `thread_source` is `user` and `source` is `cli` or `vscode`, or, in a file from before
  `thread_source`, when `source` is `cli`. `vscode` is what a terminal session says on a Mac whose Codex runs
  through its background server. Never `codex exec`'s, the reviewer's or a subagent's. Every reading of which
  session is a window's goes through it: `main_rollout` (so `record`, `registered`, `running` and `live_pid`), the
  turn-end report (`turn_report`, which logs a helper's as ignored and names it) and `prompt_history`. Tested over
  the first lines A0 recorded, in `tests/fixtures/codex/first-lines/`.
- **Claude Code** goes by the transcript's first entry that says where its messages came from: a script's when its
  `entrypoint` starts with `sdk` (`claude -p`, the Agent SDK), a subagent's when it is a sidechain, else a person's.
  A subagent's own transcript lies under its parent's folder, so its id names no conversation.
- **`agy`** answers unsupported for a conversation it has (`conversations/<id>.db`), and none for an id it has
  not: bosun has not yet seen what in it tells a person's from one `agy` ran for itself.

### An agent that exits

A window's command is `bosun launch <window> ; bosun hook agent-exit --window <window> --status $? ; exec <shell> -l`.
`launch` becomes the agent with `exec`, so only the pane's shell can say how it ended, and it does so in the step after
(`$status` in fish and csh). `lib/agent_exit.py` keeps one file per window, `launches/<session>/<window>.exit`:

- `launch` writes the mark (agent, pid, the pane shell's pid) as its last act before `exec`, in place of the last
  one's. The hook adds the time and status only to a mark of its own shell whose process is gone: a launch that was
  refused is no exit, and neither is an agent suspended with Ctrl-Z.
- `bosun refresh` says in the mark that it is about to stop the agent, so one it could not start again reads "bosun
  stopped its agent", never as one that quit.
- The lists show it only for a window that is there with no agent in it, read, starting or typed by hand.
- The exit starts nothing, the owner's choice: one that dies at each start would otherwise do so all night. What
  starts it again is what did before: `bosun refresh` of every window (the morning run's) and an update, for a
  window in `sessions.yml`. `bosun refresh <window>` does at once, also for a window outside `sessions.yml`, and
  also typed in that very window (its own processes are left out of what must end first).
- It is told only when it matters. An alert for every exit would be noise, so the watchdog's `agent-exited` check
  (`lib/watchdog.py`) speaks once per exit, for a repo window that holds open ledger items and has had no agent for 10
  minutes: one alert, and with it one event for the orchestrator, of the type `waiting` (its fast lane; a type of its
  own would need a new default there, and an older bosun could not read it after an update taken back). The line says
  what starts the agent again; whether to is the owner's to say. It waits out the morning run, which may start it.

The status says less on `agy`. On a real 1.6.2 (22 December 2026, `BOSUN_SANDBOX_AGY_ONLY=exits`), Ctrl-C twice and
Ctrl-D twice on an empty box, `/exit`, SIGTERM, SIGHUP and SIGINT each ended it with status 0 and "CLI program
exited" in its log, with no line about a signal; only SIGKILL left another status (137) and no such line. So a 0
there says that `agy` ended in order, never who ended it.

A Ctrl-C that kills the agent itself, before it reads its keys, also stops zsh and tcsh from going on to the next
step: the window closes, as it did before this step was there, and nothing is recorded (bash goes on, status 130).

Not recorded: the `checkin` window, which runs no agent; one started by hand with `bosun launch` in a pane's shell,
which has no step after it; a window closed with its agent (`kill-window`, a lost server), where the shell goes too.

## What windows do not have yet

What a Claude Code window has and the others lack. The `agy` column is a preview's: what the build found,
with the facts and their reasons in [the design note](antigravity.md#part-2-agy-windows).

| Feature | On Codex | On `agy` |
|---|---|---|
| The orchestrator | Claude Code only, and it must be installed. `BOSUN_ORCHESTRATOR=""` runs windows with no orchestrator and stops preflight asking for it, but `bosun init`, `install.sh` and `bosun doctor` still require the `claude` command | Claude Code only, and the headless jobs (login check, learning, the Slack watcher) stay on it too |
| Remote Control from your phone | No such thing: drive the window from a terminal | Asked for with `--remote-control`; the live run has not shown it yet |
| A revoked login | Not reported. `codex login status` only says a key is there, and a failed request shows on the screen but not in the session file | Not reported: bosun checks that the Keychain item exists, with no model call |
| What you said in a window | Recorded when the turn ends, not when you press Return, because that is when Codex reports it; so is the phone's notice of an approval typed in the wrong window | Recorded at the first `PreInvocation` that carries a new `lastUserInput`, so when the turn starts |
| A prompt the session scheduled for itself, told by its text | No such check: a scheduled heartbeat starts with a tag, which is skipped anyway (from the source, not seen live); cron automations not tested | The check runs, though a fired timer never reaches the hook as typed (1.6.6) |
| The watchdog's `waiting`, `spend-limit`, `context-size` and `no-credit` | `waiting` fires for Codex's approvals (a command's, edits') and its questions, read from the window's screen while a call in the session file has no output yet or a question has no answer (below). With bosun's default flags (`--approve-for-me`) Codex never asks for an approval, but it can still ask a question. Its other dialogs read as busy; `bosun send` reads them from the screen (above). The other three read Claude Code's transcripts | `waiting` fires from `agy`'s dialogs, read from the screen while a window is busy. `spend-limit`, `context-size` and `no-credit` read Claude Code's transcripts, so not for `agy` |
| Impact stats and daily learning | Read Claude Code's transcripts, so Codex sessions are not counted. `lib/learn_digest.py`'s `Harness` protocol is where an adapter goes | Not counted: `agy`'s transcript store is undocumented |
| Autocompact | Claude Code only: `BOSUN_AUTOCOMPACT_TOKENS` and `autocompact:` do nothing on a Codex window | None: `BOSUN_AUTOCOMPACT_TOKENS` and `autocompact:` do nothing |
| `shell`, `idle-bg` and the watchdog's `long-shell` | Codex's session file records only idle or busy, so a background command left running does not show | `shell` shows at a `Stop` with `fullyIdle` false (a background command still runs) |
| Per-task model and effort on a running session | A task's settings reach a running Claude Code session through a subagent, an instruction that names its Agent tool. A running Codex session gets the task at its own settings. A window opened for the task (`--new`) does start at them | No subagent: the task runs at the window's settings; `--new` starts at the task's |
| The advisor (`BOSUN_ADVISOR_MODEL`) and the effort policy | Neither: Codex has no advisor, and its prompt does not get the effort policy (no subagents at an effort of their own) | Neither, for the same reasons |
| `bosun resolve` | Claude Code's record only (`claude-sessions.json`). A Codex window's are in `codex-sessions.json` | Names are in `agy-sessions.json` |
| Compact-context and signal hooks | Claude Code only. Codex has hooks, but each new one stops at a review screen until a person accepts it, which is why bosun uses `notify=` | bosun's plugin carries `agy`'s own hooks (status, what you said); no compact-context or signal hooks, and no hook when a window exits |
| A real GitHub login inside a session | Not tested: the runs so far used a stand-in `gh`. A real one is expected to go through the reviewer, since the sandbox blocks the Keychain | bosun's plugin lets allow-listed `git`, `gh` and `bosun` commands past `agy`'s sandbox, in bosun windows only. Repo git hooks do not run in an `agy` window. Not yet run with a real login |

## Adding another

1. A profile in `lib/harnesses/<harness>.sh`, so preflight can check it (`tests/unit/test_preflight.py`
   checks it has every function).
2. A `lib/<harness>_state.py` with the functions of `Agent` (among them `whose_conversation`, which may answer
   `Whose.UNSUPPORTED` until the agent's files are understood, and `find_conversation` and `claim`, which may
   refuse in the same case; [Whose a session is](#whose-a-session-is)) and a `PROFILE` (`Profile` in `lib/agent_files.py`:
   say what the agent is and can do, with a `Screen` and, if it reports its turns, a `TurnEnd`), and a line in
   `AGENTS` (`lib/agent_state.py`). `mypy` checks it has them all. Then write the shell's table again,
   `python3 lib/agent_state.py profiles >lib/agent_profiles.tsv` (as after any change to a profile's columns).
3. `lib/launch/<harness>.sh`, with the functions of `lib/launch/codex.sh`.
   Its `lib/connectors_<harness>.py` (`main`, `doctor_line`; `Profile.connectors` names it) holds a window to
   its list of connectors, and the module `Profile.plugins` names (`plugins_doctor_line`) says what it does with
   a window's plugin list.
4. A stand-in in `tests/sandbox/`, a section of `tests/sandbox/fresh_user.sh`, and a run with the real thing:
   `tests/sandbox.sh mac live <harness>`. The stand-in only behaves the way you already believed: every trap
   above was found by the real run, so teach the stand-in each one afterwards. The windows of every agent also run
   side by side, in one `sessions.yml`: the smoke section `three-agents` and the Docker day `the_first_day_mixed`
   (start, `sessions --json`, send, a hand-over whose window files its own report, refresh, an update's restart); a
   new agent joins both. Its stand-in reads a bracketed paste as one prompt and runs a line that begins `run `, of a
   hand-over its `Ask:` line alone, as the other stand-ins do.
5. `tests/unit/test_agent_names.py` must still pass: it fails on an agent's id as a string constant in shared
   Python, or as a case arm or comparison in shared shell. Its `ALLOWED` lists the files that hold what only
   Claude Code has; a new agent adds nothing there, and its own modules are taken from `AGENTS`,
   `Profile.connectors` and `Profile.plugins`. An agent other than the orchestrator's also needs `setup_sessions` and `setup_note` in its
   profile (`tests/unit/test_agent_profiles.py` checks), which `bosun init` shows when it is chosen.
   An agent that needs something set up once (a plugin installed in it) declares `Profile.setup`, an `AgentSetup`:
   `bosun launch` makes it before the agent's first window starts (`agent_setup` in `lib/agents.sh`, holding
   `agent-setup.lock`), records it in `agent-changes.json`, and `bosun uninstall` undoes it. One that bosun
   starts with its own auto-update off declares `Profile.update_args`, the arguments of its command that update
   it, which `bosun morning` runs once, before the windows start (`update_agents`); a failure is a problem in
   the notification and stops nothing.
   Its prompts answered from the phone take `Profile.asks` with `keys` (`AnswerKeys`) and `shows`. `bosun phone
   answer` checks the screen with `shows` before every key, so an agent whose answer is several keys and whose
   screen changes after the first one needs a rule of its own in its module first (how its screen should read
   between keys), or its second key is refused as "changed" ([the phone relay](phone-relay.md)).
6. The docs: this note, [Configuration](../configuration.md#running-repo-sessions-on-codex), the README's Status section,
   [Known limits](../limits.md) and `ROADMAP.md`.
