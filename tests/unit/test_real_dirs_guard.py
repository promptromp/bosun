"""Unit tests for tests/unit/real_dirs_guard.py: the unit tests run bosun on scratch folders, and a test that
reaches my real bosun's state or config fails."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from unittest import mock

import pytest
import real_dirs_guard as guard


BOSUN = str(guard.ROOT / "bin" / "bosun")


def test_bosun_runs_on_this_process_scratch_folders() -> None:
    for name in ("BOSUN_CONFIG_DIR", "BOSUN_STATE_DIR", "BOSUN_LOG_DIR"):
        assert os.environ[name].startswith(str(guard.SCRATCH)), name
        assert guard.under(os.environ[name], guard.REAL) is None, name
    assert os.environ["BOSUN_TMUX_SOCKET"] != "bosun"


def test_the_real_folders_are_the_defaults_and_what_the_environment_named(tmp_path: Path) -> None:
    home = tmp_path / "home"
    found = guard.real_dirs({"BOSUN_CONFIG_DIR": str(tmp_path / "site")}, home)
    assert str(home / ".config" / "bosun") in found and str(home / ".local" / "state" / "bosun") in found
    assert str(tmp_path / "site") in found
    assert guard.under(str(home / ".local" / "state" / "bosun" / "logs" / "x.log"), found)
    assert guard.under(str(home / ".local" / "state" / "bosun-other"), found) is None


def test_opening_a_file_of_the_real_state_fails_the_test() -> None:
    real_log = Path(guard.REAL[0]) / "logs" / "never-written.log"
    with pytest.raises(guard.RealDirTouched, match="must not reach my real bosun"):
        real_log.open("a")
    caught = guard.taken_back()
    assert caught and str(real_log) in caught[0]


def test_running_bosun_under_the_real_home_without_a_state_folder_fails() -> None:
    with pytest.raises(guard.RealDirTouched, match="under my real HOME"):
        subprocess.run([BOSUN, "sessions", "--json"], env={"HOME": str(guard.HOME)}, check=False)
    assert guard.taken_back()


def test_running_bosun_on_a_named_real_folder_fails(tmp_path: Path) -> None:
    env = {"HOME": str(tmp_path), "BOSUN_STATE_DIR": guard.REAL[0]}
    with pytest.raises(guard.RealDirTouched, match="my real one"):
        subprocess.run([BOSUN, "sessions", "--json"], env=env, check=False)
    assert guard.taken_back()


def test_an_inherited_environment_without_the_scratch_folders_fails() -> None:
    """The leak itself: delegate.window_harness inherits the test's environment (env=None)."""
    with mock.patch.dict(os.environ, {"HOME": str(guard.HOME)}):
        os.environ.pop("BOSUN_STATE_DIR")
        assert "under my real HOME" in (guard.popen_problem([BOSUN, "sessions", "--json"], None) or "")


def test_other_programs_and_a_scratch_environment_pass() -> None:
    assert guard.popen_problem(["git", "status"], {"HOME": str(guard.HOME)}) is None
    assert guard.popen_problem([BOSUN, "sessions"], None) is None  # the scratch environment, inherited
    assert guard.popen_problem([BOSUN, "sessions"], {"HOME": "/x", "BOSUN_STATE_DIR": "/x/state"}) is None


def test_bosun_run_by_a_test_sees_no_windows_of_mine() -> None:
    """What once wrote ~250 ERROR lines a day into my real sessions log, which turned the menu bar red:
    `bosun sessions --json`, as delegate.window_harness runs it, found my real tmux session and read the
    manifest of whatever BOSUN_CONFIG_DIR the run had. On the scratch socket it finds no session, and reads
    no manifest."""
    done = subprocess.run(
        [BOSUN, "sessions", "--json"], check=False, capture_output=True, text=True, stdin=subprocess.DEVNULL
    )
    assert (done.returncode, done.stdout.strip()) == (0, "[]"), done.stderr
