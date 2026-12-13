"""The wake helper: what lets bosun move the Mac's repeating wake without your password (design:
docs/design/control-panel.md, "The wake without a password").

`bosun settings allow-wake`, once in Terminal with your password, installs `templates/bosun-wake` as root's
(HELPER) and a sudoers rule that lets you run exactly it with no password (RULE). The helper checks its own
arguments and runs only `pmset repeat wakeorpoweron <days> <time>`. This module is the part of that which
needs no root: where the two files go, the rule's text, whether a file and every folder above it are root's
and written by no one else, and the line `bosun doctor` says. The shell side is `wake_helper_allowed` and
`set_wake` (lib/common.sh) and `allow_wake` (libexec/bosun-settings); uninstall removes both files
(lib/uninstall_plan.py).

    wake_helper.py paths                 the helper's path, then the rule's, a line each
    wake_helper.py rule --uid N          the sudoers rule for user N (a number: no name to escape)
    wake_helper.py safe PATH [--folder]  each reason PATH (or with --folder, the folder it would go in, or the
                                         one that folder would be made in) is not safe for root to run or
                                         read, one a line; exit 1 if there is one
    wake_helper.py doctor --wake 0|1 --allowed yes|no --source FILE
                                         `bosun doctor`'s line: its level (ok, warn or fail), a tab, its
                                         text; nothing when there is nothing to say

BOSUN_TEST_WAKE_ROOT (TEST ONLY: `bosun doctor` warns while it is set) puts both files under a folder of the
test's, owned by the user running it, never under / and never root's.
"""

from __future__ import annotations

import argparse
import os
import re
import stat
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path


HELPER = "/Library/PrivilegedHelperTools/bosun-wake"
RULE = "/etc/sudoers.d/bosun-wake"
TEST_ROOT = "BOSUN_TEST_WAKE_ROOT"
ROOT_UID = 0
# What a path in a sudoers rule may hold without escaping: sudoers gives ',', ':', '=', '\' and white space a
# meaning of their own.
PLAIN_PATH = re.compile(r"/[A-Za-z0-9._/-]+")
WRITABLE_BY_OTHERS = stat.S_IWGRP | stat.S_IWOTH

ALLOW = "bosun settings allow-wake"
OFF = f"{ALLOW} --off"
AGAIN = f"run {ALLOW} again in Terminal"


@dataclass(frozen=True)
class Paths:
    helper: str
    rule: str
    owner: int  # whose the files and their folders must be: root's, or under a test root the user's
    top: str  # the highest folder checked: /, or a test root


def paths(env: Mapping[str, str]) -> Paths:
    root = env.get(TEST_ROOT, "")
    if not root:
        return Paths(HELPER, RULE, ROOT_UID, "/")
    return Paths(root + HELPER, root + RULE, os.getuid(), root)


def rule(uid: int, helper: str) -> str:
    """The sudoers drop-in: user <uid> may run <helper>, with any arguments (the helper checks them), as root
    and with no password. Nothing else."""
    if uid < 0 or not PLAIN_PATH.fullmatch(helper):
        raise ValueError(f"not a user id and a plain path: {uid} {helper}")
    return (
        f"# Written by {ALLOW}: bosun moves the Mac's repeating wake with no password,\n"
        f"# through this helper only, which runs only pmset repeat wakeorpoweron. {OFF} removes it.\n"
        f"#{uid} ALL=(root) NOPASSWD: {helper}\n"
    )


StatOf = Callable[[str], "os.stat_result | None"]


def lstat_of(path: str) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except OSError:
        return None


def chain(path: str, top: str) -> list[str]:
    """<path> and every folder above it, up to and with <top>."""
    found = [path]
    current = Path(path)
    while str(current) != top and current.parent != current:
        current = current.parent
        found.append(str(current))
    return found


def owner_name(uid: int) -> str:
    return "root" if uid == ROOT_UID else f"user {uid}"


def problems(
    path: str,
    owner: int,
    top: str,
    stat_of: StatOf = lstat_of,
    resolve: Callable[[str], str] = os.path.realpath,
) -> list[str]:
    """Why root should not run or read <path>: it, or a folder above it up to <top>, is missing, not
    <owner>'s, or can be written by its group or others, so that someone other than root could change it. A
    link on the way (macOS's /etc is one, to /private/etc) must be <owner>'s too, and where it leads too."""
    found = []
    for each in chain(path, top):
        info = stat_of(each)
        if info is None:
            found.append(f"{each} is not there")
        elif info.st_uid != owner:
            found.append(f"{each} is owned by {owner_name(info.st_uid)}, not {owner_name(owner)}")
        elif stat.S_ISLNK(info.st_mode):
            found += problems(resolve(each), owner, top, stat_of, resolve)
        elif info.st_mode & WRITABLE_BY_OTHERS:
            found.append(f"{each} can be written by its group or others")
    return found


