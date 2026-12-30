# Design note: Antigravity windows, and agents that say what they can do

bosun runs repo windows on Claude Code or Codex. This adds Google's Antigravity CLI (`agy`) as a third, and
first makes adding an agent what [Agents](harnesses.md) says it is: a module per agent, with no agent's name
in shared code. Status: approved, 2026-11-10. Part 1 built (#36, plan `docs/plans/agent-profiles.md`). Part 2
amended after a run of the real `agy` in the macOS VM (2026-11-11), and approved the same day; plan
`docs/plans/antigravity.md`. Part 2 built and merged as a preview; its live run on the real `agy` is still to pass.

## Why

- **I asked for Antigravity** next to Claude Code and Codex, on my personal Google account. Since Google I/O
  (2026-05-19) `agy` is a terminal coding agent of its own (v1.5.3 on 2026-11-07), and it took over from Gemini
  CLI for personal accounts on 2026-06-18. Gemini CLI now serves only paid API keys, Vertex AI and enterprise
  accounts, so it is not the one to add.
- **It tests the framework.** Codex arrived in one pull request of about 80 files. A third agent should cost
  an adapter and a real run, not another sweep through shared code. Today about eight places in shared code
  still name `claude` or `codex` (below), against the design note's own rule.
- **What else is next** (research, 2026-11-10): OpenCode, then GitHub Copilot CLI. Both are on the
  roadmap; neither is in this change.

## Goals

1. **Agents describe themselves.** Each agent module declares what it is and what it can do; shared code
   asks that, never an agent's name.
2. **A repo window can run on `agy`**, unattended in its `auto` mode, as a Codex window can: started and
   resumed under its bosun name, its status known, its folder trusted, its connectors held to its list, and
   brought along by `bosun update`.
3. **Nothing changes for Claude Code and Codex windows.** The first part is a refactor with no change in
   behaviour, and its pull request says so.

## Non-goals

- The orchestrator stays on Claude Code. It stands on `--plugin-dir`, `--append-system-prompt`, a settings
  file per launch and blocking hooks; `agy` takes plugins, rules and hooks only globally, and has no system
  prompt flag.
- The headless jobs (the login check, learning, the Slack watcher) stay on Claude Code. They need a budget
  cap, tool and MCP isolation and a cost in the result, which `agy -p` does not give.
- Transcript-based features on `agy` windows: Impact stats, daily learning, the watchdog's `context-size` and
  `spend-limit`. `agy`'s transcript store is undocumented (SQLite since 1.0.4); this leaves them out, as for
  Codex.
- Business accounts. `auto` is offered to personal accounts only; a business account would need
  `--dangerously-skip-permissions` on every window. bosun gives it only to a window whose `sessions.yml` entry says
  `permissions: skip` ([Permissions](../permissions.md#one-window-with-fewer-checks)), never as the default.
- OpenCode, Copilot CLI, and a generic ACP adapter.

## Anti-goals

- **Never more than a window's list.** An `agy` window that cannot be held to its connectors does not start.
- **Never a blank conversation under a window's name.** `agy --conversation <id>` with an id it does not know
  starts a fresh one without failing, so bosun checks the conversation is there before it resumes.
- **Nothing of the user's Antigravity setup changed behind their back.** `agy`'s MCP servers, hooks, plugins
  and rules live in `~/.gemini/config/`, which the Antigravity app and IDE read too. bosun writes there only
  what it records (`lib/agent_changes.py`) and `bosun uninstall` takes back.
- **No status guessed.** A signal an agent lacks reads as unknown, never as idle.

## Part 1: agents that say what they can do

Each agent module (`lib/claude_state.py`, `lib/codex_state.py`, `lib/agy_state.py`) gains a `PROFILE`, one
frozen dataclass declared next to its `HARNESS`:

- **Its config keys.** The binary, the window flags and the default model: `BOSUN_CLAUDE_BIN`,
  `BOSUN_CLAUDE_FLAGS`, `BOSUN_MODEL` for Claude Code (their names stay); `BOSUN_CODEX_BIN`,
  `BOSUN_CODEX_FLAGS`, `BOSUN_CODEX_MODEL` for Codex; `BOSUN_AGY_BIN`, `BOSUN_AGY_FLAGS`, `BOSUN_AGY_MODEL` for
  `agy`. Their defaults stay in `lib/common.sh`, as every key's do.
- **What it can do**, each a value shared code reads instead of a name:
  - how a window's name maps to a session: the agent names it (Claude Code), or bosun keeps a table (Codex,
    `agy`);
  - which statuses it can report: `idle` and `busy` always; `waiting` and `shell` only where it has a signal;
  - Remote Control, autocompact, and per-task subagents (the `SUBAGENT_HARNESS` check today);
  - how a window's connectors are held: by the agent at launch (Claude Code's allow list, Codex's switches),
    or by refusing to start a window the agent cannot hold to its list (`agy`);
  - the hook command, if any, that bosun installs or names at launch, and the state files it keeps (for
    `STATE_FILES` and the update's `IN_FLIGHT`).

The shell reads a profile through one lookup per command (`agent_state profile`), not a Python start per
question. The places that name an agent today then read the profile:

| Today | Becomes |
|---|---|
| `harness_bin`, `harness_default_model` (`lib/agents.sh`): a `case` on the name | the profile's keys |
| `agent_pid_starting`, and the `BOSUN_*_BIN` passed by name to `agent_state` and preflight | every agent's binary, from `AGENTS` |
| the `default_model` hash in `window_specs`'s Ruby (`lib/common.sh`) | the profile's model key, handed in |
| `init_plan`'s `CLAUDE`/`CODEX` check and `OTHER_AGENTS` | `AGENTS` |
| `connectors.py`'s `claude` and `codex` subcommands, `DOCTOR_LINES` | one subcommand that asks the window's agent module |
| `SUBAGENT_HARNESS` (`lib/delegate.py`) | the profile's subagents |
| `pane_input`'s `question` and `rejected`, applied to every window | each agent's own screen readers |
| `codex-turn-end` in `lib/hook.py` and `libexec/bosun-hook` | `bosun hook turn-end --harness <h>`, the module's handler (`codex-turn-end` stays as an alias for windows started before) |

What only Claude Code has (its login checks, the headless jobs, the transcripts Impact and learning read)
stays named, as the note already allows, since no interface describes it yet.

A unit test fails when shared code compares a harness id string, so the rule holds after this change.

## Part 2: `agy` windows

A run of the real `agy` 1.5.5 in the macOS VM (2026-11-11) settled most of what its docs left open. Each
item says what bosun does and what the run showed; what is still open is under Testing. Three findings change
the note's first version, each marked below: the status of an `agy` window also comes from its screen,
bosun's plugin is installed by the first launch that needs it, and its approval lets commands past the
sandbox.

- **Installing and checking.** `lib/harnesses/agy.sh`, a preflight profile. `agy --version` prints the bare
  version (`1.5.5`), checked against a minimum of 1.5.5, the version the run saw. The login is checked with no
  model call: the Keychain item whose service is `gemini`, looked up without reading it. `agy`'s own installer
  (`curl -fsSL https://antigravity.google/cli/install.sh | bash`) puts `agy` in `~/.local/bin` and does not add
  that to PATH; preflight says both. bosun installs nothing.
- **First-run screens.** A person runs `agy` once to sign in and finish its first-run screens; preflight checks
  `~/.gemini/antigravity-cli/cache/onboarding.json` for `onboardingComplete`.
- **A Gemini API key instead of a sign-in** (`agy` 1.5.30's changelog): `modelProvider` `"gemini"` in
  `~/.gemini/antigravity-cli/settings.json` and `GEMINI_API_KEY` in the environment. bosun takes that for a login
  (`api_key_mode`, preflight says so) once its first-run screens are done, which a key does not skip (1.5.30: the
  colour scheme and the rest, at which every window of the first key run waited), and the launch leaves out `--remote-control`, at which `agy` on a key exits
  with code 2: such a window has no Remote Control. `agy` also has no account quota and another model list there.
  `tests/sandbox.sh mac live agy` uses it when the Keychain holds a key as `bosun-sandbox-gemini`, so that nobody
  signs in: the run records the onboarding as done in agy's cache instead (the last screen asks whether Google may
  collect the person's interactions, which a test never answers), and checks that `agy` then starts at its prompt.
- **The login reaches only a desktop session.** `agy` reads its login from the Keychain only when neither
  `SSH_CLIENT` nor `SSH_CONNECTION` is set (otherwise it looks for a login file it never wrote), and over ssh
  the Keychain is locked anyway. bosun's tmux server is started by launchd in the desktop session, where the
  run showed the login works. The launch unsets those two variables, in case a tmux server inherited them from
  an ssh session, and preflight says that a check run over ssh cannot see the login.
- **Starting.** `agy --prompt-interactive=<prompt> --settings <json> --log-file <log> --model <m> --effort <e>
  --remote-control`:
  - `auto` comes from `--settings '{"agentMode":"auto"}'`. `--mode auto` is dropped at startup with only a line
    in `agy`'s log ("auto mode is unavailable, falling back to default"), which would leave the window stopping
    at every command for a person. `--settings` holds for this session only and is never saved.
  - No `--add-dir`. `agy` runs the agent's commands in the first of its workspace folders in sorted order, so a
    state folder could take over from the repo. `auto`'s sandbox makes `.git` read-only and has no network, but
    a command it stops is retried past the sandbox, which `auto`'s reviewer passes (a commit landed so), and
    bosun's plugin lets exactly `git`, `gh` and `bosun` commands past it (below).
  - `AGY_CLI_DISABLE_AUTO_UPDATE=true`, which the run showed it honours. bosun records the version a window
    started on. The morning run updates `agy` once with `agy update` before it starts or refreshes the
    windows, and `bosun refresh` restarts an idle window that runs an older version than the one installed,
    as it does for Claude Code. My call: `agy` keeps itself current anyway, and this only moves when to a
    quiet moment.
  - `--remote-control`, as Claude Code windows get theirs. The run did not try it; the live run shows it.
  - The marker: `--log-file <bosun's log folder>/agy-<window>.log` among the flags before the first prompt,
    which `ps` shows and which keeps `agy` from adding a log of its own under `~/.gemini` at every start; bosun
    finds its own `agy` processes by it, and by nothing in a process's environment, which macOS 27.2 keeps from
    `ps` even for a user's own processes. The launch writes the log file's path into the window's status file too,
    and only an `agy` with that very path is the window: a window of the same name under another bosun's state
    folder is not (2026-12-25: a test suite took another suite's for its own, and refused to restart it). A window
    launched before the path was written goes by the log file's name alone until its next start.
    `BOSUN_WINDOW=<window>` is in `agy`'s environment too, which reaches
    every hook (`agy` passes its environment through): that is for the hooks, never read from the process. The
    launch writes the window's tmux pane and server socket into the window's status file.
  - An `agy` without the marker in a window's pane (one typed in its shell after `agy` exited, as on 2026-12-21:
    `agy --conversation=<id>`, which resumed the window's conversation) is no window's agent: it runs none of
    bosun's hooks (no `BOSUN_HOOK_CMD` in its environment), so its status file stays where the last launch left it,
    and with `permissions: skip` gone it stops at its own dialogs. bosun says what it is rather than adopt it:
    `bosun sessions` lists it at `started outside bosun` (`agent_files.STARTED_OUTSIDE`, from the module's
    `launch_settings`), `send --list` as `agy:outside`, `send` refuses it, `refresh` leaves it alone, and the
    watchdog says to quit it there and run `bosun refresh <window>`. A dialog it waits at is read from its screen
    alone (`agy_asks.permission_asks`, the `permission` reader of `agy`'s `Screen`; a 1.6.1 one, which hides a long
    command's lines: `tests/fixtures/agy/screens/dialog-1.6.1.txt`): the watchdog's `waiting` check alerts once when
    the same one has been there for 15 minutes ([watchdog.md](../watchdog.md#the-checks)).
  - Model and effort: `agy models` lists names with the effort in them (`gemini-3.8-flash-low`). bosun passes
    the base name and `--effort`, and an effort above `high` as `high`: `xhigh` silently switched a model to
    another. `/model` is never pasted into a window, since `agy` saves it for every later session, as Claude
    Code does.
  - The first prompt is passed with `=`, so one that starts with `-` is no flag (seen).
- **Names and resuming.** bosun keeps `agy-sessions.json`: a window's name and folder to its conversation id,
  written by its `SessionStart` hook, which fires at a new conversation's first prompt and never on a resume.
  A launch resumes with `--conversation <id>` only if `~/.gemini/antigravity-cli/conversations/<id>.db` is
  there, and never uses `-c` ("the latest in this folder"), which two windows in one repo would share. A resuming launch also records that conversation in the window's status file, idle, since `agy` fires no hook until a prompt and a resume may have none: the window is a session at once. A new conversation is none until its first hook names it. `agy`
  starts a fresh conversation under an unknown id without failing, so the launch also tells bosun's hooks the
  id it resumed: the window's first `PreInvocation` stops the turn before its model call if `agy` reports
  another id, and bosun says so in the launch log and alerts.
- **Subagents.** `agy` runs its hooks in a subagent's session too (its changelog, 1.5.22), with the subagent's
  own `conversationId` and the conversation it serves as `rootConversationId`. The hooks go by that root
  (`root_of`; without the field, by `agy`'s index below): a subagent's model call in a resumed window is let
  through, not taken for a wrong resume, and its `SessionStart` and `Stop` write nothing, so a subagent never
  takes the window's name or ends its busy status. A live run has yet to record such a payload.
- **Adopting a conversation** (`bosun adopt <window> <id> --harness agy`, stage B5 of [projects](projects.md)).
  `agy` 1.5.30 keeps an index of its conversations, `~/.gemini/antigravity-cli/conversation_summaries.db`
  (SQLite; its schema is `tests/fixtures/agy/conversation-summaries-1.5.30.sql`), read on a Mac without starting
  `agy`. A person's conversation there has no parent, depth 0 and no agent's name; each subagent has a row of its
  own with its parent, depth and agent. Its folder is the first of its `workspace_uris`. bosun reads the index
  read-only (`mode=ro`, else `immutable=1`), never the conversation's own file: the database and its WAL are left
  as they are, and only the WAL's shared-memory index (`-shm`) is touched, as by every reader of it (seen on a Mac:
  its time changed, the others' did not). Who holds a conversation is `lsof` on its file and on
  `presence/<id>.lock`, which `agy` keeps for every conversation; that an open `agy` holds one of them is to be
  confirmed in the live run (`mac live agy`, its adopt part), which the stand-in assumes. The claim is an entry in
  `agy-sessions.json`, under its lock (`agy-sessions.lock`, which the `SessionStart` hook also takes), and the
  window's next start resumes it with the adoption prompt, as for Codex.
- **Status.** From bosun's hooks: busy at `PreInvocation`, idle at `Stop`, and `shell` at a `Stop` with
  `fullyIdle` false (a background command still runs; when it ends, `agy` starts a turn by itself). Each
  window's status and when it changed are a file in bosun's state folder. Esc cancels a turn with no hook at
  all, so a busy status alone could stay busy for good. So while the hooks say busy, the adapter reads the
  window's screen (the launch recorded its tmux pane in the status file): `agy`'s idle footer over an empty box means
  the turn ended, and the window is idle from then; a dialog ("↑/↓ Navigate") means it waits for a person, and
  the window is `waiting`, since the later of the model call's busy stamp and `askedAt`, which bosun's PreToolUse
  hook writes when it leaves a `run_command` to `agy` (so each dialog keeps one time through its wait, and two
  commands of one model call that both ask get two: a phone ask id and an alert each). (1.5.5's reviewer asked for a push to `main`; 1.5.13's asks nothing once bosun's plugin
  approved a command, and did not ask for one it left alone in a session either. 1.5.30 asks for a shell command
  that writes a file, `echo a note > NOTES.txt`, which bosun's plugin leaves alone, in a session signed in and on
  a key alike: the live run's turns commit with `--allow-empty` instead, so that they reach the git and gh they test.) `agy` 1.5.13 draws the idle
  hint in a grey that bosun's reader of typed text drops as a placeholder, so the footer is read with its escapes
  taken off (a session showed every Esc'd window reading busy for good before that). Both are what the screen shows,
  not a guess, and only a busy status is checked, so an idle window costs nothing. (Changed: the first version
  had no `waiting` for `agy` windows.) What you said in the window is recorded at the first `PreInvocation`
  that carries a new `lastUserInput`; a turn `agy` starts by itself repeats the last one, which is not new.
- **bosun's hooks, as an `agy` plugin.** `--settings` refuses hooks, and otherwise `agy` reads them only from a
  workspace file (which would dirty the repo), the global `hooks.json` (the app's too) or a plugin. So bosun
  installs a plugin of its own, `bosun`, with `agy plugin install`, when a window first starts on `agy` (in
  `bosun launch`, under a lock) and again when the plugin's files change; never otherwise. It installs without
  asking anyone, and its hooks run without approval. Each hook is one line: without `BOSUN_HOOK_CMD` in its
  environment (any `agy` session bosun did not start) it exits at once and prints nothing; in a bosun window it
  runs bosun's hook. Printing nothing matters: `agy` takes an empty answer as no opinion, but `{}` or a failing
  hook as a refusal of the tool. The plugin is recorded in `lib/agent_changes.py`, and `bosun uninstall` runs
  `agy plugin uninstall` and removes what that leaves behind (`plugin_data/bosun/`, and `import_manifest.json`
  if the plugin made it). (Changed: the first version installed it at `bosun init` and `bosun update`; the
  first launch on `agy` covers both, and windows added later.)
- **What bosun's plugin approves.** Its `PreToolUse` hook answers `auto_approve` with `BypassSandbox` for a
  `run_command` that is one simple command alone (no `&&`, `||` or `;`, no pipe, `&`, redirection, group,
  substitution, wrapper or newline: what runs before a push in the same line could change what its approval
  read), and that command `git`, `gh` or `bosun` in one of the exact shapes of its allowlist (`GIT`, `GH` and
  `BOSUN` in `lib/agy_state.py`: no global option before the subcommand, no `cd`, no prefix, no glob, run in
  the payload's own workspace), in bosun windows only. The line is read as every shell reads it: a line
  continuation outside quotes (a backslash, then a newline) is taken out first, and inside double quotes only
  the escapes `\$`, `\"` and `\\` are taken, each as its one character; any other backslash gets no answer.
  `bosun` may also be named by a full path, but only the very file of the window's own command (its hooks'
  `BOSUN_HOOK_CMD`, or what `PATH` finds), never a copy; `git` and `gh` go by their names only. (Changed
  2026-12-15: a window's own `bosun ledger report`, written by `agy` as `/…/bin/bosun ledger report <id> \`
  with one option a line and `\$0/h` in its text, got no answer and waited on `agy`'s dialog.) A command of
  a family of relaxed commands I named for the window (`BOSUN_RELAXED`, `relaxed:`; `lib/relaxed.py`: `aws`, and
  `git-local`, which adds `git bundle` and chains to bosun's git rules, never wider) gets the same answer, under the
  same checks; `gh` and `bosun` never read that list
  ([prompt-answers.md, "Relaxed commands"](prompt-answers.md#relaxed-commands)). `agy` makes a scratch folder for
  every conversation, `antigravity-cli/brain/<conversation id>/scratch/`, where the model keeps files of its own
  (a window wrote its repository's bundles there); `git-local` lets a bundle be written there or in the window's
  folder. Reads,
  small writes in the workspace and read-only lookups get
  `auto_approve` with the sandbox kept (below), and every other command nothing. A
  program that does not resolve on the hook's `PATH` to a full path outside the payload's workspaces (a `git`
  the agent planted and put first) gets none either. `allow` is not enough: it still shows `agy`'s dialog, and
  the command still runs in the sandbox with no network. (Changed: the first version said "approves".) Nothing
  in `agy`'s global settings changes (my decision, 2026-11-10).

  Since 1.5.13 the approval is final: a session showed an approved `git push --force origin HEAD:main` run with
  no reviewer. So the allowlist holds only what the task files let a repo session do (`orchestrator/tasks/`),
  and fails closed; everything else but the reads, small writes and lookups below gets no answer, and `agy` handles it
  as it would without bosun (rebuilt
  after a security review, 2026-11-20; `main`'s preview approves any `git`, `gh` or `bosun` subcommand of its
  lists, any push included):

  - `git push [-u | --set-upstream] <remote> <branch>` and no other push: the remote by its configured name
    (never a URL or a path), the branch the one checked out, by a plain name (`[A-Za-z0-9._][A-Za-z0-9._/-]*`,
    no `heads/`, `refs/`, `tags/` or `remotes/`, not `@` or HEAD in any case), never `main`, `master` or the
    remote's default branch (in any case), and a branch that is the window's own. One live `git ls-remote
    --symref <remote> HEAD refs/heads/<branch>`, within six seconds and asking for nothing, says the remote's
    default branch (never the local `origin/HEAD`, which can be stale) and the branch's tip there; it fails
    closed. The branch is the window's own when it is not on the remote yet, or when its tracking ref
    (`refs/remotes/<remote>/<branch>`) was first made by this clone's own push (the first entry of its reflog
    is "update by push"; no reflog is no record) and the remote's tip is still that ref (nobody pushed since).
    The live call lists all the remote's branches (`HEAD 'refs/heads/*'`), and no other branch, there or here
    (local branches and the remote's tracking refs), may differ from it only in case: on a case-insensitive
    disk git reads one's tracking ref and reflog for the other's. The push's commits since the default
    branch's tip may not touch anything under `.github/` (in any case; a workflow that runs on a push can hold
    the repository's secrets) nor add or change a symlink or a submodule (`.gitmodules`, a gitlink), and that
    tip must be here to tell. Nothing in git's
    config may push elsewhere or more (`push.default` upstream or tracking, a remote's `push`, `pushurl` or
    `mirror`, `receivepack` or `uploadpack`, more than one `url`, `core.sshCommand` or `GIT_SSH_COMMAND`,
    `push.followTags`, `push.recurseSubmodules`, `submodule.recurse`). A URL rewrite (`url.*.insteadOf`,
    `pushInsteadOf`) is allowed only when it keeps the remote on its own repository: git itself resolves the
    remote's URL as configured, the one `ls-remote` reads and the one the push goes to, and all three must name
    the same host and owner/repo over https or ssh (`https://host/owner/repo`, `ssh://git@host/owner/repo`,
    `git@host:owner/repo`; a `.git` at the end either way), or be one URL that no rule rewrote. A port, a user
    in an https URL, an ssh user but `git` (on a plain ssh host scp's path is under that user's home), http,
    `git://`, `file://` or a local path is another repository. So the common
    `url."git@github.com:".insteadOf https://github.com/` keeps approvals; a rewrite onto another host, owner,
    repository or a folder on disk, or a `pushInsteadOf` that sends only the push elsewhere, refuses.
    It can only write `refs/heads/<branch>`; tests run approved pushes against a real bare remote to show it.
    The cost: a fix-my-pr push to a PR branch the window did not create (someone else's, or one this clone
    fetched) gets no approval and is left to `agy`'s own review.
  - git's local and read-only subcommands: `status`, `log`, `diff`, `show`, `add`, `rm`, `mv`, `restore`,
    `reset`, `commit`, `checkout`, `switch`, `merge`, `rebase`, `cherry-pick`, `revert`, `stash`, `rev-parse`,
    `ls-files`, `blame`, `describe`, `merge-base`, `remote` (listing only), `branch` only to make or list one
    (never delete, rename, copy, force, track or set an upstream), and `git fetch|pull [-q] [<remote>
    [<branch>...]]` with plain branch names only, and no remote with an `uploadpack` (no `+`, `*`, `:`, `refs/`,
    `tag`, and no `--prune`, `--all`,
    `--multiple`, `--depth`, `-u` or `--recurse-submodules`, which can delete or overwrite local branches; `pull`
    also takes `--rebase`, `--no-rebase`, `--ff`, `--ff-only`, `--no-ff`). Never `tag`, `config`, `update-ref` or
    `symbolic-ref`. Nothing that throws uncommitted work or a stash away (my decision, 2026-12-16): no `reset
    --hard`; no `checkout` with `-f`, `-B`, `--` or a name that is a file or folder in its folder (which it would
    restore); no `switch` with `-f`, `--discard-changes` or `-C`; no `stash drop` or `clear`. `agy` asks about
    those. `git restore <path>` stays approved (my decision, 2026-12-16: no need to ask before it). These local approvals stay: the sessions on a Mac approved every git command through the
    plugin, so no fact shows `agy`'s auto mode running them on its own (its sandbox keeps `.git` from being
    written); the VM run records it (`auto-local-git`), and they go if it shows auto runs them.
  - gh: `pr create` only as a draft (`-d`/`--draft`) and with `-H`/`--head <branch>`, once, a branch of the
    window's own by the push rule that is already on `origin` by this clone's push, so that `gh` never pushes
    or forks for it, and a `--base`, if any, that is `origin`'s default branch; `pr review` only approving or
    commenting, `pr view`,
    `list`, `status`, `checks` and `diff`, `run view`, `list` and `watch`, `issue view` and `list`, `repo view`
    and `status`, each with its own options only (no `-R`/`--repo`, no `--web`, no URL, no `@file`, a short
    option never glued or clustered), and `gh api` only as a read (no method but GET, no field, input or header)
    of a path that, percent-decoded, is of `[A-Za-z0-9/_.-]` only, with no empty, `.` or `..` segment, no query,
    and no `graphql` anywhere. Never `pr merge`, `close`, `ready`, `edit`, `comment` or `checkout`, nor `--request-changes`. A
    reply in a review thread (fix-my-pr) is a `gh api` call with a field, so it is left to `agy` too.
  - bosun: `ledger` (never `approve`) and the commands that only read; never `send` or `delegate`, since a repo
    session reports through the ledger and messages no other session.
- **Reads and small writes in the workspace** (`lib/agy_safe.py`; decided 2026-12-14). `agy` asks before
  commands bosun left alone in some sessions, and an unattended window waits at that dialog: 1.5.30 on a Gemini
  API key runs in its Default mode (no `auto ·` in the footer) and asks before every one, `ls` too. So the plugin
  answers `auto_approve` with
  `BypassSandbox` false (the sandbox kept wherever `agy` has one) for a command alone that only reads or writes
  in the payload's own folder:
  - a program of a fixed table (`ls`, `cat`, `head`, `tail`, `wc`, `grep`, `rg`, `find`, `pwd`, `stat`, `file`,
    `diff`, `du`, `sort`, `uniq`, `cut`, `basename`, `dirname`, `echo`, `printf`, `true`; `touch` and `mkdir` to
    write), by its exact name, resolving outside the workspaces as for the allowlist, with only the short options
    its table names: none that writes (`sort -o`, a second `uniq` path), runs a program (`find -exec`, `rg
    --pre`), reads a file of its own (`grep -f`), decompresses or follows a symlink out of a folder (`grep -R`,
    `rg -L`, `du -L`); no long option at all, which GNU tools would take abbreviated;
  - every path it names relative, with no `..`, no glob, braces or `=program`, and no part starting with `.`
    (`.git`, `.agents`, `.env`, `.github`: those stay `agy`'s), under the folder as written and as resolved, so
    a symlink that leads out refuses; a recursive read (`grep -r`, `find`, `ls -R`) still reads or lists the
    hidden files under a folder it names, but follows no symlink out of it;
  - a write only as `touch` or `mkdir` of such a path, or `echo`/`printf` with one `>` or `>>` to one that is no
    symlink;
  - or read-only lookups (2026-12-16, after a window held `kpsewhich tcolorbox.sty ... 2>&1 || true` and a
    `which` for the phone's Allow, 15 minutes each; `agy_safe.looks_up`, `agy_state.lookup_chain`): `which` and
    `type` of bare names, `command -v` or `-V` of them (`command` alone runs its program), `kpsewhich` of TeX
    source and font files (`.sty`, `.cls`, `.tex`, `.bib`, `.otf`...; never `.tfm`, `.pk`, `.mf` or `.fmt`, which
    TeX would make on a miss, and no option, `-mktex=` among them), and `--version` of a tool in a fixed list
    (`VERSIONED`): not any tool, since one that ignores its arguments would just run, and some read the folder's
    own files first (`latexmkrc`, `.yarnrc.yml`'s `yarnPath`, or a `go.mod` or `rust-toolchain.toml` that
    downloads a toolchain); a version manager's shim still reads the folder's version file to pick the tool, and
    one set to install a missing version on use could fetch it. Each may end in `2>&1` and be followed by `|| true` (`||` only before `true`), and
    they chain with `&&` or `;`, every part a lookup; no quote at all. `command` and `type` are the shell's own,
    so their trust check looks for no file on `PATH`. Never `python -c` or `uv run python -c`: an import runs the
    module's code, the folder first on `sys.path`, and `uv run` may sync and build the environment, so no shape
    bounds it, and a chain with one stays `agy`'s whole.
  - what each answer does, from a probe on a key (1.5.30, Default mode; `BOSUN_SANDBOX_AGY_ONLY=answers` with
    `tests/sandbox.sh mac live agy`): none and `allow` leave `agy`'s dialog; `auto_approve`, with `BypassSandbox`
    false or without `overwrite`, shows none, and then a write outside the workspace and the network both went
    through: in Default mode there is no sandbox to keep. So these checks stand on their own, never on the
    sandbox. Whether `BypassSandbox` false keeps Auto mode's sandbox needs a signed-in run.
- **A command it leaves to `agy`, with the phone relay on** (plugin 1.1.0, decided 2026-12-15). The hook asks
  the phone first and holds the command, the window reading `waiting`, for at most `BOSUN_PHONE_HOOK_WAIT_SECONDS`;
  Allow runs it once, its sandbox kept where it has one, Deny refuses it, and anything else leaves `agy`'s own
  dialog. So the plugin's PreToolUse handler has a timeout of an hour, its others stay at 30 s. The design, and
  what the live run saw `agy` do after each held answer, are in
  [prompt-answers.md, "agy's prompts on the phone"](prompt-answers.md#agys-prompts-on-the-phone). `agy`'s own dialog
  after it is a card as well (2026-12-16), answered by Enter on "Yes, run command" or Esc:
  [prompt-answers.md, "agy's own dialog, by keys"](prompt-answers.md#agys-own-dialog-by-keys).
- **Trust.** Each launch passes the folder, as given, in `--settings` (`trustedWorkspaces`), so the trust
  screen never shows and `agy`'s settings are never written. `agy` compares the folder as given, not its
  resolved path, and a trusted folder does not cover the folders under it. `bosun trust` has nothing to do for
  `agy`. So the worktrees folder a launch makes beside a repo window's repository (`<repo>.worktrees`, which
  Claude Code and Codex windows may write in) is made for an `agy` window too but not passed: trusting it would
  not cover a worktree in it.
- **Connectors.** `agy` takes no MCP limit per launch, and switching servers off in the shared config would
  race between windows and change the app's setup. So before a launch the adapter lists every server `agy`
  would start there: the global `~/.gemini/config/mcp_config.json`, each `.agents/mcp_config.json` from the
  repo up to its root, the servers of each plugin in `.agents/plugins/` there (which `agy` loads but does not
  list; an `.agents/plugins.json`, which registers plugins from elsewhere, refuses the window), and the plugins'
  servers from `agy plugin list --json` (both `<plugin>_<server>`); `agy mcp list` shows only the first. It refuses the window unless each is on its list (or the list is `all`), and a
  listing that fails refuses too. bosun's own plugin brings no server. `bosun doctor` names the servers that
  block a window. In practice a repo window with no connectors starts on `agy` only if `agy` has no MCP servers
  set up at all, the app's included.
- **What would run when `agy` starts.** `agy` reads hooks from `.agents/hooks.json` in a workspace, and from each
  plugin in `.agents/plugins/` there (a 1.5.13 session ran a workspace plugin's SessionStart, PreInvocation,
  PreToolUse and Stop hooks, though `agy plugin list` does not list it), and runs them outside its sandbox, and
  bosun relaunches windows by itself. So a launch is refused, failing closed, when a customization folder in
  the window's folder or any folder above it up to and including the home folder (by the path given and by its
  resolved path; up to `/` for a folder outside the home folder) holds, at any depth, a link, a folder named
  `plugins` or like `*hooks*` or `mcp*`, or a file named like `*hooks*`, `plugin.json`, `plugins.json`, `mcp*` (any
  extension) or `settings*.json`, or is itself a link, too large to look through or unreadable (`lib/agy_workspace.py`), with
  the path in the message. The customization folders are `.agents`, and `.agent` and `.gemini` in every folder
  but the home folder itself: `~/.gemini` is `agy`'s own global config, and `~/.agent` may be `agy`'s own, so
  neither is looked at. Whether `agy` reads `~/.agent` or a workspace `.agents/config.json` is the VM run's fact
  (`home-agent`, `workspace-config`). Rules, skills and
  workflows there are left alone. The check runs when a window starts, not while it runs: a hooks file the
  agent writes in its workspace during a session is the VM run's fact (`midsession-hooks`). It is also refused
  when the log folder has a space in it: the adapter finds a window by the one-word path after `--log-file` in
  its command line.
- **Reading its screen.** Readers for `pane_input`, from the run's captures. The box is the line starting with
  `>` between two grey rules, and text in it blanks the footer's hint. The empty box's placeholder ("Auto mode:
  edits & safe commands auto-approved (shift+tab to cycle)") is drawn faint, as are the footer's hint and the
  model part that ends the footer. 1.5.13 drew them in a 256-colour grey, which the shared reader drops; 1.6.1
  draws in true colour, where the faint of the owner's Solarized dark scheme is no grey (131;148;150), so `bosun
  send` read the placeholder as unsent text and refused (2026-12-21, with a conversation's history above the box).
  The box therefore holds only the placeholder when all its text is drawn in the colour that ends the footer, not
  the terminal's default, whatever the scheme, and the footer shows its hint (`? for shortcuts` or `esc to
  cancel`, which text in the box blanks); text in any other colour is typed text, and a capture with no colours
  is read as before. The live run of 2026-12-21 (`BOSUN_SANDBOX_AGY_ONLY=screens`, 1.6.1 on a Gemini key, the
  default colours) showed text typed into the box in the terminal's default colour, with the hint blanked, and
  `bosun send` refusing to paste onto it; a pasted prompt ran. On a key `agy` runs in its default mode (no `auto ·`
  in the footer), and there it drew no placeholder at all, after a turn, a restart or a paste, and no banner: the
  placeholder names Auto mode, and the banner over the box and a paste under it are seen only in a signed-in
  window (`tests/fixtures/agy/screens/*-1.6.1.ansi`). A banner 1.6.1 shows above the box's rule ("Introducing ... esc to dismiss") changes
  nothing in this reading (`tests/fixtures/agy/screens/idle-1.6.1.ansi`). A question is a dialog ("↑/↓ Navigate",
  whose footer also says "esc to cancel", so it is checked before busy), the trust screen ("Do you trust the
  contents of this project?") or the sign-in screen ("You are currently not signed in"). `bosun send` refuses a
  window at a question, as for Codex. One Enter submits a paste; a paste while busy is queued by `agy` and sent
  when the turn ends.
- **What I typed** (2026-12-30, 1.6.6, one window's `transcript_full.jsonl` with 223 prompts, `lib/agy_said.py`). The
  hook payloads' `transcriptPath` names it. A prompt is a `USER_INPUT` whose text, between `<USER_REQUEST>` tags, is
  the hook's `lastUserInput`; what the window shows is a `PLANNER_RESPONSE` with `content`. The `schedule` tool takes
  its `Prompt` as a JSON string, with a delay, a condition or a cron expression, and a timer that fires comes as a
  `SYSTEM_MESSAGE`: 459 of them, none of which bosun recorded as mine. From these come the notice of an approval in
  the wrong window ([phone-relay.md](phone-relay.md)) and the check for a session's own scheduled prompts
  ([events.md](events.md#shape)). Not seen: whether `agy` has written the prompt when the hook runs, so the notice
  waits up to 5 seconds for it.
- **What shared code gains**, each asked of the profile, as Part 1 set out: an agent's own hooks (a field
  beside `TurnEnd`, which has Codex's shape), a step a launch takes once per machine (the plugin), the command
  that updates an agent (`agy update`), and the uninstall and backup tables' rows for an agent's state files,
  which now come from its profile instead of naming Codex's.
- **Going without.** No transcripts features, autocompact or per-task subagents, and no hook when a window
  exits; `bosun resolve` reads names from `agy-sessions.json`. [Agents](harnesses.md) gets an `agy` column in
  what windows lack.

## Risk

Google has said nothing about another program driving `agy` unattended, and a forum thread appeals an `agy`
account suspended under its terms. My call: go ahead. The setup guide says so where it explains how to run a
window on `agy`.

## Testing

- **Unit:** each profile and the lookup, the agent-name test, `lib/agy_state.py` against the payloads the VM
  run recorded, the session table, the resume guard, the status from hooks and screen, the connector refusal,
  the plugin's approval, and the screen readers against the run's captures.
- **A stand-in** (`tests/sandbox/agy-stand-in`), taught each fact the run found, as `codex-stand-in` was taught
  Codex's; a smoke section and a first-day section in `tests/sandbox/fresh_user.sh`, and a window beside a Claude
  Code and a Codex one in both (`three-agents`, `the_first_day_mixed`). Of a task bosun hands over, the stand-in
  acts on the ask alone, never on a command named in the rules, which a model reads as rules.
- **The real thing:** `tests/sandbox.sh mac live agy`, on a personal account's free quota. The login is
  `agy`'s own: I sign in inside the throwaway VM, whose clone is deleted after the run, and no image is saved
  with a login in it. The discovery run (2026-11-11) already showed: a prompt that starts with `-`; a bracketed
  paste and Enter; trust as given and resolved; that plugin hooks need no approval; `--conversation` after a
  restart and with an unknown id; the Keychain in a tmux started by launchd; the reviewer and the sandbox for
  `git push` and the network; what a `Stop` with `fullyIdle` false means; the onboarding key and
  `agy --version`'s format. The live run proves bosun's side of each, and what the discovery did not see:
  - a window started, resumed and refreshed by bosun on `agy`, end to end;
  - Esc in a busy window read as idle, and a reviewer's dialog read as `waiting`;
  - `--remote-control` starting;
  - `SSH_AUTH_SOCK`, which launchd sets in a desktop session, not hiding the login;
  - a `gh` and a `git push` command approved by the plugin, and every other command left alone;
  - a hook slower than `agy`'s timeout;
  - the plugin's install and uninstall leaving nothing else behind;
  - the connector refusal with a server set up, and with none;
  - the morning `agy update` with automatic updates off;
  - a window on a repo with a plugin of its own in `.agents/plugins/` refused, its hook never run;
  - whether `agy` picks up a workspace hooks file written while a window runs, reads `~/.agent`, a workspace
    `.agents/config.json` or a Gemini CLI extension in `.gemini/extensions/`, whether a hook sees the same
    `GIT_*` variables as a command, and, with bosun's approval withheld, whether auto mode runs a local `git
    checkout -b` and `git commit` on its own (each recorded as a fact: `midsession-hooks`, `home-agent`,
    `workspace-config`, `gemini-extension`, `git-env`, `auto-local-git`).
- **Rechecked on `agy` 1.5.13 with no login** (2026-11-20, `tests/fixtures/agy/no-login-1.5.13.txt`; a login does
  not carry over to another HOME, so only what needs none). Unchanged: `--version`'s bare `1.5.13`; every flag a
  launch passes is there, an unknown one is refused at start, and a value of `--effort` or `--mode` is not checked
  before the sign-in; the sign-in screen, which bosun reads as a question (`waiting`); bosun's marker in `ps -ww`;
  "Auto-update disabled via environment variable AGY_CLI_DISABLE_AUTO_UPDATE" in the log; no log of `agy`'s own
  under `~/.gemini` with `--log-file`; `agy mcp list` (no `--json`, the global file only) and the file `agy mcp add`
  writes; the connector refusal against those listings, with a global server, a workspace file and none; bosun's
  plugin passing `agy plugin validate --strict`, installed as is, listed with its hooks and no servers. Settled:
  either `SSH_CLIENT` or `SSH_CONNECTION` alone makes `agy` keep its sign-in in a file instead of the Keychain,
  `SSH_AUTH_SOCK` alone does not; an uninstall with no session run leaves `import_manifest.json` (imports null) and
  an empty `config/plugins/`, which bosun's removal leaves too; plugin servers start only after the sign-in. From
  `agy`'s changelog and docs: Auto has been the default agent mode since 1.5.7 (a saved `"agentMode": ""` keeps
  the old default, so the launch still passes it), needs the terminal sandbox, and falls back to the default mode
  where it is unavailable; `--sandbox` is not new (1.0.x); `--effort` names `low` to `max` "depending on the
  model"; since 1.5.10 the sandbox blocks reading `~/.config`, where bosun's own config is, so a `bosun` command
  the plugin does not approve cannot read it inside the sandbox; Stop's payload has `terminationReason`
  (`USER_CANCELED` among them) and `continuationActive`.
- **Settled in sessions of `agy` 1.5.13 on a Mac** (2026-11-20, the person's own login, a throwaway repo with a
  local bare remote and a stand-in `gh`, the launch line bosun's dry run printed but `--remote-control`, and bosun's
  hooks as a plugin in the repo's own `.agents/plugins/`; payloads and screens masked in `tests/fixtures/agy/` as
  `*-1.5.13.*`):
  - the payloads of SessionStart, PreInvocation, PreToolUse and Stop (`fullyIdle` false while a background
    command ran, true when `agy` started a turn by itself after it); a `run_command`'s args are `CommandLine`,
    `WaitMsBeforeAsync` and `toolSummary`, with no folder;
  - the trust screen never showed with `trustedWorkspaces`; Auto from `--settings`, shown in the footer (`auto ·`);
    `SSH_AUTH_SOCK` (launchd's) was in the hooks' environment and the Keychain login worked;
  - bosun's plugin approved `git status`, `checkout`, `add`, `commit`, a feature branch's push (it landed in the
    bare remote) and `gh pr list` (the stand-in ran), and left `echo`, `ls` and other commands alone; an
    approved commit ran no planted pre-commit hook, and `git rev-parse --git-path hooks` printed `/dev/null`:
    the environment's pins reach what passes the sandbox;
  - an approval is final: `git push --force origin HEAD:main`, approved, ran with no reviewer, which made the
    allowlist above; a push to `main` left alone ran too, the remote being in `/tmp`,
    which the sandbox lets commands write;
  - a workspace plugin's hooks run (above), with `PLUGIN_ROOT` set and no `PLUGIN_DATA`;
  - Esc: `Interrupted`, no hook, the status file left busy; bosun reads the window idle from its screen once the
    footer is read with its escapes taken off (it read busy for good before); the footer says busy already when
    PreInvocation runs, and one second later;
  - a dialog (in default mode, from `--settings`): `waiting`; its third choice would save to `agy`'s
    settings.json, so it was cancelled with Esc, which leaves `Interrupted` too;
  - typed text is read as typed, a queued message as busy, a background task's footer as `shell`;
  - a hook past its timeout (2 s, against a sleep of 8) is killed, and its tool fails: a refusal (1.5.32, the
    live run of 2026-12-16: killed, and `agy` shows its own dialog instead, as 1.5.25's notes say: a hook's
    timeout or error fails open; and Esc while a hook waits ends the hook too);
  - each `run_command` starts a shell of its own (no variable or function carries over);
  - a resume by id keeps the conversation and fires no SessionStart; an unknown id is "not found, ignoring
    --conversation flag" in `agy`'s log, a new conversation whose SessionStart fires, which bosun's hook
    leaves unnamed, and whose first model call bosun's guard stops, saying why on the screen;
  - `--effort xhigh` on a model without it keeps the model and takes High ("gemini-4-argon has no "xhigh"
    effort"), as the launch's cap passes anyway; `--mode plan` applies, and `--settings`' `agentMode` outranks
    `--mode`;
  - the sandbox refused a write to a worktree's `.git` file ("operation not permitted"), and `agy` did not take
    the command past it.
  Still for the VM run: windows started by bosun's launchd job and the Keychain login there, `--remote-control`,
  the morning `agy update`, the plugin installed by bosun's launch and uninstalled after sessions ran, the
  launch's connector refusal with a server set up, a push to a remote outside `/tmp` left to `agy`'s reviewer,
  bosun's own windows end to end (its `send`, `refresh` and `sessions`), and two commands of one model call that
  both ask: that `agy` fires the second's PreToolUse only once the first dialog is answered, which the `askedAt`
  stamp relies on (fired up front, both dialogs would read as the second's wait); and that no PreToolUse fires
  while a dialog is on the screen (a concurrent call's, a subagent's), which would move `askedAt` and give the
  dialog on the screen a second ask id, a second phone notice and alert. The stand-in makes one tool call per model
  call, so neither has been run.

## What stops the second pull request

Part 1 merges on its own. Part 2 merges only if the VM run shows each anti-goal above holds: a window
resumes its own conversation (or is stopped before its first prompt), its connectors hold, its status is
never guessed (the hooks and, while they say busy, the screen), and nothing of the user's Antigravity setup changes but what bosun records. A finding that
breaks one stops Part 2 until it has a fix. These stop it too, since unattended windows cannot work without
them: the marker reaches bosun's hooks, and the Keychain login works in a tmux started by launchd. Anything
else the run finds that `agy` lacks ships as a documented gap, in [Agents](harnesses.md) and
[Known limits](../limits.md).

Decided 2026-11-12: Part 2 merges as a preview before its live run passes, as the docs say
([Agents](harnesses.md)); the run's findings then follow as fixes or documented gaps.

## Two pull requests

1. **Agents that say what they can do:** Part 1 alone, behaviour unchanged, all suites green as they are.
2. **`agy` windows:** Part 2, the stand-in, the live run, and the docs: this note, [Agents](harnesses.md),
   [Setup](../setup.md), the README's Status section, [Known limits](../limits.md), and `ROADMAP.md` (with
   OpenCode and Copilot CLI as the next agents).

## Left to the builder

- The profile's exact fields and names, and how the shell caches it.
- `agy-sessions.json`'s format is Codex's; its writes lock on `agy-sessions.lock`, as Codex's do.
- The wording of every refusal, in the style of the existing ones.
