"""`bosun context`'s "bosun version" section (lib/installed_version.py)."""

from __future__ import annotations

import contextlib
import dataclasses
import io
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import installed_version
import update_lookup
import update_run
import update_state
from installed_version import Facts
from update_run import Run
from update_state import UpdateState


V1, V2 = "1" * 40, "2" * 40
MOVED = f"{'1' * 12} -> {'2' * 12}"
STARTED, ENDED = "2026-12-14T08:26:05+00:00", "2026-12-14T08:27:31+00:00"


def at(iso: str) -> str:
    return f"{datetime.fromisoformat(iso).astimezone():%Y-%m-%d %H:%M:%S}"


def run(**fields: object) -> Run:
    return dataclasses.replace(Run(STARTED, 4242, 1.0, V1), **fields)  # type: ignore[arg-type]


def record(step: str, **fields: object) -> UpdateState:
    state = UpdateState("id", "/v/1", "/v/2", V1, V2, step, STARTED, 0)
    return dataclasses.replace(state, **fields)  # type: ignore[arg-type]


class LastUpdateTest(unittest.TestCase):
    def says(self, facts: Facts, *expected: str) -> None:
        line = installed_version.last_update(facts)
        for text in expected:
            self.assertIn(text, line)

    def test_an_update_that_installed_a_version(self) -> None:
        ended = run(ended_at=ENDED, to_commit=V2, line="Backup: ...")
        self.says(Facts(V2, ended), f"started {at(STARTED)}, ended {at(ENDED)}: installed {MOVED}")

    def test_an_update_that_failed_says_its_last_line(self) -> None:
        ended = run(ended_at=ENDED, exit_code=1, to_commit=V1, line="could not fetch main")
        self.says(Facts(V1, ended), f"ended {at(ENDED)}: failed: could not fetch main")

    def test_one_that_failed_after_it_installed_a_version_says_both(self) -> None:
        ended = run(ended_at=ENDED, exit_code=1, to_commit=V2, line="stopped")
        self.says(Facts(V2, ended), f"failed: stopped ({MOVED} was installed before that)")

    def test_an_update_that_had_nothing_to_do(self) -> None:
        ended = run(ended_at=ENDED, to_commit=V1, line="bosun is up to date (1111111).")
        self.says(Facts(V1, ended), "installed nothing: bosun is up to date (1111111).")

    def test_a_running_one_before_it_has_a_record_of_its_own(self) -> None:
        last = record("done")  # the update before it
        self.says(Facts(V1, run(), True, last), "still running: nothing switched yet")

    def test_a_running_one_that_switched_already(self) -> None:
        facts = Facts(V2, run(), True, record("agents"), record_runs=True)
        self.says(facts, f"still running (at step agents): {MOVED} is installed already")

    def test_one_that_was_killed(self) -> None:
        self.says(Facts(V1, run()), "failed: cut short", "nothing was switched")
        self.says(Facts(V2, run()), f"no longer running, but {MOVED} is installed")

    def test_an_update_an_older_bosun_ran(self) -> None:
        self.says(Facts(V2, record=record("done")), "end not recorded", f"installed {MOVED}")
        self.says(Facts(V1, record=record("restored", error="a check failed")), "failed: a check failed")
        self.says(Facts(V1, record=record("holding")), f"stopped at step holding ({MOVED})")

    def test_no_update_yet(self) -> None:
        self.assertEqual(installed_version.last_update(Facts(V1)), installed_version.NO_RUN)

    def test_the_windows_still_brought_along(self) -> None:
        lines = installed_version.update_lines(Facts(V2, run(ended_at=ENDED, to_commit=V2), owed=("a", "b")))
        self.assertEqual(lines[1:], ["- windows it still brings along: a, b"])

    def test_the_commits_not_installed(self) -> None:
        said = [installed_version.not_installed("main", count) for count in (0, 1, 3)]
        self.assertEqual(
            said,
            [
                "- not installed: nothing, origin/main has no newer commit",
                "- not installed: 1 commit on origin/main",
                "- not installed: 3 commits on origin/main",
            ],
        )


class SectionTest(unittest.TestCase):
    """The command, on a state folder and an install link of its own."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.state = self.tmp / "state"
        folder = self.tmp / "bosun-versions" / "v2"
        folder.mkdir(parents=True)
        (self.tmp / "bosun-versions" / "bosun.git").mkdir()
        self.link = self.tmp / "bosun"
        self.link.symlink_to(folder)
        for patch in (
            mock.patch.object(installed_version, "ROOT", folder),
            mock.patch.object(update_run, "installed_commit", return_value=V1),
            mock.patch.object(update_lookup, "commits_not_installed", return_value=("main", 2)),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def section(self) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(installed_version.main(["--state-dir", str(self.state)]), 0)
        return out.getvalue()

    def test_a_detached_update_still_running_with_an_empty_log(self) -> None:
        log = self.state / "logs" / "update.log"
        log.parent.mkdir(parents=True)
        log.touch()
        update_run.start(self.state, os.getpid())
        said = self.section()
        self.assertEqual(log.read_text(), "")
        self.assertIn(": nothing switched yet", said)
        self.assertIn("still running", said)
        self.assertNotIn("failed", said)

    def test_the_version_since_the_link_was_made_and_the_commits(self) -> None:
        os.utime(self.link, (1_797_000_000, 1_797_000_000), follow_symlinks=False)
        since = f"{datetime.fromtimestamp(1_797_000_000):%Y-%m-%d %H:%M:%S}"
        self.assertEqual(
            self.section().splitlines(),
            [
                f"- installed: {'1' * 12}, since {since}",
                installed_version.NO_RUN,
                "- not installed: 2 commits on origin/main",
            ],
        )

    def test_windows_left_to_the_check_in_loop(self) -> None:
        update_state.write(self.state, record("agents", pending=("exporter",)))
        self.assertIn("- windows it still brings along: exporter", self.section())

    def test_an_origin_that_cannot_be_reached(self) -> None:
        failed = update_lookup.LookupFailed("could not reach https://example.com/bosun.git")
        with mock.patch.object(update_lookup, "commits_not_installed", side_effect=failed):
            self.assertIn("- not installed: unknown (could not reach https://example.com", self.section())

    def test_a_checkout(self) -> None:
        with mock.patch.object(installed_version, "ROOT", self.tmp):
            said = self.section()
        self.assertIn(f"a checkout at {self.tmp}", said)
        self.assertIn("not looked up for a checkout", said)


if __name__ == "__main__":
    unittest.main()
