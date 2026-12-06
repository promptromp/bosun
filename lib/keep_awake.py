"""When the Mac's keep-awake ends: the record the morning writes next to its caffeinate's pid file
(`keep-awake-<session>.json`, `{"until": <ISO time with its zone>, "pid": <caffeinate's pid>}`, removed by
`bosun stop`), read by `bosun status --json`, `bosun quit` and `bosun awake`. Read-only; a record that is
garbled, or whose caffeinate is gone, is no keep-awake. `bosun awake longer` (the menu's Keep awake longer)
asks it how long a keep-awake that ends so many minutes later runs, and `bosun morning` how long the one
held runs still, so that a Start never cuts it short:

    keep_awake.py left <state dir> <session>              seconds left (0: none)
    keep_awake.py longer <state dir> <session> <minutes>  seconds from now to <minutes> past its end (or now)
    keep_awake.py until <state dir> <session>             its end, ISO 8601 with its offset (empty: none)"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path


PS_TIMEOUT_SECONDS = 5
MAX_MINUTES = 12 * 60  # what one Keep awake longer may add: today, never days

Alive = Callable[[int], bool]


def is_caffeinate(pid: int) -> bool:
    """Whether <pid> is a running caffeinate: the morning's keep-awake (a pid can be reused later)."""
    try:
        result = subprocess.run(  # our own argv, no shell
            ["ps", "-p", str(pid), "-o", "comm="],
            capture_output=True,
            text=True,
            timeout=PS_TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "caffeinate" in result.stdout


def keep_awake_until(state_dir: Path, session: str, alive: Alive = is_caffeinate) -> datetime | None:
    """When the Mac's keep-awake ends, as local naive time: the morning's keep-awake-<session>.json, while
    its caffeinate still runs. None when there is none, it is garbled, or the process is gone."""
    try:
        data = json.loads((state_dir / f"keep-awake-{session}.json").read_text())
        until, pid = datetime.fromisoformat(data["until"]), data["pid"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0 or not alive(pid):
        return None
    return until.astimezone().replace(tzinfo=None)


def seconds_left(until: datetime | None, now: datetime) -> int:
    """How long a keep-awake that ends at <until> still runs, from <now> (both local and naive); 0: none."""
    return max(0, int((until - now).total_seconds())) if until is not None else 0


def longer_seconds(until: datetime | None, now: datetime, minutes: int) -> int:
    """How long to hold the keep-awake so that it ends <minutes> later than it does now, or <minutes> from
    <now> when none runs: the menu's Keep awake longer, for today only (the schedule is not touched)."""
    if not 0 < minutes <= MAX_MINUTES:
        raise ValueError(f"minutes must be 1 to {MAX_MINUTES}, not {minutes}")
    return seconds_left(until, now) + minutes * 60


ARGS = {"left": 3, "longer": 4, "until": 3}  # each command's argument count, itself included


def main(argv: list[str]) -> int:
    if not argv or ARGS.get(argv[0]) != len(argv):
        print(__doc__, file=sys.stderr)
        return 2
    until, now = keep_awake_until(Path(argv[1]), argv[2], is_caffeinate), datetime.now()
    if until is not None and until <= now:
        until = None  # its end has passed, though its caffeinate has not yet gone
    if argv[0] == "until":
        print(until.astimezone().isoformat(timespec="minutes") if until is not None else "")
    elif argv[0] == "left":
        print(seconds_left(until, now))
    else:
        try:
            print(longer_seconds(until, now, int(argv[3])))
        except ValueError as exc:
            print(f"keep_awake: {exc}", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
