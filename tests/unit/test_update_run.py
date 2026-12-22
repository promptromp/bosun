"""lib/update_run.py: the last run of `bosun update`, when it started and how it ended."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import update_run


V1, V2 = "1" * 40, "2" * 40


class RunRecordTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "state"  # not there yet: a first run makes it
        self.at(V1)
        patch = mock.patch.dict(os.environ, {"BOSUN_STATE_DIR": str(self.state)})
        patch.start()
        self.addCleanup(patch.stop)

    def at(self, commit: str) -> None:
        """The version installed from now on."""
        patch = mock.patch.object(update_run, "installed_commit", return_value=commit)
        patch.start()
        self.addCleanup(patch.stop)

    def run_now(self) -> update_run.Run:
        run = update_run.read(self.state)
        assert run is not None
        return run

    def other_process(self) -> subprocess.Popen[bytes]:
        """A process that runs until its stdin closes."""
        other = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        self.addCleanup(other.wait)
        assert other.stdin is not None
        self.addCleanup(other.stdin.close)
        return other

    def test_a_run_starts_with_no_end(self) -> None:
        update_run.main(["start", "--pid", str(os.getpid())])
        run = self.run_now()
        self.assertEqual((run.pid, run.from_commit, run.ended_at), (os.getpid(), V1, ""))
        self.assertTrue(update_run.alive(run))

    def test_the_version_handed_over_to_keeps_the_start(self) -> None:
        update_run.start(self.state, os.getpid())
        first = self.run_now()
        self.at(V2)
        update_run.start(self.state, os.getpid())
        self.assertEqual(self.run_now(), first)

    def test_a_run_refused_while_another_goes_on_leaves_its_record(self) -> None:
        other = self.other_process()
        update_run.start(self.state, other.pid)
        first = self.run_now()
        update_run.start(self.state, os.getpid())
        update_run.closing(lambda: 1, lambda: "an update is running")
        self.assertEqual(self.run_now(), first)

    def test_a_run_that_was_killed_is_replaced_by_the_next(self) -> None:
        other = self.other_process()
        update_run.start(self.state, other.pid)
        other.kill()
        other.wait()
        self.assertFalse(update_run.alive(self.run_now()))
        update_run.start(self.state, os.getpid())
        self.assertEqual(self.run_now().pid, os.getpid())

    def test_the_end_says_the_status_the_version_and_the_last_line(self) -> None:
        update_run.start(self.state, os.getpid())
        self.at(V2)
        self.assertEqual(update_run.closing(lambda: 0, lambda: "Updated\n  in 9 s"), 0)
        run = self.run_now()
        self.assertEqual((run.exit_code, run.to_commit, run.line), (0, V2, "Updated in 9 s"))
        self.assertTrue(run.ended_at)

    def test_the_wrapper_says_what_stopped_it(self) -> None:
        update_run.start(self.state, os.getpid())
        update_run.main(["fail", "--pid", str(os.getpid()), "--line", "could not fetch main"])
        self.assertEqual((self.run_now().exit_code, self.run_now().line), (1, "could not fetch main"))

    def test_an_error_nobody_caught_ends_it_too(self) -> None:
        update_run.start(self.state, os.getpid())

        def broken() -> int:
            raise ValueError("no such step")

        with self.assertRaises(ValueError):
            update_run.closing(broken, lambda: "")
        self.assertEqual((self.run_now().exit_code, self.run_now().line), (1, "ValueError: no such step"))

    def test_a_run_never_started_records_no_end(self) -> None:
        self.assertEqual(update_run.closing(lambda: 0, lambda: "done"), 0)
        self.assertIsNone(update_run.read(self.state))

    def test_a_record_that_cannot_be_written_stops_nothing(self) -> None:
        update_run.start(self.state, os.getpid())
        with mock.patch.object(update_run, "_write", side_effect=PermissionError):
            self.assertEqual(update_run.closing(lambda: 0, lambda: "done"), 0)

    def test_a_file_that_is_no_record_reads_as_none(self) -> None:
        self.state.mkdir()
        for text in ("", "[]", "{}", '{"pid": "x"}', '{"pid": 1, "pid_started": 2.0, "started_at": ""}'):
            (self.state / update_run.STATE_FILE).write_text(text)
            self.assertIsNone(update_run.read(self.state), text)


if __name__ == "__main__":
    unittest.main()
