"""Whether a repo window's checkout is behind its default branch (bosun doctor's line for it).

A window reads its repository's own files from the folder it starts in: CLAUDE.md (or AGENTS.md), and
Claude Code's project settings in .claude/settings.json with their hooks. A checkout left on its default
branch while that branch moved on upstream gives the window the old ones: the bosun window started in a
checkout a week behind main, so it never ran the edit hook merged in between.

`doctor` only reads git, and never fetches: "behind" is as of the checkout's last fetch, which its line says.
`update`, which `bosun launch` runs before a repo window's agent starts (BOSUN_FAST_FORWARD_CHECKOUTS),
fetches the default branch and fast-forwards the checkout to it, only while it is on that branch with no
changes in tracked files and is not the folder bosun itself runs from; anything else is left as it is.
`facts` gathers what git says; `doctor_line` and `blocked` are pure over it.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


GIT_TIMEOUT = 10
# Well inside BOSUN_START_TIMEOUT (30 s), which bosun refresh and start wait for the agent after a launch.
FETCH_TIMEOUT = 15
# A fetch at launch never waits for a password or a passphrase nobody types: it fails, and the window starts.
FETCH_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes"}


@dataclass(frozen=True)
class Facts:
    """What git says of a window's checkout: its folder (the work tree's top), the branch it is on ("" when
    detached), the default branch's remote ref (origin/main), how many commits that ref is ahead of HEAD,
    whether tracked files have changes, and when it last fetched (None: never)."""

    top: Path
    branch: str
    default_ref: str
    behind: int
    changed: bool
    fetched: datetime | None


def git(
    folder: Path, *args: str, timeout: int | None = GIT_TIMEOUT, env: dict[str, str] | None = None
) -> str | None:
    """A git command's output in <folder>, stripped; None when it fails or cannot run (a timeout of None: no
    limit, for a command that changes the checkout and must never be killed halfway)."""
    try:
        done = subprocess.run(
            ["git", "-C", str(folder), *args],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, check=False, env=env,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def default_ref(top: Path) -> str | None:
    """The remote's default branch as a remote ref (origin/main): origin/HEAD, else origin/main or master."""
    head = git(top, "symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD")
    if head:
        return head
    for ref in ("origin/main", "origin/master"):
        if git(top, "rev-parse", "--verify", "-q", f"refs/remotes/{ref}") is not None:
            return ref
    return None


def fetched_at(top: Path) -> datetime | None:
    """When the checkout last fetched: FETCH_HEAD's time; None when it never did."""
    path = git(top, "rev-parse", "--path-format=absolute", "--git-path", "FETCH_HEAD")
    if not path or not Path(path).is_file():
        return None
    return datetime.fromtimestamp(Path(path).stat().st_mtime, UTC)


def facts(folder: Path) -> Facts | None:
    """What git says of <folder>'s checkout; None for no git checkout, one with no remote default branch, or
    one whose distance or changes git could not read (unknown: nothing is said of it, nor done to it)."""
    top = git(folder, "rev-parse", "--show-toplevel")
    ref = default_ref(Path(top)) if top else None
    if not top or not ref:
        return None
    behind = git(Path(top), "rev-list", "--count", f"HEAD..{ref}")
    status = git(Path(top), "status", "--porcelain", "--untracked-files=no")
    if behind is None or not behind.isdigit() or status is None:
        return None
    return Facts(
        top=Path(top),
        branch=git(Path(top), "symbolic-ref", "--short", "-q", "HEAD") or "",
        default_ref=ref,
        behind=int(behind),
        changed=bool(status),
        fetched=fetched_at(Path(top)),
    )


def on_default(found: Facts) -> bool:
    """Whether the checkout is on the default branch (main for origin/main)."""
    return found.branch == found.default_ref.split("/", 1)[-1]


