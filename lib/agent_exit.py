"""When and how the agent in a window exited, and how that reads.

`bosun launch` leaves a mark, launches/<session>/<window>.exit in the state folder, as the last thing before
its process becomes the agent (`exec`, so the mark's pid is the agent's), in place of the last agent's. When
the agent ends, the pane's launch command goes on to `bosun hook agent-exit` (build_launch_command in
lib/common.sh), which adds the time and the exit status here. The mark names the pane's shell, which runs
both: with no mark of that shell's the launch ended without starting an agent (refused, a dry run, its agent
not installed), so nothing exited, and the launch's own error says why.

A restart by bosun stops the agent itself: `bosun refresh` says so in the mark first (`stopping`), so that an
agent it stopped and could not start again never reads as one that quit.

The record is only what happened last. Whether it is shown is the caller's to say: only for a window that is
there with no agent in it, neither one bosun reads, one still starting, nor one typed in its shell.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import agent_state
import launch_record


SUFFIX = ".exit"  # not .json: launch_record reads every .json there as a launch
SIGNALLED = 128  # a shell's status for an agent that a signal ended is this and the signal's number


@dataclass(frozen=True)
class Exit:
    """An agent's exit: when (tz-aware), the status its shell gave, and whether bosun stopped it."""

    harness: str
    at: datetime
    status: int
    by_bosun: bool = False

    def as_json(self, now: datetime) -> dict[str, Any]:
        """`bosun sessions --json`'s `exit`, whose `text` the other lists show."""
        return {
            "harness": self.harness,
            "at": self.at.isoformat(timespec="seconds"),
            "status": self.status,
            "byBosun": self.by_bosun,
            "text": words(self, now),
        }


def status_words(status: int) -> str:
    """ "status 0", or "status 143, SIGTERM" for one a signal ended."""
    try:
        name = signal.Signals(status - SIGNALLED).name if status > SIGNALLED else ""
    except ValueError:
        name = ""
    return f"status {status}, {name}" if name else f"status {status}"


def clock(at: datetime, now: datetime) -> str:
    """ "10:21", with its day before it when that is not today."""
    here = at.astimezone(now.tzinfo)
    return f"{here:%H:%M}" if here.date() == now.date() else f"{here:%b} {here.day}, {here:%H:%M}"


def words(found: Exit, now: datetime) -> str:
    """What the lists show for a window whose agent is gone."""
    if found.by_bosun:
        return f"bosun stopped its agent {clock(found.at, now)}"
    return f"agent exited {clock(found.at, now)} ({status_words(found.status)})"


def display_name(harness: str) -> str:
    module = agent_state.AGENTS.get(harness)
    return module.PROFILE.display_name if module else harness


def pane_line(found: Exit, name: str, restart: str, now: datetime) -> str:
    """What the pane shows where the agent <name> was, with <restart>, the command that starts it again."""
    if found.by_bosun:
        return f"bosun stopped {name} to start it again. If it does not come back: {restart}"
    how = f"{name} exited at {clock(found.at, now)} ({status_words(found.status)})"
    return f"{how}. To start it again under bosun: {restart}"


def unfinished_line(found: Exit, items: str, restart: str, now: datetime) -> str:
    """What the watchdog's alert and the orchestrator's event both say, after "<window> is", of a window that
    holds <items> and has had no agent since <found>; <restart>, the command that starts it again."""
    name = display_name(found.harness)
    how = (
        f"bosun stopped {name} there at {clock(found.at, now)} to start it again, and it did not come back"
        if found.by_bosun
        else f"{name} exited there at {clock(found.at, now)} ({status_words(found.status)})"
    )
    return f"without an agent while it holds {items}: {how}. {restart} starts it again."


# ---- the file ----------------------------------------------------------------------------------


def path_of(state_dir: Path, session: str, window: str) -> Path:
    return launch_record.file_of(state_dir, session, window, SUFFIX)


def _read(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def started(path: Path, harness: str, pid: int, shell: int) -> None:
    """The mark a launch leaves as it becomes the agent <pid>, run by the shell <shell>."""
    launch_record.write(path, {"harness": harness, "pid": pid, "shell": shell})


def stopping(path: Path, pid: int, yes: bool) -> None:
    """Bosun is about to stop the agent <pid>, or (not <yes>) gave up on it. Nothing for another's mark."""
    data = _read(path)
    if data is not None and data.get("pid") == pid and "at" not in data:
        launch_record.write(path, {**data, "stopping": yes})


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def exited(
    path: Path, shell: int, status: int, now: datetime, running: Callable[[int], bool] = alive
) -> Exit | None:
    """The exit of the agent that the pane's shell <shell> ran, added to its mark. None, changing nothing,
    when that shell started none, and while the agent still runs (Ctrl-Z suspends it and ends the launch)."""
    data = _read(path)
    if data is None or data.get("shell") != shell or "at" in data or running(int(data.get("pid") or 0)):
        return None
    launch_record.write(path, {**data, "at": now.isoformat(timespec="seconds"), "status": status})
    return recorded(path)


def recorded(path: Path) -> Exit | None:
    """The exit recorded at <path>; None without one, or one that cannot be read."""
    data = _read(path)
    if data is None:
        return None
    try:
        at = datetime.fromisoformat(data["at"])
        return Exit(str(data["harness"]), at, int(data["status"]), data.get("stopping") is True)
    except (KeyError, TypeError, ValueError):
        return None


# ---- the command -------------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="A window's agent's exit")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("started", help="mark the agent a launch is about to become")
    stop = commands.add_parser("stopping", help="say that bosun stops the agent")
    kept = commands.add_parser("kept", help="say that bosun gave up stopping it")
    end = commands.add_parser("exited", help="record the exit; print the pane's line, if an agent exited")
    show = commands.add_parser("show", help="print the recorded exit as JSON, or null")
    for sub in (start, stop, kept, end, show):
        sub.add_argument("--state-dir", type=Path, required=True)
        sub.add_argument("--session", required=True)
        sub.add_argument("--window", required=True)
    for sub in (start, stop, kept):
        sub.add_argument("--pid", type=int, required=True)
    for sub in (start, end):
        sub.add_argument("--shell", type=int, required=True, help="the pane's shell, which ran the launch")
    start.add_argument("--harness", required=True)
    end.add_argument("--status", type=int, required=True)
    end.add_argument("--restart", required=True, help="the command that starts the window's agent again")
    return parser


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    path = path_of(args.state_dir, args.session, args.window)
    now = datetime.now().astimezone()
    if args.command == "started":
        started(path, args.harness, args.pid, args.shell)
    elif args.command in ("stopping", "kept"):
        stopping(path, args.pid, args.command == "stopping")
    elif args.command == "show":
        found = recorded(path)
        print(json.dumps(found.as_json(now) if found else None))
    elif found := exited(path, args.shell, args.status, now):
        print(pane_line(found, display_name(found.harness), args.restart, now))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
