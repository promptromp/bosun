"""lib/morning_setup.py: bosun context's Morning setup section, from setup's record and the morning log."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import morning_setup
import setup_steps
import watchdog
from setup_steps import FAILED, OK, StepOutcome


TODAY = date(2026, 12, 17)
NOW = datetime(2026, 12, 17, 10, 30)
LOG = Path("/logs/morning-2026-12-17.log")
LOGIN_FAILED = StepOutcome(
    "aws:acme-dev",
    FAILED,
    "2026-12-17T08:05:09",
    what="aws profile acme-dev still invalid after sso login: no browser approval within 300s",
    fix="aws sso login --sso-session acme",
    needs_mac=True,
)
HEADER = "2026-12-17 08:00:00 [morning] === morning run (trigger=scheduled, session=work, dry_run={dry}) ==="
PROBLEMS = "2026-12-17 08:06:00 [morning] morning run finished with problems: {words} (log: /logs/x.log)"


def run_with(words: str) -> watchdog.MorningRun:
    run = watchdog.MorningRun(datetime(2026, 12, 17, 8, 0), "scheduled", "problems")
    run.problems = ["[setup] FAIL: a step", f"[morning] morning run finished with problems: {words} (log: x)"]
    return run


class SectionTest(unittest.TestCase):
    def test_nothing_failed_is_none(self) -> None:
        self.assertEqual(morning_setup.section({}, None, LOG, TODAY), ["(none)"])

    def test_a_failed_step_with_its_fix_and_that_it_needs_the_mac(self) -> None:
        lines = morning_setup.section({LOGIN_FAILED.key: LOGIN_FAILED}, None, LOG, TODAY)
        self.assertEqual(
            lines,
            [
                (
                    "- 08:05 aws profile acme-dev still invalid after sso login: no browser approval within"
                    " 300s | fix: aws sso login --sso-session acme; then 'bosun setup --dry-run' on the Mac"
                    " checks it again, which clears this line | needs the Mac: yes (a browser approval or"
                    " sign-in)"
                )
            ],
        )

    def test_a_sessions_file_that_cannot_be_read_comes_first_with_its_cause(self) -> None:
        line = morning_setup.sessions_line("/cfg/sessions.yml", "permission denied")
        lines = morning_setup.section({LOGIN_FAILED.key: LOGIN_FAILED}, None, LOG, TODAY, [line])
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("- bosun cannot read /cfg/sessions.yml "))
        self.assertIn(": permission denied | fix: ", lines[0])
        self.assertIn("'bosun doctor' on the Mac checks it again", lines[0])

    def test_a_step_that_succeeded_since_is_gone(self) -> None:
        ok = StepOutcome("aws:acme-dev", OK, "2026-12-17T09:10:00")
        self.assertEqual(morning_setup.section({ok.key: ok}, None, LOG, TODAY), ["(none)"])

    def test_a_step_with_no_fix_recorded_points_at_the_log_and_needs_no_mac(self) -> None:
        bare = StepOutcome("step:vpn", FAILED, "2026-12-17T08:01:00", what="vpn (exit 1)")
        [line] = morning_setup.section({bare.key: bare}, None, LOG, TODAY)
        self.assertIn("vpn (exit 1) | fix: (none recorded: see the setup log) | needs the Mac: no", line)

    def test_the_morning_runs_own_problems_but_setup(self) -> None:
        lines = morning_setup.section({}, run_with("network setup tmux"), LOG, TODAY)
        self.assertEqual(
            lines,
            [
                (
                    f"- 08:00 the morning run finished with problems: network tmux (its log: {LOG})"
                    " | fix: bosun morning --now runs it again | needs the Mac: no"
                )
            ],
        )

    def test_a_run_whose_only_problem_was_setup_adds_nothing_its_steps_do_not(self) -> None:
        self.assertEqual(morning_setup.section({}, run_with("setup"), LOG, TODAY), ["(none)"])

    def test_a_run_that_completed_adds_nothing(self) -> None:
        run = watchdog.MorningRun(datetime(2026, 12, 17, 8, 0), "scheduled", "complete")
        self.assertEqual(morning_setup.section({}, run, LOG, TODAY), ["(none)"])


class WorkdayTest(unittest.TestCase):
    def test_a_window_past_midnight_keeps_yesterdays_workday(self) -> None:
        late = datetime(2026, 12, 18, 0, 30)
        self.assertEqual(morning_setup.workday_of("MTWRF", "08:00", "01:00", late), TODAY)

    def test_settings_that_do_not_parse_are_today(self) -> None:
        self.assertEqual(morning_setup.workday_of("", "", "", NOW), TODAY)


class MainTest(unittest.TestCase):
    def test_it_reads_the_record_and_the_days_morning_log(self) -> None:
        base = Path(tempfile.mkdtemp())
        state, logs = base / "state", base / "logs"
        logs.mkdir()
        setup_steps.record(setup_steps.file_of(state, "work"), LOGIN_FAILED)
        dry = "\n".join([HEADER.format(dry=1), PROBLEMS.format(words="network")])
        real = "\n".join([HEADER.format(dry=0), PROBLEMS.format(words="setup tmux")])
        (logs / "morning-2026-12-17.log").write_text(f"{real}\n{dry}\n")
        argv = ["--state-dir", str(state), "--session", "work", "--log-dir", str(logs)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = morning_setup.main([*argv, "--days", "MTWRF", "--start", "08:00", "--until", "20:00"], NOW)
        lines = out.getvalue().splitlines()
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("- 08:05 aws profile acme-dev"))
        self.assertIn("the morning run finished with problems: tmux (its log: ", lines[1])


if __name__ == "__main__":
    unittest.main()
