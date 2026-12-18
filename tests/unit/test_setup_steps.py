"""lib/setup_steps.py: each setup step's last outcome, and which failed today and have not succeeded since."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import setup_steps
from setup_steps import FAILED, OK, StepOutcome


TODAY = date(2026, 12, 17)
LOGIN_FAILED = StepOutcome(
    "aws:acme-dev",
    FAILED,
    "2026-12-17T08:05:09",
    what="aws profile acme-dev still invalid after sso login: no browser approval within 300s",
    fix="aws sso login --sso-session acme",
    needs_mac=True,
)


class RecordTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.path = setup_steps.file_of(self.dir, "work")

    def test_an_outcome_is_kept_by_its_step(self) -> None:
        setup_steps.record(self.path, LOGIN_FAILED)
        self.assertEqual(setup_steps.read(self.path), {"aws:acme-dev": LOGIN_FAILED})
        self.assertEqual(self.path.name, "setup-steps-work.json")

    def test_a_later_ok_replaces_the_failure_and_leaves_other_steps(self) -> None:
        claude = StepOutcome("claude-login", FAILED, "2026-12-17T08:00:05", fix="/login", needs_mac=True)
        setup_steps.record(self.path, LOGIN_FAILED)
        setup_steps.record(self.path, claude)
        later = StepOutcome("aws:acme-dev", OK, "2026-12-17T08:56:35")
        setup_steps.record(self.path, later)
        self.assertEqual(setup_steps.read(self.path), {"aws:acme-dev": later, "claude-login": claude})

    def test_no_record_or_one_that_does_not_parse_is_empty(self) -> None:
        self.assertEqual(setup_steps.read(self.path), {})
        self.path.write_text("not json")
        self.assertEqual(setup_steps.read(self.path), {})
        self.path.write_text(json.dumps({"steps": {"a": {"outcome": "maybe"}, "b": "failed"}}))
        self.assertEqual(setup_steps.read(self.path), {})

    def test_the_command_line_records_with_the_time_and_never_fails(self) -> None:
        argv = ["record", "--state-dir", str(self.dir), "--session", "work", "--key", "aws:acme-dev"]
        code = setup_steps.main([*argv, "--outcome", "failed", "--needs-mac", "1", "--fix", "aws sso login"])
        self.assertEqual(code, 0)
        step = setup_steps.read(self.path)["aws:acme-dev"]
        self.assertEqual((step.outcome, step.fix, step.needs_mac), (FAILED, "aws sso login", True))
        self.assertIsNotNone(step.when)
        blocked = self.dir / "blocked"
        blocked.write_text("a file where the state folder should be")
        cut_short = ["record", "--state-dir", str(blocked), *argv[3:], "--outcome", "ok"]
        self.assertEqual(setup_steps.main(cut_short), 0)


class FailingTest(unittest.TestCase):
    def test_a_failure_of_today_is_listed(self) -> None:
        self.assertEqual(setup_steps.failing({LOGIN_FAILED.key: LOGIN_FAILED}, TODAY), [LOGIN_FAILED])

    def test_an_ok_or_a_failure_of_an_earlier_day_is_not(self) -> None:
        ok = StepOutcome("claude-login", OK, "2026-12-17T08:00:05")
        yesterday = StepOutcome("step:vpn", FAILED, "2026-12-16T08:00:05")
        self.assertEqual(setup_steps.failing({"a": ok, "b": yesterday}, TODAY), [])

    def test_a_failure_without_a_time_that_parses_is_left_out(self) -> None:
        self.assertEqual(setup_steps.failing({"a": StepOutcome("a", FAILED, "soon")}, TODAY), [])

    def test_oldest_first(self) -> None:
        later = StepOutcome("claude-login", FAILED, "2026-12-17T09:00:00")
        found = setup_steps.failing({"z": later, "a": LOGIN_FAILED}, TODAY)
        self.assertEqual(found, [LOGIN_FAILED, later])


if __name__ == "__main__":
    unittest.main()
