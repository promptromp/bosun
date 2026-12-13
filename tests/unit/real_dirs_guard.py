"""Keeps the unit tests out of my real bosun: its state (logs, ledger, the status the menu bar reads) and
its config.

At import (conftest imports it first, in every worker) the environment points bosun at scratch folders of
this process: BOSUN_CONFIG_DIR, BOSUN_STATE_DIR and BOSUN_LOG_DIR, and a tmux socket of its own, so that a
program a test runs without its own (`bosun sessions --json` from `delegate.window_harness`, once) never
reads my config or my windows, nor logs into my state. A bosun window passes its own BOSUN_CONFIG_DIR on to
what it starts, and the commit hook none, so neither may decide what a test sees.

And a test that still reaches them fails, naming the path: an audit hook refuses, in the test's process, an
open of a file under the real folders, and a program of bosun's started with an environment that would put
it back on them (an `env=` without BOSUN_STATE_DIR, under my real HOME).
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest


ROOT = Path(__file__).resolve().parents[2]
HOME = Path.home()
NAMES = ("BOSUN_CONFIG_DIR", "BOSUN_STATE_DIR", "BOSUN_LOG_DIR")
SCRATCH = Path(tempfile.mkdtemp(prefix="bosun-unit-"))
PROGRAMS = (str(ROOT / "bin" / "bosun"), str(ROOT / "libexec") + os.sep)


def real_dirs(environ: Mapping[str, str], home: Path) -> tuple[str, ...]:
    """My real bosun's folders: the defaults under <home>, and whatever the environment named (a bosun
    window's BOSUN_CONFIG_DIR), as absolute paths with and without symlinks resolved."""
    named = [Path(environ[name]) for name in NAMES if environ.get(name)]
    found = {home / ".config" / "bosun", home / ".local" / "state" / "bosun", *named}
    paths = {str(path.absolute()) for path in found} | {os.path.realpath(path) for path in found}
    return tuple(sorted(path.rstrip(os.sep) for path in paths if path not in ("", os.sep)))


REAL = real_dirs(os.environ, HOME)


def under(path: str, dirs: tuple[str, ...]) -> str | None:
    """The real folder <path> is in, if any."""
    absolute = os.path.abspath(path)
    return next((d for d in dirs if absolute == d or absolute.startswith(d + os.sep)), None)


def scratch_environment(scratch: Path) -> dict[str, str]:
    return {
        "BOSUN_CONFIG_DIR": str(scratch / "config"),
        "BOSUN_STATE_DIR": str(scratch / "state"),
        "BOSUN_LOG_DIR": str(scratch / "state" / "logs"),
        "BOSUN_TMUX_SOCKET": f"bosun-unit-{os.getpid()}",
        # the wake helper and its sudoers rule (lib/wake_helper.py), never the real root files
        "BOSUN_TEST_WAKE_ROOT": str(scratch / "wake-root"),
    }


def runs_bosun(argv: object) -> bool:
    words = [os.fsdecode(w) for w in argv] if isinstance(argv, (list, tuple)) else [os.fsdecode(str(argv))]
    return any(w == PROGRAMS[0] or w.startswith(PROGRAMS[1]) for w in words[:3])


def popen_problem(argv: object, env: Mapping[Any, Any] | None) -> str | None:
    """Why a program of bosun's started with <env> would use my real folders: one named, or none under my
    real HOME."""
    if not runs_bosun(argv):
        return None
    decoded = {os.fsdecode(k): os.fsdecode(v) for k, v in (os.environ if env is None else env).items()}
    for name in NAMES[:2]:
        if decoded.get(name) and under(decoded[name], REAL):
            return f"it runs bosun with {name}={decoded[name]}, my real one"
    if not decoded.get("BOSUN_STATE_DIR") and Path(decoded.get("HOME", "")) == HOME:
        return f"it runs bosun under my real HOME ({HOME}) with no BOSUN_STATE_DIR"
    return None


TOUCHED: list[str] = []
ARMED: list[bool] = []


class RealDirTouched(PermissionError):
    """A test reached my real bosun's state or config."""


def audit(event: str, args: tuple[Any, ...]) -> None:
    if not ARMED:
        return
    problem = None
    if event == "open" and isinstance(args[0], (str, bytes, os.PathLike)):
        path = os.fsdecode(args[0])
        found = under(path, REAL)
        problem = f"it opened {path}, under my real {found}" if found else None
    elif event == "subprocess.Popen":
        problem = popen_problem(args[1], args[3])
    if problem:
        TOUCHED.append(problem)
        raise RealDirTouched(
            f"a unit test must not reach my real bosun: {problem} (tests/unit/real_dirs_guard.py)"
        )


def install(environ: dict[str, str] = os.environ) -> None:  # type: ignore[assignment]
    """Point bosun at this process's scratch folders, and start watching."""
    environ.update(scratch_environment(SCRATCH))
    for name in ("config", "state"):
        (SCRATCH / name).mkdir(exist_ok=True)
    sys.addaudithook(audit)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Iterator[None]:
    """A test fails that reached them, also when it caught the refusal itself."""
    TOUCHED.clear()
    ARMED.append(True)
    try:
        yield
    finally:
        ARMED.clear()
    if TOUCHED:
        pytest.fail(f"a unit test must not reach my real bosun: {'; '.join(TOUCHED)}", pytrace=False)


def taken_back() -> list[str]:
    """What the guard caught so far in this test, forgotten (for the guard's own tests)."""
    caught = list(TOUCHED)
    TOUCHED.clear()
    return caught


def pytest_unconfigure(config: pytest.Config) -> None:
    shutil.rmtree(SCRATCH, ignore_errors=True)
