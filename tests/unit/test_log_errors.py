"""lib/log_errors.py: one alert for an error that lasts, its repeats, and the line when it stopped."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import log_errors


CAUSE = (
    "ERROR: could not read /cfg/sessions.yml: ruby, which reads it, was killed by signal 9 (KILL, exit 137)"
)
START = datetime(2026, 12, 24, 17, 0)
SCAN = timedelta(minutes=5)
QUIET = timedelta(minutes=60)


def line(at: datetime, text: str = CAUSE, command: str = "sessions") -> str:
    return f"{at:%Y-%m-%d %H:%M:%S} [{command}] {text}"


class ScansTest(unittest.TestCase):
    def setUp(self) -> None:
        self.known: dict[str, dict[str, Any]] = {}
        self.now = START
        self.keys: list[str] = []
        self.sent: list[str] = []  # the messages whose key is new, as the watchdog sends them

    def scan(self, *lines: tuple[str, str], full: tuple[str, ...] = (), after: timedelta = SCAN) -> list[str]:
        """The next scan, <after> the last; what it sends."""
        self.now += after
        scan = log_errors.after_scan(self.known, lines, self.now, QUIET, full)
        self.known = scan.episodes
        new = [said for said in scan.errors + scan.over if said.key not in self.keys]
        self.keys += [said.key for said in new]
        self.sent += [said.message for said in new]
        return [said.message for said in new]

    def failing(self, scans: int, **kwargs: Any) -> list[str]:
        """<scans> scans that each find the error again; what they sent."""
        sent = []
        for _ in range(scans):
            sent += self.scan(("sessions.log", line(self.now + timedelta(minutes=1))), **kwargs)
        return sent

    def quiet(self, scans: int, **kwargs: Any) -> list[str]:
        return [message for _ in range(scans) for message in self.scan(**kwargs)]

    def test_an_error_that_lasts_alerts_once(self) -> None:
        self.assertEqual(len(self.failing(40)), 1)
        self.assertIn(CAUSE, self.sent[0])

    def test_the_command_the_log_and_the_count_make_no_new_error(self) -> None:
        self.failing(1)
        at = self.now + timedelta(minutes=2)
        self.assertEqual(
            self.scan(("refresh.log", line(at, command="refresh")), ("launchd.err", line(at))), []
        )
        [episode] = self.known.values()
        self.assertEqual(episode["lines"], 3)
        self.assertEqual(episode["commands"], ("sessions", "refresh"))

    def test_another_text_is_another_error(self) -> None:
        sent = self.scan(("a.log", line(START)), ("a.log", line(START, "ERROR: no permission")))
        self.assertEqual(len(sent), 2)

    def test_it_repeats_after_four_hours_saying_since_when(self) -> None:
        self.failing(48)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.failing(48), self.sent[1:])
        self.assertEqual(len(self.sent), 2)
        self.assertIn("still logged in the bosun logs: 49 ERROR lines since 2026-12-24 17:01", self.sent[1])

    def test_one_line_when_it_stopped(self) -> None:
        self.failing(3)
        self.assertEqual(self.quiet(12), [])
        [over] = self.quiet(1)
        self.assertIn("stopped: this error has not been logged since 2026-12-24 17:11 (3 lines from", over)
        self.assertEqual(self.known, {})
        self.assertEqual(self.quiet(30), [])

    def test_back_after_it_stopped_it_alerts_again(self) -> None:
        self.failing(3)
        self.quiet(13)
        self.assertEqual(len(self.failing(3)), 1)

    def test_an_error_logged_once_gets_no_line_when_it_stops(self) -> None:
        self.failing(1)
        self.assertEqual(self.quiet(30), [])
        self.assertEqual(self.known, {})

    def test_time_nobody_watched_is_not_quiet(self) -> None:
        """The Mac slept: nothing ran that could have logged the error, so the hour starts over."""
        self.failing(3)
        self.quiet(6)
        self.assertEqual(self.quiet(1, after=timedelta(hours=9)), [])
        self.assertEqual(self.quiet(11), [])
        self.assertEqual(len(self.quiet(1)), 1)

    def test_a_log_that_holds_no_more_lines_does_not_say_it_stopped(self) -> None:
        self.failing(3)
        self.assertEqual(self.quiet(40, full=("sessions.log",)), [])
        self.assertEqual(self.quiet(12), [])
        self.assertEqual(len(self.quiet(1)), 1)

    def test_lines_read_again_come_to_the_same_keys(self) -> None:
        """An alert that could not go out: the next scan reads its lines again, with later ones."""
        first = ("a.log", line(START))
        later = ("a.log", line(START + timedelta(hours=2)))
        held = log_errors.after_scan({}, [first], START + SCAN, QUIET)
        read_again = log_errors.after_scan({}, [first, later], START + timedelta(hours=3), QUIET)
        self.assertEqual([said.key for said in held.errors], [said.key for said in read_again.errors])

    def test_the_state_comes_back_from_json(self) -> None:
        [episode] = log_errors.grouped([("a.log", line(START))]).values()
        data = {**episode.data(), "commands": ["sessions"], "logs": ["a.log"]}  # as JSON's lists
        self.assertEqual(log_errors.Episode.load(data), episode)

    def test_quiet_is_longer_than_the_check_ins_interval(self) -> None:
        self.assertEqual(log_errors.quiet_after(0), timedelta(minutes=60))
        self.assertEqual(log_errors.quiet_after(90), timedelta(minutes=180))

    def test_a_long_text_is_cut(self) -> None:
        [message] = self.scan(("a.log", line(START, "ERROR: " + "x" * 900)))
        self.assertLess(len(message), 400)


if __name__ == "__main__":
    unittest.main()
