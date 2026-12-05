"""CPU slots: a cap, machine-wide, on the test workers that this repository's test runs start side by side.

Several windows each running `pytest -n auto` (a worker per core) and the smoke suite's `--jobs 3` once
pushed the load to about 200 on 12 cores, and the Mac stopped answering. Each worker or shard now takes a
slot first. The slots are files in one folder per user, outside every checkout, so every worktree and clone
shares them, and a slot is taken by a flock on its file: the kernel lets it go when its holder exits,
however it ends, so none is ever left taken. There are as many as the Mac has cores less two
(`BOSUN_TEST_CPUS` sets another number, 0 switches the cap off; CI, where one run has its runner to itself,
takes none).

A run takes as many free slots as it wants, at most, and at least one: with none free it waits for one,
saying so once, and after WAIT_SECONDS goes on with one worker and no slot, saying that too (nobody may be
watching a window's commit hook, and it must end). `pytest -n auto` asks through the unit tests' conftest
(`pytest_xdist_auto_num_workers`), so a hand-typed run takes them too; `tests/smoke.sh --jobs N` runs itself
again under `run`, which holds the slots in this process, not in the command's (its descriptors close on
exec), so that nothing the command leaves running (a tmux server) keeps one. The command learns how many it
got from CPU_SLOTS_HELD, and a run inside it takes no more.

Usage: cpu_slots.py run --want N [--wait SECONDS] -- <command> [args...]
           runs the command holding up to N slots (at least one, as above), with CPU_SLOTS_HELD=<how many>,
           and exits as it does
"""

from __future__ import annotations

import argparse
import fcntl
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path


TOTAL_ENV = "BOSUN_TEST_CPUS"  # how many slots there are; 0: no cap
HELD_ENV = "CPU_SLOTS_HELD"  # set for a command run holding slots: how many it holds
FOLDER_ENV = "CPU_SLOTS_DIR"  # another folder for the slots (the tests')
RESERVE = 2  # cores left to the Mac and the windows' agents
WAIT_SECONDS = 900.0
POLL_SECONDS = 1.0

Say = Callable[[str], None]


def say_on_stderr(text: str) -> None:
    print(f"cpu slots: {text}", file=sys.stderr, flush=True)


def total(env: Mapping[str, str], cpus: int | None) -> int:
    """How many slots there are: BOSUN_TEST_CPUS when it is a whole number (0: none, no cap), else the cores
    less RESERVE, at least one."""
    value = env.get(TOTAL_ENV, "").strip()
    if value.isdigit():
        return int(value)
    return max(1, (cpus or 1) - RESERVE)


def folder(env: Mapping[str, str], home: Path) -> Path:
    if env.get(FOLDER_ENV):
        return Path(env[FOLDER_ENV])
    cache = Path(env["XDG_CACHE_HOME"]) if env.get("XDG_CACHE_HOME") else home / ".cache"
    return cache / "bosun-tests" / "cpu-slots"


def capped(env: Mapping[str, str]) -> bool:
    """Whether runs here take slots: not in CI (its runner is the run's alone), nor with the cap off."""
    return not env.get("CI") and total(env, os.cpu_count()) > 0


@dataclass
class Held:
    """The slots a run holds: their files' descriptors, locked. With none (it waited past WAIT_SECONDS) the
    run still goes on, with one worker."""

    fds: list[int] = field(default_factory=list)

    @property
    def count(self) -> int:
        return max(1, len(self.fds))

    def release(self) -> None:
        for fd in self.fds:
            os.close(fd)  # the lock goes with its open file
        self.fds = []


def take(where: Path, slots: int, want: int) -> list[int]:
    """Locks up to `want` of the `slots` files that no one holds, at once; the descriptors of those it got."""
    where.mkdir(parents=True, exist_ok=True)
    got: list[int] = []
    for index in range(slots):
        if len(got) >= want:
            break
        fd = os.open(where / f"slot-{index}", os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            continue
        got.append(fd)
    return got


@dataclass(frozen=True)
class Waiting:
    """How a run waits for a slot: the clock and the sleep are the tests' to give."""

    seconds: float = WAIT_SECONDS
    poll: float = POLL_SECONDS
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep


def acquire(
    where: Path, slots: int, want: int, say: Say = say_on_stderr, waiting: Waiting | None = None
) -> Held:
    """Up to `want` slots and at least one, waiting for one while none is free, up to `waiting.seconds`."""
    waiting = waiting or Waiting()
    deadline = waiting.clock() + waiting.seconds
    said = False
    while True:
        got = take(where, slots, max(1, want))
        if got:
            if len(got) < min(want, slots):  # fewer than a run alone would get: others hold the rest
                say(f"{len(got)} of the {want} workers wanted: other test runs hold the rest of {slots}")
            return Held(got)
        if waiting.clock() >= deadline:
            say(f"no slot came free in {waiting.seconds / 60:.0f} min; going on with one worker and no slot")
            return Held()
        if not said:
            say(f"waiting for one of the {slots} slots, which other test runs hold ({TOTAL_ENV}: how many)")
            said = True
        waiting.sleep(waiting.poll)


def workers(
    env: Mapping[str, str], want: int, home: Path, say: Say = say_on_stderr, waiting: Waiting | None = None
) -> tuple[Held | None, int]:
    """For a run that wants `want` workers: the slots it took (None when it takes none) and how many workers
    it runs. A run inside one that holds slots runs at most as many as that one holds, and takes none."""
    held = env.get(HELD_ENV, "")
    if held.isdigit() and int(held) > 0:
        return None, min(want, int(held))
    if not capped(env):
        return None, want
    where = folder(env, home)
    try:
        got = acquire(where, total(env, os.cpu_count()), want, say, waiting)
    except OSError as error:  # a folder that cannot be made or opened: the run goes on, uncapped
        say(f"cannot use {where} ({error.strerror or error}); no cap for this run")
        return None, want
    return got, got.count


def run(command: Sequence[str], want: int, waiting: Waiting | None = None) -> int:
    """The command, holding the slots in this process, which waits for it: its exit status (128 + the
    signal when a signal ended it, as a shell says). Ctrl-C reaches the command from the terminal and is
    waited out here; a TERM sent here is passed on."""
    held, count = workers(os.environ, want, Path.home(), waiting=waiting)
    try:
        child = subprocess.Popen(list(command), env={**os.environ, HELD_ENV: str(count)})
        signal.signal(signal.SIGINT, lambda *_: None)  # a handler, not SIG_IGN: the command gets its default
        signal.signal(signal.SIGTERM, lambda *_: child.send_signal(signal.SIGTERM))
        code = child.wait()
    finally:
        if held is not None:
            held.release()
    return 128 - code if code < 0 else code


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="cpu_slots.py", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    running = commands.add_parser("run")
    running.add_argument("--want", type=int, required=True)
    running.add_argument("--wait", type=float, default=WAIT_SECONDS)
    running.add_argument("argv", nargs=argparse.REMAINDER)
    args = parser.parse_args(list(argv))
    command = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
    if not command or args.want < 1:
        parser.error("run wants --want N (1 or more), then -- and a command")
    return run(command, args.want, Waiting(seconds=args.wait))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
