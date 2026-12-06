"""lib/keep_awake.py: the record's reader, and the arithmetic of `bosun awake longer` and of a Start that
leaves a longer keep-awake alone."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import keep_awake


NOW = datetime(2026, 12, 6, 10, 25)


class ArithmeticTestCase(unittest.TestCase):
    def test_seconds_left(self) -> None:
        self.assertEqual(keep_awake.seconds_left(None, NOW), 0)
        self.assertEqual(keep_awake.seconds_left(NOW - timedelta(minutes=5), NOW), 0)
        self.assertEqual(keep_awake.seconds_left(NOW + timedelta(hours=2), NOW), 7200)

    def test_longer_from_now_when_none_is_held(self) -> None:
        self.assertEqual(keep_awake.longer_seconds(None, NOW, 60), 3600)
        self.assertEqual(keep_awake.longer_seconds(NOW - timedelta(hours=1), NOW, 60), 3600)

    def test_longer_moves_the_end_of_a_running_one(self) -> None:
        end = NOW.replace(hour=18, minute=0)
        self.assertEqual(keep_awake.longer_seconds(end, NOW, 120), int((end - NOW).total_seconds()) + 7200)

    def test_longer_refuses_nothing_and_days(self) -> None:
        for minutes in (0, -5, keep_awake.MAX_MINUTES + 1):
            with self.assertRaises(ValueError):
                keep_awake.longer_seconds(None, NOW, minutes)


class CommandTestCase(unittest.TestCase):
    def run_main(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            status = keep_awake.main(list(argv))
        return status, out.getvalue().strip()

    def test_no_record_is_no_keep_awake(self) -> None:
        with tempfile.TemporaryDirectory() as state:
            self.assertEqual(self.run_main("until", state, "acme"), (0, ""))
            self.assertEqual(self.run_main("left", state, "acme"), (0, "0"))
            self.assertEqual(self.run_main("longer", state, "acme", "30"), (0, "1800"))

    def test_a_live_record_is_read(self) -> None:
        with tempfile.TemporaryDirectory() as state:
            end = (datetime.now() + timedelta(hours=3)).replace(second=0, microsecond=0)
            record = {"until": end.isoformat(timespec="seconds"), "pid": os.getpid()}
            Path(state, "keep-awake-acme.json").write_text(json.dumps(record))
            with mock.patch.object(keep_awake, "is_caffeinate", return_value=True):
                status, until = self.run_main("until", state, "acme")
                left = int(self.run_main("left", state, "acme")[1])
            self.assertEqual(status, 0)
            self.assertEqual(datetime.fromisoformat(until).astimezone().replace(tzinfo=None), end)
            self.assertTrue(3 * 3600 - 120 < left <= 3 * 3600, left)

    def test_bad_arguments_are_usage_errors(self) -> None:
        with tempfile.TemporaryDirectory() as state:
            self.assertEqual(self.run_main("longer", state, "acme")[0], 2)
            self.assertEqual(self.run_main("left", state, "acme", "5")[0], 2)
            self.assertEqual(self.run_main("longer", state, "acme", "0")[0], 2)
            self.assertEqual(self.run_main("nope", state, "acme")[0], 2)


if __name__ == "__main__":
    unittest.main()
