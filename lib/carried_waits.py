#!/usr/bin/env python3
"""The `bosun pr-wait` runs yesterday's orchestrator conversation left in the background, carried into
today's (docs/design/signals.md, "Waits carried into today's conversation").

The orchestrator starts a conversation of its own each day. While a background command runs (status
`shell`), refresh used to leave yesterday's running, so one `bosun pr-wait` held the day's start back for
hours. A pr-wait only reads GitHub, and running it again starts the same wait: when it is all the background
work, today's conversation may start (which ends it), the waits saved for it here, and the check-in loop
hands them to it once its first turn is over, to start again.

Which background work runs is Claude Code's own list, from the last turn's Stop signal (lib/signals.py,
`running`), of the agent's current conversation. The waits are carried only when that list is whole and
every entry is a shell running exactly `bosun pr-wait <arguments pr-wait takes>`: a command with anything
around it (a pipe, `&&`, `;`, `$(...)`, a wrapper), one cut short, a subagent, a list at its cap, no Stop
signal (BOSUN_HOOK_SIGNALS=0, another agent) or one older than the agent's status holds the start back, as
before. Whether to start each again, and what to do with its last line, stays the orchestrator's: the
prompt hands them over, it decides nothing here.

Usage: carried_waits.py check --state-dir <dir> --window <w> --pid <agent pid>
           the waits, one per line, when they are all the agent's background work (exit 0); else why not
           (exit 1)
       carried_waits.py carry --state-dir <dir> --window <w> --pid <agent pid> --conversation <name>
           the same, saved for conversation <name> (carried-waits/<w>.json); when none are carried, any
           saved before are cleared (exit 1)
       carried_waits.py prompt --state-dir <dir> --window <w> --conversation <name> [--dry-run]
           the prompt that hands the waits saved for <name> over (exit 0); exit 1 when none are, a file
           saved for another conversation removed (not in a dry run)
       carried_waits.py delivered --state-dir <dir> --window <w>
           the saved waits were handed over: removed
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_state
import pr_wait
import signals


DIR = "carried-waits"
NOT_CARRIED = 1
MS_PER_SECOND = 1000
# The Stop hook and the record's status change come from one turn's end, in either order.
STOP_SLACK = timedelta(seconds=60)
# What no plain `bosun pr-wait <url>... [--option value]` holds: a shell reads it as more than one command.
MIN_WORDS = 3  # bosun, pr-wait and a PR
SHELL_SPECIALS = frozenset(";&|<>`$()\n\r\\")
PROMPT = (
    "bosun started today's conversation while yesterday's still had these PR waits running in the "
    "background, which its end stopped:\n{waits}\nStart again in the background, as the policy says for "
    "waiting on PRs, each that still needs doing and is not already running here (it ends at once on a PR "
    "already merged), and act on its last line as you would have; then carry on."
)


@dataclass(frozen=True)
class Carry:
    """The waits to carry, or why none are."""

    waits: tuple[str, ...] = ()
    why_not: str = ""


def is_pr_wait(command: str) -> bool:
    """Whether <command> is one `bosun pr-wait` with nothing around it, and arguments it takes."""
    if not command or any(char in SHELL_SPECIALS for char in command):
        return False
    try:
        argv = shlex.split(command)
    except ValueError:
        return False
    if len(argv) < MIN_WORDS or Path(argv[0]).name != "bosun" or argv[1] != "pr-wait":
        return False
    return pr_wait.takes(argv[2:])


def stop_is_current(stop: Mapping[str, Any], updated_ms: object) -> bool:
    """Whether the Stop signal <stop> is the turn's end the record's status (since <updated_ms>) came from."""
    if not isinstance(updated_ms, (int, float)):
        return True
    return signals.parse_at(stop) >= datetime.fromtimestamp(updated_ms / MS_PER_SECOND) - STOP_SLACK


def carry(stop: Mapping[str, Any] | None, updated_ms: object) -> Carry:
    """The waits to carry from the last turn's Stop signal <stop>, of an agent whose status changed at
    <updated_ms> (epoch ms): every background task it lists, when each is a whole `bosun pr-wait`."""
    if stop is None:
        return Carry(why_not="no Stop signal from this conversation says what runs")
    if not stop_is_current(stop, updated_ms):
        return Carry(why_not="its last Stop signal is older than its status")
    running = list(stop.get("running") or [])
    if not running:
        return Carry(why_not="its last turn left nothing on record running")
    if len(running) >= signals.MAX_TASKS:
        return Carry(why_not=f"{len(running)} background tasks, as many as a signal lists")
    waits = []
    for task in running:
        command = task.get("command")
        if task.get("type") != "shell" or not isinstance(command, str) or not is_pr_wait(command):
            return Carry(why_not=f"not only bosun pr-wait: {signals.describe([task])}")
        waits.append(command)
    return Carry(waits=tuple(waits))


def prompt(waits: Sequence[str]) -> str:
    return PROMPT.format(waits="\n".join(f"- `{wait}`" for wait in waits))


# ---- the files and the agent -------------------------------------------------------------------


def path(state_dir: Path, window: str) -> Path:
    return state_dir / DIR / f"{window.replace('/', '_')}.json"


def save(state_dir: Path, window: str, conversation: str, waits: Sequence[str], now: datetime) -> None:
    """The waits saved for <conversation>, replacing any saved before (a whole file or none)."""
    target = path(state_dir, window)
    target.parent.mkdir(parents=True, exist_ok=True)
    body = {"conversation": conversation, "waits": list(waits), "saved_at": now.isoformat(timespec="seconds")}
    handle, temp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    with os.fdopen(handle, "w") as out:
        json.dump(body, out)
        out.write("\n")
    os.replace(temp, target)


def clear(state_dir: Path, window: str) -> None:
    path(state_dir, window).unlink(missing_ok=True)


def saved_for(state_dir: Path, window: str, conversation: str, drop_stale: bool = True) -> tuple[str, ...]:
    """The waits saved for <conversation>; a file saved for another (or unreadable) is removed, unless
    not <drop_stale> (a dry run)."""
    target = path(state_dir, window)
    try:
        body = json.loads(target.read_text())
    except FileNotFoundError:
        return ()
    except (OSError, ValueError):
        body = {}
    waits = body.get("waits") if isinstance(body, dict) else None
    if not isinstance(body, dict) or body.get("conversation") != conversation or not isinstance(waits, list):
        if drop_stale:
            clear(state_dir, window)
        return ()
    return tuple(str(wait) for wait in waits)


def agent_carry(state_dir: Path, window: str, pid: str) -> Carry:
    """What the agent <pid> in <window> carries: from its record and its conversation's own signals."""
    entry = agent_state.record(pid)
    if entry is None:
        return Carry(why_not="its agent is not running")
    session = entry.get("sessionId")
    stop = signals.Signals.load(state_dir, window, str(session) if session else None).latest(signals.STOP)
    return carry(stop, entry.get("statusUpdatedAt"))


