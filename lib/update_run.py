"""The last run of `bosun update` (or `--back`), kept in update-run.json in the state folder: when it started,
when it ended and what it came to. `bosun context` prints it (lib/installed_version.py), so nobody has to
judge a detached update by a log that is still empty.

update.json (lib/update_state.py) cannot say this: it is written only once the plan was accepted and doctor
asked, so a run that is still fetching, was refused or failed before that is not in it, nor is when one ended.
That file steers the update; this one only tells, and nothing decides by it.

The wrapper (libexec/bosun-update) starts the record; whoever ends the run closes it: the wrapper when it
stops (`fail`), else the command it handed over to (`closing`). They are one process: each hands over with
exec, so the pid stays, and with its start time it names the run for good. A run that is refused because
another one runs never touches that one's record. A record that cannot be written stops no update.

    update_run.py start --pid <pid>               the run of process <pid> starts, unless it has already
    update_run.py fail --pid <pid> --line <line>  it stopped, saying <line>

Both read BOSUN_STATE_DIR."""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import agent_files
import install_paths
import versions


ROOT = Path(__file__).resolve().parents[1]
STATE_FILE = "update-run.json"
LINE_MAX = 400  # as much of what it said last as is kept


@dataclass(frozen=True)
class Run:
    started_at: str  # ISO 8601, UTC, as ended_at
    pid: int
    pid_started: float  # when process <pid> started, by ps: a pid alone can be anyone's later
    from_commit: str  # the version installed as it started
    ended_at: str = ""  # "" until it ended
    exit_code: int = 0
    to_commit: str = ""  # the version installed as it ended
    line: str = ""  # what it said last


def _from_object(data: dict[str, Any]) -> Run | None:
    """The run <data> holds; None when a field is missing or of the wrong type. One it does not know is left
    out."""
    known = {f.name: data[f.name] for f in dataclasses.fields(Run) if f.name in data}
    strings = ("started_at", "from_commit", "ended_at", "to_commit", "line")
    typed = all(isinstance(known.get(name, ""), str) for name in strings)
    numbers = isinstance(known.get("pid"), int) and isinstance(known.get("pid_started"), int | float)
    if not (typed and numbers and isinstance(known.get("exit_code", 0), int)):
        return None
    try:
        return Run(**known)
    except TypeError:  # a required one is missing
        return None


def read(state_dir: Path) -> Run | None:
    """The last run's record; None when there is none, or none this code can read."""
    data = agent_files.read_object(state_dir / STATE_FILE)
    return _from_object(data) if data is not None else None


def _write(state_dir: Path, run: Run) -> None:
    agent_files.write_atomically(state_dir / STATE_FILE, json.dumps(dataclasses.asdict(run), indent=2) + "\n")


def alive(run: Run) -> bool:
    """Whether the process of <run> still runs."""
    return agent_files.process_start(run.pid) == run.pid_started


def installed_commit() -> str:
    """The commit of the version the install link leads to now (of this code, where it is no link); "" when
    git cannot say."""
    try:
        return versions.commit_of(versions.current(install_paths.install_path(ROOT)) or ROOT)
    except RuntimeError:
        return ""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def start(state_dir: Path, pid: int) -> None:
    """The run of process <pid> recorded as started, unless a run still going is recorded: its own (the
    version it handed over to starts it again) or another's, which refuses this one."""
    pid_started = agent_files.process_start(pid)
    last = read(state_dir)
    if pid_started is None or (last is not None and not last.ended_at and alive(last)):
        return
    _write(state_dir, Run(_now(), pid, pid_started, installed_commit()))


def finish(state_dir: Path, pid: int, exit_code: int, line: str) -> None:
    """The run of process <pid> recorded as ended, with what it said last; nothing when the record is another
    run's, or ended already."""
    run = read(state_dir)
    if run is None or run.pid != pid or run.ended_at or not alive(run):
        return
    said = " ".join(line.split())[:LINE_MAX]
    _write(
        state_dir,
        dataclasses.replace(
            run, ended_at=_now(), exit_code=exit_code, to_commit=installed_commit(), line=said
        ),
    )


def closing(run: Callable[[], int], line: Callable[[], str]) -> int:
    """<run>'s exit status, this process's run recorded as ended with it and with <line>, what it said last;
    with the error, when it raises one."""
    try:
        code = run()
    except BaseException as exc:
        _finish_here(1, f"{type(exc).__name__}: {exc}")
        raise
    _finish_here(code, line())
    return code


def _finish_here(code: int, line: str) -> None:
    state_dir = os.environ.get("BOSUN_STATE_DIR")
    if state_dir:
        with contextlib.suppress(OSError):
            finish(Path(state_dir), os.getpid(), code, line)


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="update_run.py", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("start", "fail"):
        commands.add_parser(name).add_argument("--pid", type=int, required=True)
    commands.choices["fail"].add_argument("--line", required=True)
    args = parser.parse_args(list(argv))
    state_dir = Path(os.environ["BOSUN_STATE_DIR"])
    if args.command == "start":
        start(state_dir, args.pid)
    else:
        finish(state_dir, args.pid, 1, args.line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
