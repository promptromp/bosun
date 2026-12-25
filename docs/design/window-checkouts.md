# Repo windows on the current default branch

Status: built (2026-12-20). Guide: [configuration](../configuration.md#checkouts-a-repo-window-starts-on-the-current-default-branch).

## Why

A repo window reads its repository's instructions from the folder it starts in, once, when it starts: `CLAUDE.md`
(or `AGENTS.md`), and on Claude Code the project settings in `.claude/settings.json`, whose hooks are snapshotted
at the session's start. A window's worktrees are made from `origin/main`, so the code a window writes is current;
its own checkout is not. The bosun window's checkout sat on `main` a week and 61 commits behind `origin/main`, so
the window never had the edit hook that checks the line limit, merged in between, and broke the limit again.

## What it does

- **At launch** (`update_checkout` in `libexec/bosun-launch`, before the agent starts and before the worktrees
  folder is made): `lib/window_checkout.py update` fetches the checkout's default branch from `origin` and merges
  it with `--ff-only`. It says what it did in the launch log; the window starts whatever happens.
- **In `bosun doctor`** (`check_window_checkouts`, its "Checkouts" heading): for each repo window whose checkout
  is on its default branch, `ok` when it is current with the remote ref and a warning when it is behind, with
  `git -C <dir> pull --ff-only` and a restart of the window. Doctor never fetches: "behind" is as of the last
  fetch, whose date the line gives.

The default branch is the one `refs/remotes/origin/HEAD` names, else `origin/main` or `origin/master`. A checkout
with no such ref, or no git checkout, has nothing said of it.

## What it never touches

- A checkout on another branch, or detached: that is the window's own work.
- A checkout with changes in tracked files: a fast-forward would carry them along or refuse; it is left as it is,
  and the log says so. Untracked files are no change (a fast-forward keeps them, and refuses where one would be
  overwritten).
- The folder bosun itself runs from (`BOSUN_ROOT`, or a checkout that contains it): `bosun update` moves bosun's
  own code, and a launch must not change the code of the bosun running it.
- The orchestrator's folder.
- A checkout whose window says `fast_forward: false` in `sessions.yml` (below): not even fetched.

A fetch runs with `GIT_TERMINAL_PROMPT=0` and ssh in batch mode (unless the repository names its own
`core.sshCommand`, which is kept), for at most 15 seconds, well inside `BOSUN_START_TIMEOUT`, which refresh and start
wait for the agent after a launch: a launch never waits for a password or a passphrase nobody types, and a failed
fetch is a line in the log. The merge has no time limit: killed halfway, it would leave the checkout half moved.
Whatever git cannot read (the distance, the changes) counts as unknown: nothing is said of the checkout, nor done
to it.

## Approaches

1. **Fast-forward at launch, on by default** (built): every start of a window brings its checkout up, so a
   restart is enough. Changes only what a fast-forward can change, only where nothing local is lost.
2. **The same, off unless turned on**: safer for a site that keeps a checkout on `main` deliberately behind, but
   then the case that prompted this stays broken until someone knows to turn it on.
3. **Only warn** (doctor, the morning run): changes nothing, but a warning nobody reads leaves the window on the
   old files.

You chose 1 (decision `z8mfy3`, 2026-12-20). `BOSUN_FAST_FORWARD_CHECKOUTS=0` gives 3; the doctor line is built in
every case. An update adds the key with a note (`CONFIG_ADDED` in `lib/migrations.py`).

## One checkout kept where it is

A window's checkout can also be what a scheduled job runs from. There a fast-forward is a deployment, and every
morning's restart made one. `fast_forward: false` in the window's `sessions.yml` entry keeps bosun off it (2026-12-24):

- **The entry wins over `BOSUN_FAST_FORWARD_CHECKOUTS`**, both ways, as `connectors` and `plugins` do over theirs.
- **A `false` belongs to the checkout, not only to the window's name**: a window opened there with `bosun send --new`
  has no entry of its own, and would otherwise move it. Two folders are the same checkout when git gives them the
  same top; a linked worktree is another one.
- **Never moved on a doubt**: a value that is neither yes nor no, or a `sessions.yml` that does not read, leaves the
  checkout as it is, and the log and doctor say why.
- **Doctor does not warn of it and prints no pull**, since that pull is the deployment the entry holds off; it says how
  far behind it is.
- **`bosun config sessions set <window> fast_forward=true|false` writes it**, from an agent's session only with your
  words of yes, as for `dir` or `model` (your choice of 2026-12-25). It was by hand only at first, since taking it out
  deploys at the next restart; but it lets a window do nothing more, and while the line waited for a hand edit a restart
  moved the checkout it was for. The setting for every window stays a terminal's (`config_change.TERMINAL_ONLY`).

Turning the setting off for every window was the other way; it brings the old `CLAUDE.md` back to all of them.

## Open

- A window running for days still reads what it started with; nothing restarts it when `main` moves.
- `ROADMAP.md`, "Repo windows start on the current default branch".