# ---- the command line ----------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="carried_waits.py")
    parser.add_argument("command", choices=("check", "carry", "prompt", "delivered"))
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--window", required=True)
    parser.add_argument("--pid", default="")
    parser.add_argument("--conversation", default="")
    parser.add_argument("--dry-run", action="store_true")
    return parser


def run_check(args: argparse.Namespace, keep: bool) -> int:
    found = agent_carry(args.state_dir, args.window, args.pid)
    if keep and found.waits:
        save(args.state_dir, args.window, args.conversation, found.waits, datetime.now())
    elif keep:
        clear(args.state_dir, args.window)
    print("\n".join(found.waits) if found.waits else found.why_not)
    return 0 if found.waits else NOT_CARRIED


def run_prompt(args: argparse.Namespace) -> int:
    waits = saved_for(args.state_dir, args.window, args.conversation, drop_stale=not args.dry_run)
    if not waits:
        return NOT_CARRIED
    print(prompt(waits))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    needs = {"check": ("pid",), "carry": ("pid", "conversation"), "prompt": ("conversation",)}
    missing = [f"--{name}" for name in needs.get(args.command, ()) if not getattr(args, name)]
    if missing:
        print(f"carried_waits.py {args.command}: needs {' '.join(missing)}", file=sys.stderr)
        return 2
    if args.command == "prompt":
        return run_prompt(args)
    if args.command == "delivered":
        clear(args.state_dir, args.window)
        return 0
    return run_check(args, keep=args.command == "carry")


if __name__ == "__main__":
    sys.exit(main())