@dataclass(frozen=True)
class Look:
    """What `bosun doctor` found of the wake helper."""

    wake: bool  # BOSUN_WAKE=1: the wake is bosun's to set
    helper: bool  # the helper is there
    rule: bool  # the sudoers rule is there
    current: bool  # the helper is this bosun's templates/bosun-wake, byte for byte
    unsafe: tuple[str, ...]  # problems() of either
    allowed: bool  # sudo -n runs the helper (its --check) with no password


NOT_SET_UP = (
    "the Mac's wake moves only with your password, so the phone changes only Awake until; "
    f"{ALLOW}, once in Terminal, lets bosun move it without one"
)
SET_UP = f"bosun moves the Mac's wake without your password, through the wake helper ({OFF} takes it away)"


def half_set_up(look: Look) -> str:
    missing = "its sudoers rule" if look.helper else "the helper its sudoers rule names"
    return f"the wake helper is half set up ({missing} is not there): {AGAIN}, or {OFF}"


def doctor_line(look: Look) -> tuple[str, str] | None:
    """(level, text) of `bosun doctor`'s line about the wake helper; None when there is nothing to say."""
    if not look.helper and not look.rule:
        return ("ok", NOT_SET_UP) if look.wake else None
    if look.unsafe:
        return ("fail", f"the wake helper is not safe to run as root: {look.unsafe[0]}; {OFF}, then {ALLOW}")
    if not (look.helper and look.rule):
        return ("warn", half_set_up(look))
    if not look.current:
        return ("warn", f"the wake helper is an older bosun's: {AGAIN}")
    if not look.allowed:
        return ("warn", f"sudo still asks for your password to run the wake helper: {AGAIN}")
    return ("ok", SET_UP)


def same_bytes(one: str, other: str) -> bool:
    try:
        return Path(one).read_bytes() == Path(other).read_bytes()
    except OSError:
        return False


def look(env: Mapping[str, str], *, wake: bool, allowed: bool, source: str) -> Look:
    where = paths(env)
    helper, rule_file = os.path.lexists(where.helper), os.path.lexists(where.rule)
    unsafe = [
        *(problems(where.helper, where.owner, where.top) if helper else []),
        *(problems(where.rule, where.owner, where.top) if rule_file else []),
    ]
    current = helper and same_bytes(where.helper, source)
    return Look(wake, helper, rule_file, current, tuple(unsafe), allowed)


def safe_target(path: str, *, folder: bool) -> str:
    """What `safe` checks: <path>; with <folder>, the folder it goes in, or where that folder would be made
    when it is not there yet (a new Mac has no /Library/PrivilegedHelperTools until an app installs one)."""
    if not folder:
        return path
    parent = Path(path).parent
    return str(parent if os.path.lexists(parent) else parent.parent)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wake_helper.py")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("paths")
    commands.add_parser("rule").add_argument("--uid", type=int, required=True)
    safe = commands.add_parser("safe")
    safe.add_argument("path")
    safe.add_argument("--folder", action="store_true")
    doctor = commands.add_parser("doctor")
    doctor.add_argument("--wake", choices=("0", "1"), required=True)
    doctor.add_argument("--allowed", choices=("yes", "no"), required=True)
    doctor.add_argument("--source", required=True)
    return parser


def main(argv: Sequence[str]) -> int:
    args = build_parser().parse_args(argv)
    where = paths(os.environ)
    if args.command == "paths":
        print(f"{where.helper}\n{where.rule}")
    elif args.command == "rule":
        print(rule(args.uid, where.helper), end="")
    elif args.command == "safe":
        found = problems(safe_target(args.path, folder=args.folder), where.owner, where.top)
        if found:
            print("\n".join(found))
            return 1
    else:
        allowed = args.allowed == "yes"
        line = doctor_line(look(os.environ, wake=args.wake == "1", allowed=allowed, source=args.source))
        if line:
            print(f"{line[0]}\t{line[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