def doctor_line(window: str, found: Facts | None) -> tuple[str, str] | None:
    """Doctor's line for <window>'s checkout: ("warn", ...) when it is on its default branch and behind it,
    ("ok", ...) when it is on it and current; None when there is nothing to say (no git checkout, no remote
    default branch, or another branch, which is the window's own work)."""
    if found is None or not on_default(found):
        return None
    when = f"as of its last fetch, {found.fetched:%Y-%m-%d}" if found.fetched else "it never fetched"
    if found.behind == 0:
        return "ok", f"{window}: {found.top} is current with {found.default_ref} ({when})"
    change = "; it has uncommitted changes" if found.changed else ""
    return "warn", (
        f"{window}: {found.top} is {found.behind} commit(s) behind {found.default_ref} ({when}){change}; "
        "the window reads CLAUDE.md and .claude/settings.json from it when it starts: "
        f"git -C {found.top} pull --ff-only, then restart the window"
    )


def runs_bosun(top: Path, bosun_root: Path) -> bool:
    """Whether bosun runs its own code from inside <top> (a checkout used as bosun): bosun update moves it."""
    root = bosun_root.resolve()
    return root == top.resolve() or top.resolve() in root.parents


def blocked(found: Facts | None, bosun_root: Path) -> str | None:
    """Why the checkout is not fast-forwarded: "" to say nothing (no checkout, another branch, bosun's own
    code), a reason to say; None when it may be."""
    if found is None or not on_default(found) or runs_bosun(found.top, bosun_root):
        return ""
    if found.behind and found.changed:
        behind = f"{found.behind} commit(s) behind {found.default_ref}"
        return f"{found.top} is {behind} but has uncommitted changes: left as it is"
    return None


def fetch_env(top: Path) -> dict[str, str]:
    """This environment with FETCH_ENV, keeping a GIT_SSH_COMMAND already set, and leaving out FETCH_ENV's
    own where the checkout names its ssh command (core.sshCommand, which GIT_SSH_COMMAND would override)."""
    own = {"GIT_SSH_COMMAND"} if git(top, "config", "--get", "core.sshCommand") else set()
    added = {key: value for key, value in FETCH_ENV.items() if not os.environ.get(key) and key not in own}
    return {**os.environ, **added}


def update(folder: Path, bosun_root: Path) -> str:
    """Fetch <folder>'s default branch and fast-forward the checkout to it when nothing blocks it; the line to
    log ("" when there is nothing to say). It never fails: a window starts whatever happens here."""
    found = facts(folder)
    if (why := blocked(found, bosun_root)) is not None or found is None:
        return why or ""
    branch = found.default_ref.split("/", 1)[-1]
    if (
        git(found.top, "fetch", "-q", "origin", branch, timeout=FETCH_TIMEOUT, env=fetch_env(found.top))
        is None
    ):
        return f"could not fetch {found.default_ref} into {found.top}; it starts as it is"
    found = facts(folder)
    if found is None or not found.behind or (why := blocked(found, bosun_root)) is not None:
        return why or ""
    if git(found.top, "merge", "-q", "--ff-only", found.default_ref, timeout=None) is None:
        return f"could not fast-forward {found.top} to {found.default_ref}; it starts as it is"
    return f"fast-forwarded {found.top} to {found.default_ref} ({found.behind} commit(s))"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="window_checkout.py")
    sub = parser.add_subparsers(dest="command", required=True)
    doctor = sub.add_parser(
        "doctor", help="doctor's line for a window's checkout: ok or warn, a tab, the line"
    )
    doctor.add_argument("--window", required=True)
    doctor.add_argument("--dir", required=True)
    updating = sub.add_parser("update", help="fetch and fast-forward a window's checkout; prints what it did")
    updating.add_argument("--dir", required=True)
    updating.add_argument("--bosun-root", required=True)
    args = parser.parse_args(argv)
    folder = Path(args.dir).expanduser()
    if args.command == "update":
        said = update(folder, Path(args.bosun_root))
        if said:
            print(said)
        return 0
    line = doctor_line(args.window, facts(folder))
    if line:
        print("\t".join(line))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
