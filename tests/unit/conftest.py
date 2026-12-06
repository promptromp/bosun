"""pytest setup for the unit tests (the commit hook runs them with pytest): no inherited GIT_*
variables, bosun pointed at scratch folders and a test failed that reaches my real state or config
(real_dirs_guard.py), the journal's flushes without F_FULLFSYNC (pytest_configure), a loud failure if
this checkout's HEAD, staged files or core.bare change during the run (repo_guard.py), and as many
workers for `-n auto` as the machine-wide CPU slots give (tools/cpu_slots.py).

A commit hook exports GIT_DIR and GIT_INDEX_FILE for the repository being committed; a test that
runs git in a scratch folder would otherwise commit to, or re-initialise, that repository.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
import real_dirs_guard
from repo_guard import repo_state


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import cpu_slots  # noqa: E402 (tools/ is not on pytest's pythonpath)


for _name in [name for name in os.environ if name.startswith("GIT_")]:
    del os.environ[_name]

real_dirs_guard.install()  # bosun's state, config and tmux socket: this process's scratch, never mine


BEFORE = repo_state(ROOT)


def pytest_configure(config: pytest.Config) -> None:
    """The journal's writes in this process flush with fsync, not macOS's F_FULLFSYNC, which waits
    for the drive's own cache: run in parallel, every worker queued behind that one drive, and the
    suite took more than twice as long. What F_FULLFSYNC adds (surviving a power cut) no unit test
    can show; test_journal checks that a commit asks for it, and the commands the tests run as
    subprocesses keep it.

    And the check that each file a test reads or runs selects it in the commit hook's run
    (impacted_guard.py)."""
    import impacted_guard
    import journal

    journal.FULL_FSYNC = None
    config.pluginmanager.register(impacted_guard, "impacted_guard")
    config.pluginmanager.register(real_dirs_guard, "real_dirs_guard")
    # A run without -n auto (serial, -n 4) asked for no slot: what its tests start (a smoke --jobs, a
    # pytest -n auto of a scratch suite) takes none either, nor waits for one. (-n auto's hook ran before.)
    os.environ.setdefault(cpu_slots.HELD_ENV, str(os.cpu_count() or 1))


HELD: list[cpu_slots.Held] = []


def pytest_xdist_auto_num_workers(config: pytest.Config) -> int:
    """`-n auto`: a worker per CPU slot this run takes, machine-wide, so that several windows' runs side by
    side never start a worker per core each (tools/cpu_slots.py). The slots are held until the run ends."""
    asked = os.environ.get("PYTEST_XDIST_AUTO_NUM_WORKERS", "")  # xdist's own knob: how many -n auto wants
    want = int(asked) if asked.isdigit() and int(asked) > 0 else os.cpu_count() or 1
    held, count = cpu_slots.workers(os.environ, want, Path.home())
    if held is not None:
        HELD.append(held)
    os.environ[cpu_slots.HELD_ENV] = str(count)  # what the workers start (a test's suite) takes no slot
    return count


def pytest_unconfigure(config: pytest.Config) -> None:
    while HELD:
        HELD.pop().release()


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    after = repo_state(ROOT)
    if after != BEFORE:
        print(
            f"\n!!! THE REAL REPOSITORY CHANGED DURING THE UNIT TESTS !!!\nbefore: {BEFORE}\nafter:  {after}"
        )
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
