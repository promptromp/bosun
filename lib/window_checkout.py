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

A window's sessions.yml entry may say `fast_forward: false` (or true), which wins over the config key for that
window: for a checkout that something else runs from, such as a scheduled job, which a restart would otherwise
move to code nobody deployed. So a false holds for every window that starts in that checkout, one with no
entry included. A file that cannot be read, or another value, leaves the checkout as it is: never moved on a
doubt.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import sessions_file


GIT_TIMEOUT = 10
# Well inside BOSUN_START_TIMEOUT (30 s), which bosun refresh and start wait for the agent after a launch.
FETCH_TIMEOUT = 15
# A fetch at launch never waits for a password or a passphrase nobody types: it fails, and the window starts.
FETCH_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes"}

KEY = "fast_forward"  # the sessions.yml key
# What it may say: YAML's true and false (and so yes, no, on and off), the same words quoted, as `bosun config
# sessions` writes them, and the config key's own 0 and 1.
SAYS = {"true": True, "1": True, "false": False, "0": False}


class Problem(Exception):
    """The window's entry does not say whether its checkout may be moved; the text says why, in one line."""


@dataclass(frozen=True)
class Choice:
    """What sessions.yml says of moving a window's checkout: yes, no (and <why>: the entry that says so), or
    nothing (None), which leaves it to the config key."""

    move: bool | None
    why: str = ""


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
    top = top_of(folder)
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


def top_of(folder: Path) -> str | None:
    """The top of the work tree <folder> is in; None outside one."""
    return git(folder, "rev-parse", "--show-toplevel")


def says(entry: Mapping[str, Any]) -> bool | None:
    """What a window's entry says of fast_forward; None without the key, Problem for neither yes nor no."""
    if KEY not in entry:
        return None
    said = SAYS.get(str(entry[KEY]).lower())
    if said is None:
        raise Problem(f"{KEY} of {entry['name']} in sessions.yml must be true or false, not {entry[KEY]!r}")
    return said


def entries(path: Path) -> list[dict[str, Any]]:
    """The windows sessions.yml at <path> lists; none without the file, Problem for one that does not read."""
    try:
        return sessions_file.document(path.read_text())[1]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, sessions_file.Doubt) as exc:
        raise Problem(f"could not read {path}: {exc}") from exc


def choice(listed: Sequence[Mapping[str, Any]], window: str, folder: Path) -> Choice:
    """What sessions.yml says of moving <folder>'s checkout for <window>: its own entry's fast_forward, but a
    false of any window listed in the same checkout holds for every window that starts there (one opened with
    `bosun send --new` has no entry of its own). Problem for a value there that is neither yes nor no."""
    top = top_of(folder)
    own = None
    for entry in listed:
        mine = entry["name"] == window
        if KEY not in entry or not (
            mine or (top and top_of(Path(str(entry.get("dir"))).expanduser()) == top)
        ):
            continue
        said = says(entry)
        if said is False:
            return Choice(False, f"{KEY}: false for {entry['name']} in sessions.yml")
        own = said if mine else own
    return Choice(own)


def on_default(found: Facts) -> bool:
    """Whether the checkout is on the default branch (main for origin/main)."""
    return found.branch == found.default_ref.split("/", 1)[-1]


def doctor_line(window: str, found: Facts | None, kept: str = "") -> tuple[str, str] | None:
    """Doctor's line for <window>'s checkout: ("warn", ...) when it is on its default branch and behind it,
    ("ok", ...) when it is on it and current; None when there is nothing to say (no git checkout, no remote
    default branch, or another branch, which is the window's own work). One <kept> back (why:
    fast_forward: false) is no warning, and gets no pull to run: moving it is what sessions.yml holds off."""
    if found is None or not on_default(found):
        return None
    when = f"as of its last fetch, {found.fetched:%Y-%m-%d}" if found.fetched else "it never fetched"
    if found.behind == 0:
        return "ok", f"{window}: {found.top} is current with {found.default_ref} ({when})"
    change = "; it has uncommitted changes" if found.changed else ""
    behind = f"{window}: {found.top} is {found.behind} commit(s) behind {found.default_ref} ({when}){change}"
    if kept:
        return "ok", f"{behind}; bosun leaves it there ({kept})"
    return "warn", (
        f"{behind}; "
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


def launch_line(args: argparse.Namespace) -> str:
    """The `update` command: what it did, or why it left the checkout as it is; "" when there is nothing to
    say (a config key of 0 included, which holds for every window)."""
    folder = Path(args.dir).expanduser()
    try:
        found = choice(entries(Path(args.sessions_file)), args.window, folder)
    except Problem as problem:
        return f"{folder} is left as it is: {problem}"
    if found.move is False:
        return f"{folder} is left as it is ({found.why})"
    return update(folder, Path(args.bosun_root)) if found.move or args.default != "0" else ""


def doctor_says(args: argparse.Namespace) -> str:
    """The `doctor` command: the window's line, as level, tab, text; "" when there is nothing to say."""
    folder = Path(args.dir).expanduser()
    try:
        kept = choice(entries(Path(args.sessions_file)), args.window, folder).why
    except Problem as problem:
        return f"warn\t{args.window}: a launch leaves its checkout as it is: {problem}"
    return "\t".join(doctor_line(args.window, facts(folder), kept) or ())


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="window_checkout.py")
    sub = parser.add_subparsers(dest="command", required=True)
    doctor = sub.add_parser(
        "doctor", help="doctor's line for a window's checkout: ok or warn, a tab, the line"
    )
    updating = sub.add_parser("update", help="fetch and fast-forward a window's checkout; prints what it did")
    updating.add_argument("--bosun-root", required=True)
    updating.add_argument("--default", default="1", help="BOSUN_FAST_FORWARD_CHECKOUTS")
    for command in (doctor, updating):
        command.add_argument("--window", required=True)
        command.add_argument("--dir", required=True)
        command.add_argument("--sessions-file", required=True)
    args = parser.parse_args(argv)
    said = launch_line(args) if args.command == "update" else doctor_says(args)
    if said:
        print(said)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
