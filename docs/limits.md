# Known limits

What bosun does not do yet, and what it depends on that could change under it. Read it to decide whether bosun fits
your setup, or when something behaves unexpectedly. Planned work and open questions are in the
[roadmap](../ROADMAP.md).

## Your Mac

- **macOS only, one engineer, one Mac** for now. Linux is next.
- **The Mac must stay logged in** (asleep is fine; logged out is not), and a laptop needs its power adapter and the
  lid open, or an external display, when the wake comes and through your hours. See
  [A typical setup](setup.md#a-typical-setup).
- **Whether Remote Control reconnects after a long sleep** without a restart is not verified. Windows that `refresh`
  restarts get a fresh connection.

## The agents

- **Claude Code's internals.** bosun relies on parts of Claude Code that are not a public API, all read and written in
  `lib/claude_state.py`: the transcripts in `~/.claude/projects/` (whether a recorded conversation is still there, and
  its `custom-title` entries, read only once to keep a window an older bosun started), the SessionStart hook's
  `session_id` and `source` (following a conversation across `/clear`), `~/.claude/sessions/<pid>.json` (`status`,
  `version`, `statusUpdatedAt`), folder trust in `~/.claude.json`, and the error fields of failed requests and `claude
  auth status --json` (login detection). bosun asks for Claude Code 2.1.283 or newer; the prompts and screens it reads
  are recorded from 2.1.332 and 2.1.337 (`tests/fixtures/claude/prompts/`), and the live VM run installs the newest
  Claude Code each time. If a Claude Code update changes these, `tests/smoke.sh` still passes (it uses fixtures), so check with `bosun refresh --dry-run` and `bosun doctor` after major updates, and with
  `tests/sandbox.sh mac live claude` if you can.
- **Codex's internals,** likewise, all in `lib/codex_state.py`: the session files in `~/.codex/sessions/`,
  `[projects]` in `~/.codex/config.toml`, the JSON of its `notify=` program and the screens `lib/pane_input.py`
  reads. Verified on Codex 0.166.0 and 0.174.0. After a Codex update, check with `bosun doctor`, and with
  `tests/sandbox.sh mac live codex` if you can.
- **Codex and Antigravity windows** do not have everything a Claude Code window has, and the orchestrator needs
  Claude Code: see [the list](design/harnesses.md#what-windows-do-not-have-yet).
- **Antigravity (`agy`) windows are a preview.** They are tested against a stand-in, in the smoke and Docker suites,
  but the live run on the real `agy` (`tests/sandbox.sh mac live agy`, which needs a person to sign in inside the
  throwaway VM) has not passed yet. They rely on `agy` internals that are not a public API, all in
  `lib/agy_state.py`: its hooks' JSON, its conversation files and `agy-sessions.json`'s source, the Keychain item of
  its login, `~/.gemini/config/` and its screens. Verified on `agy` 1.5.5 (the VM), and its sessions on 1.5.13.
  Google has said nothing about another program driving `agy` unattended, and an `agy` account has been reported
  suspended under its terms.
- **What an `agy` window cannot do.** It runs repo git hooks nowhere: an approved commit would otherwise run the
  repo's own hook code outside `agy`'s sandbox, so checks that a pre-commit hook makes run in CI only. Its login
  reaches only a desktop session, never ssh. A window starts only if `agy` has no MCP server its connectors list
  does not name, the Antigravity app's included. It does not start when its folder, or one above it, holds hooks,
  plugins or MCP settings that `agy` would run outside its sandbox ([the files it looks
  for](configuration.md#running-repo-sessions-on-antigravity-a-preview)), nor with a log folder (`BOSUN_LOG_DIR`)
  that has a space in its path. That is checked when a window starts, not while it runs. bosun's plugin lets past
  `agy`'s sandbox only an allowlist of exact `git`, `gh` and `bosun` command shapes, what the task files let a repo
  session do, since `agy` 1.5.13 takes such an approval as final (its own reviewer no longer looks), each as one
  command alone, never in a chain (but for `git-local`'s, a family of relaxed commands you name for a window): a
  push only of the branch checked out, and only of a branch that is the window's
  own (not on the remote yet, or there by this clone's push with nobody's since, which bosun asks the remote live),
  never the default branch, never one that another branch matches in another case, never one whose commits touch
  `.github/` or a symlink, and never when your git config could send the push elsewhere than bosun checked (more
  than one URL, a pushurl, an ssh command, or a `url.*.insteadOf` or `pushInsteadOf` that moves the remote off its
  own host and owner/repo; one that only swaps https and ssh, such as `url."git@github.com:".insteadOf
  https://github.com/`, is fine, over ssh as the forges' user `git` or none), so such a config leaves every push to
  `agy`; a fetch or pull only of branches by name; nothing that throws uncommitted work or a stash away (`reset
  --hard`, a forced `checkout` or `switch`, a `checkout` of a path, `stash drop` or `clear`); a PR only as a draft, from a branch of its own already pushed; a
  review that approves or comments; reads. It also approves, keeping `agy`'s sandbox where it has one, a command alone
  that only reads or writes in the window's folder (a fixed table of programs and their options; no path out of the
  folder, through a symlink either, and none naming a hidden one such as `.git`, though a `grep -r`, `find` or `ls -R`
  of a folder reads or lists the hidden files under it). On a Gemini API key `agy` runs in its Default mode, with no
  sandbox, so those approvals rest on bosun's checks alone. Anything else is left to `agy`, so a push to a PR branch the
  window did not create (a fix-my-pr on someone else's branch) waits for `agy`'s own review. Known limits of those
  approvals:
  - A git config include (`include.path`, `includeIf`) that points at a file in the work tree lets the agent
    change the config an approved git command runs with, since it can write that file in its sandbox (the
    launch's own git settings outrank it only for the keys they set).
  - `bosun ledger` commands other than `approve` are approved, so a window can write the ledger's state (a reply
    recorded, an item moved), which an outward action still cannot use without your words in the orchestrator.
  - A push runs CI: the repository's existing workflows that run on a push run the pushed branch's own scripts
    (`make test`, `npm test`, an action in the repo), with whatever secrets and token they get. bosun refuses a
    push that changes `.github/`, but not one that changes what those workflows call. That is so for any push,
    by a person too.
  - "The window's own" branch means one this clone pushed first: a worktree, another window on the same clone,
    or you, pushing from it, count as the same clone, and a fetch after a colleague's push to that branch makes
    it count as its own again.
  - A push of a branch that adds or repoints a submodule (`.gitmodules`, a gitlink) is refused, but CI that checks
    out submodules still runs whatever the default branch's submodules name.
  - Workspace files `agy` may read that the launch's check does not name: `.agents/config.json`,
    `.agents/commands/`, `~/.agent/`, and a Gemini CLI extension in `.gemini/extensions/`. Whether `agy` reads
    them is still to be recorded by the live VM run; until then a hook or server declared there would run.
  - `agy` runs a command that takes longer than its wait in the background, so an approved command still running
    (a slow `git pull`) can change the branch between a later push's approval and the push. The one-command rule
    stops chains in one line, not overlaps between commands.

## Starting work

- **Opening a window for a task needs your approval.** `bosun send --new` and `--start` (and `bosun delegate` with
  them) each start an agent's session, so the orchestrator proposes them rather than running them itself, even for
  work you told it to do.
- **A session you have open in your own terminal** cannot be started in tmux at the same time: `--start` then fails
  with "already running", and the orchestrator tells you rather than opening another window.

## Logins and credentials

- **An expired AWS Identity Center session needs your browser.** `ensure_aws_sso` then runs `aws sso login`, which
  opens the browser, and posts a macOS notification. It logs in once per `[sso-session]` (`aws sso login
  --sso-session <name>`), which covers every profile of that session; the session's other profiles only check their
  credentials, and if the login failed they fail at once instead of opening the browser again. If the browser is
  still signed in to the AWS access portal, the login can complete on its own (on the first real run it finished in
  20 seconds with nobody at the Mac). Otherwise it needs a click: a login still waiting after
  `BOSUN_AWS_SSO_ALERT_AFTER` seconds (60) alerts you (`bosun alert`: a notification and, with
  `BOSUN_ALERT_SLACK_USER`, a Slack DM) with the time it gives up, so you can approve it at the Mac. The step times
  out after `BOSUN_LOGIN_TIMEOUT` seconds, its failure names the command to run later, and the rest of the morning
  run goes on. The windows do not wait for it: the morning starts them as soon as the login starts waiting (a
  notification says what still waits), and only the setup steps after it wait. The login's authorization address is
  masked in the log.
- **Static AWS credential variables** (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`), for example
  from a local cloud emulator or test credentials, override SSO profiles: tools and SDKs that read the default
  credentials then fail as if the SSO session had expired, while `aws --profile X` still works. tmux windows inherit
  the environment of whatever started the tmux server, which is why bosun runs on its own server
  (`BOSUN_TMUX_SOCKET`, default `bosun`). `bosun doctor` warns when the session's tmux environment has them, and
  delegated tasks include the workaround.

## Cost

- A morning chores rehearsal took about 4.5 minutes and $1.60 (30 turns). Check-ins only process what is new since
  the last run. `bosun chores --dry-run` prints the cost of a run.

## Updating

- **Going back is one step only.** A failed update puts everything back by itself. Later, `bosun update --back`
  goes back to the version the last update came from, never further, and never past a `kg forget`, which deletes the
  backups it may need ([Going back](updating.md#going-back)).
- It updates only to the newest release, or on the `main` channel (or a branch `bosun update --branch` names) to the
  head of the branch the install follows.
- Its unit and smoke tests run on stand-ins (fake windows and launchd); the real runs are in the macOS VM
  (`tests/sandbox.sh mac work` and `live`: a working day updated mid-afternoon, the freeze on a year of data, the
  real Claude Code and Codex answering its prompts).
