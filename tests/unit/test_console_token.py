"""lib/console_token.py: the console's access token, kept across restarts."""

from __future__ import annotations

import contextlib
import fcntl
import os
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import console_server
import console_token
from console_token import console_token as token_for


# Only a failsafe against a hang: every wait below returns on the event it waits for.
FAILSAFE = 30


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


class ConsoleTokenTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        self.path = console_token.token_path(self.state)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_reused_across_starts(self) -> None:
        first = token_for(self.state, persist=True)
        self.assertEqual(token_for(self.state, persist=True), first)

    def test_stored_private(self) -> None:
        token_for(self.state, persist=True)
        self.assertEqual(mode(self.path), console_token.FILE_MODE)
        self.assertEqual(mode(self.path.parent), console_token.DIR_MODE)

    def test_rotate_replaces_and_keeps_the_new_one(self) -> None:
        first = token_for(self.state, persist=True)
        second = token_for(self.state, persist=True, rotate=True)
        self.assertNotEqual(second, first)
        self.assertEqual(token_for(self.state, persist=True), second)

    def test_readable_by_others_is_replaced_not_reused(self) -> None:
        first = token_for(self.state, persist=True)
        os.chmod(self.path, 0o644)
        second = token_for(self.state, persist=True)
        self.assertNotEqual(second, first)
        self.assertEqual(mode(self.path), console_token.FILE_MODE)

    def test_loose_folder_is_tightened(self) -> None:
        token_for(self.state, persist=True)
        os.chmod(self.path.parent, 0o755)  # noqa: S103 - the loose folder under test
        token_for(self.state, persist=True, rotate=True)
        self.assertEqual(mode(self.path.parent), console_token.DIR_MODE)

    def test_corrupt_file_is_replaced(self) -> None:
        console_token.write_token(self.path, "short")
        token = token_for(self.state, persist=True)
        self.assertRegex(token, console_token.TOKEN_PATTERN)
        self.assertEqual(self.path.read_text().strip(), token)

    def test_unreadable_bytes_are_replaced(self) -> None:
        console_token.private_dir(self.path.parent)
        self.path.write_bytes(b"\xff\xfe")
        os.chmod(self.path, console_token.FILE_MODE)
        self.assertRegex(token_for(self.state, persist=True), console_token.TOKEN_PATTERN)

    def test_persistence_off_is_new_each_start_and_writes_nothing(self) -> None:
        first = token_for(self.state, persist=False)
        self.assertNotEqual(token_for(self.state, persist=False), first)
        self.assertFalse(self.path.exists())

    def test_persistence_off_leaves_a_stored_token_alone(self) -> None:
        stored = token_for(self.state, persist=True)
        token_for(self.state, persist=False)
        self.assertEqual(self.path.read_text().strip(), stored)

    def test_no_temporary_file_left(self) -> None:
        token_for(self.state, persist=True)
        self.assertEqual([p.name for p in self.path.parent.iterdir()], [console_token.TOKEN_FILE])

    def test_persist_setting(self) -> None:
        self.assertTrue(console_token.persist_setting(None))
        self.assertTrue(console_token.persist_setting("1"))
        self.assertFalse(console_token.persist_setting("0"))
        self.assertFalse(console_token.persist_setting(" 0 "))


class ConsoleStartTest(unittest.TestCase):
    """console_server.new_app: what a start of `bosun console` uses."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        env = {"BOSUN_CONFIG_DIR": str(self.state / "config")}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def test_two_starts_share_a_token(self) -> None:
        first = console_server.new_app(self.state).token
        self.assertEqual(console_server.new_app(self.state).token, first)

    def test_new_token_rotates(self) -> None:
        first = console_server.new_app(self.state).token
        self.assertNotEqual(console_server.new_app(self.state, rotate=True).token, first)

    def test_setting_off_mints_per_start(self) -> None:
        with mock.patch.dict(os.environ, {console_server.PERSIST_SETTING: "0"}):
            first = console_server.new_app(self.state).token
            self.assertNotEqual(console_server.new_app(self.state).token, first)

    def test_parser_takes_new_token(self) -> None:
        self.assertTrue(console_server.build_parser().parse_args(["--new-token"]).new_token)


class RunningTest(unittest.TestCase):
    def test_a_console_is_running_while_it_serves(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            self.assertFalse(console_token.running(state))
            with console_token.serving(state), console_token.serving(state):  # two consoles
                self.assertTrue(console_token.running(state))
            self.assertFalse(console_token.running(state))
            self.assertEqual(mode(state / console_token.TOKEN_DIR), console_token.DIR_MODE)

    def test_waiting_returns_at_once_when_none_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            told: list[bool] = []
            console_token.wait_free(Path(tmp), say=lambda: told.append(True))
            self.assertEqual(told, [])  # nothing to say: it did not wait
            self.assertFalse(console_token.running(Path(tmp)))  # and holds nothing afterwards

    def test_waiting_blocks_on_the_lock_until_the_console_that_runs_ends(self) -> None:
        """Synced on events, never on durations (CI flaked on a "returned within 1 s" check): the waiter says
        so once, is still waiting while the console serves, and goes on once it ends. That it goes on at once,
        not at a next poll, is that it took the lock with one blocking call after one refused try."""
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            holder = contextlib.ExitStack()
            holder.enter_context(console_token.serving(state, 8123))
            said = threading.Event()
            told: list[bool] = []

            def say() -> None:
                told.append(True)
                said.set()

            calls: list[int] = []
            real_flock = fcntl.flock

            def flock(fd: int, operation: int) -> None:
                if threading.current_thread() is waiter:
                    calls.append(operation)
                real_flock(fd, operation)

            waiter = threading.Thread(target=console_token.wait_free, args=(state, say))
            with mock.patch.object(fcntl, "flock", flock):
                waiter.start()
                self.assertTrue(said.wait(FAILSAFE))  # it found the console serving and said so
                self.assertTrue(waiter.is_alive())  # and waits while it serves (the lock is still held)
                holder.close()  # the hand-run console ends
                waiter.join(FAILSAFE)
            self.assertFalse(waiter.is_alive())
            self.assertEqual(calls, [fcntl.LOCK_EX | fcntl.LOCK_NB, fcntl.LOCK_EX])  # blocked on the lock
            self.assertEqual(told, [True])  # said once
            self.assertFalse(console_token.running(state))

    def test_the_port_is_kept_while_it_serves(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            self.assertIsNone(console_token.served_port(state))
            with console_token.serving(state, 8123):
                self.assertEqual(console_token.served_port(state), 8123)
            with console_token.serving(state, 9):  # a shorter one replaces it whole
                self.assertEqual(console_token.served_port(state), 9)

    def test_a_console_that_kept_no_port_has_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            with console_token.serving(state):
                self.assertIsNone(console_token.served_port(state))
            (state / console_token.TOKEN_DIR / console_token.RUNNING_LOCK).write_text("not a port\n")
            self.assertIsNone(console_token.served_port(state))
            (state / console_token.TOKEN_DIR / console_token.RUNNING_LOCK).write_text("99999\n")
            self.assertIsNone(console_token.served_port(state))


if __name__ == "__main__":
    unittest.main()
