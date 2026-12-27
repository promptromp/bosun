"""Unit tests for lib/watchdog.py: each check, the awake window, confirmation, de-duplication,
log offsets and the dry-run and status modes. Time is passed in; nothing sleeps."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agent_files
import app_release
import awake
import claude_state
import events
import login
import quit_state
import signals
import watchdog
from watchdog import CHECKS, Config, Facts, Inputs, WindowFact


MONDAY = date(2026, 1, 5)
TUESDAY = MONDAY + timedelta(days=1)
FRIDAY = MONDAY + timedelta(days=4)
SATURDAY = MONDAY + timedelta(days=5)
ORCH_PID = 101
REPO_PID = 102
FIVE_MINUTES = timedelta(minutes=5)


def at(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, time.fromisoformat(hhmm))


def ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


PERMISSION = {
    "session_id": "alpha-session",
    "hook_event_name": "PermissionRequest",
    "tool_name": "Bash",
    "tool_input": {"command": "make deploy"},
}


def add_signal(state_dir: Path, window: str, moment: datetime, payload: dict[str, Any]) -> None:
    """A hook signal recorded at local time <moment>."""
    line = signals.signal_from(payload, moment.astimezone(UTC))
    assert line is not None
    signals.append(state_dir, window, line, 1 << 20)


class WatchdogCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.tmp.name) / "state"
        self.log_dir = self.state_dir / "logs"
        self.log_dir.mkdir(parents=True)
        self.config = Config(
            state_dir=self.state_dir,
            log_dir=self.log_dir,
            session="main",
            orchestrator="orch",
            days="MTWRF",
            start=time(8, 0),
            wake_delay_minutes=1,
            awake_until=time(20, 0),
            grace_minutes=15,
            waiting_minutes=30,
            checkin_minutes=60,
            delegated_hours=8,
        )
        self.facts = Facts(
            session_exists=True,
            windows=(
                WindowFact("orch", ORCH_PID),
                WindowFact("alpha", REPO_PID),
                WindowFact("checkin", None),
            ),
            checkin_window=True,
            checkin_loop=True,
            morning_job_state="not running",
            morning_job_exit="0",
        )
        self.records: dict[int, dict[str, Any]] = {
            ORCH_PID: {"status": "idle", "statusUpdatedAt": ms(at(MONDAY, "07:00"))},
            REPO_PID: {"status": "busy", "statusUpdatedAt": ms(at(MONDAY, "07:00"))},
        }
        self.sent: list[str] = []
        self.dry_sent: list[str] = []
        self.sink_ok = True
        self.logged_in: bool | None = True

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def sink(self, message: str, dry_run: bool) -> bool:
        (self.dry_sent if dry_run else self.sent).append(message)
        return self.sink_ok

    def inputs(self, now: datetime, facts: Facts | None = None) -> Inputs:
        return Inputs(self.config, facts or self.facts, now, self.records.get, auth_status=self.auth_status)

    def auth_status(self, _claude_bin: str) -> claude_state.AuthStatus:
        return claude_state.AuthStatus(self.logged_in, "claude.ai")

    def watch(self, now: datetime, only: str | None = None, facts: Facts | None = None) -> list[str]:
        """One --once run; returns the alerts it sent."""
        before = len(self.sent)
        with redirect_stdout(io.StringIO()):
            watchdog.run_once(
                self.inputs(now, facts), watchdog.select_checks(only), only is None, sinks=(self.sink,)
            )
        return self.sent[before:]

    def runs(self, start: datetime, count: int, **kwargs: Any) -> list[str]:
        """<count> runs five minutes apart, like launchd; returns everything they sent."""
        sent = []
        for n in range(count):
            sent += self.watch(start + n * FIVE_MINUTES, **kwargs)
        return sent

    def state(self) -> dict[str, Any]:
        value: dict[str, Any] = json.loads((self.state_dir / watchdog.STATE_FILE).read_text())
        return value

    def morning_run(self, day: date, body: list[str] | None = None, **header: str) -> None:
        values = {"start": "08:01:05", "trigger": "launchd", "dry_run": "0", **header}
        run = f"trigger={values['trigger']}, session=main, dry_run={values['dry_run']}"
        lines = [
            f"{day} {values['start']} [morning] === morning run ({run}) ===",
            *(body if body is not None else [f"{day} 08:01:50 [morning] morning run complete"]),
        ]
        with (self.log_dir / f"morning-{day}.log").open("a") as fh:
            fh.write("\n".join(lines) + "\n")

    def append(self, name: str, *lines: str) -> None:
        with (self.log_dir / name).open("a") as fh:
            fh.write("".join(f"{line}\n" for line in lines))

    def waiting(self, pid: int, since: datetime) -> None:
        self.records[pid] = {"status": "waiting", "statusUpdatedAt": ms(since)}


class ScheduleTest(WatchdogCase):
    def test_awake_seconds_skip_nights_and_weekends(self) -> None:
        hours = watchdog.awake_seconds(self.config, at(FRIDAY, "18:00"), at(MONDAY + timedelta(7), "10:00"))
        self.assertEqual(hours / 3600, 4)

    def test_window_bounds(self) -> None:
        self.assertTrue(watchdog.in_awake_window(self.config, at(MONDAY, "08:00")))
        self.assertFalse(watchdog.in_awake_window(self.config, at(MONDAY, "20:00")))
        self.assertFalse(watchdog.in_awake_window(self.config, at(MONDAY, "07:59")))
        self.assertFalse(watchdog.in_awake_window(self.config, at(SATURDAY, "12:00")))

    def test_awake_until_at_or_before_the_start_means_midnight(self) -> None:
        config = replace(self.config, awake_until=time(0, 0))
        self.assertTrue(watchdog.in_awake_window(config, at(MONDAY, "23:59")))
        self.assertFalse(watchdog.in_awake_window(config, at(MONDAY + timedelta(1), "00:00")))

    def test_a_window_past_midnight_ends_the_next_morning(self) -> None:
        config = replace(self.config, awake_until=time(1, 0))
        tuesday = MONDAY + timedelta(1)
        self.assertTrue(watchdog.in_awake_window(config, at(MONDAY, "23:30")))
        self.assertTrue(watchdog.in_awake_window(config, at(tuesday, "00:59")))
        self.assertFalse(watchdog.in_awake_window(config, at(tuesday, "01:00")))
        self.assertFalse(watchdog.in_awake_window(config, at(tuesday, "07:59")))
        # Friday's window runs into Saturday; Saturday's own (unscheduled) does not exist.
        self.assertTrue(watchdog.in_awake_window(config, at(SATURDAY, "00:30")))
        self.assertFalse(watchdog.in_awake_window(config, at(SATURDAY + timedelta(1), "00:30")))
        # Monday 08:00 to Tuesday 01:00 is 17 awake hours.
        hours = watchdog.awake_seconds(config, at(MONDAY, "07:00"), at(tuesday, "07:00")) / 3600
        self.assertEqual(hours, 17)


class MorningMissingTest(WatchdogCase):
    def test_unscheduled_day_never_alerts(self) -> None:
        self.assertEqual(self.runs(at(SATURDAY, "09:00"), 4), [])

    def test_nothing_before_the_grace_period_ends(self) -> None:
        self.assertEqual(self.runs(at(MONDAY, "08:00"), 4), [])  # 08:00 to 08:15; due 08:16

    def test_a_morning_run_means_no_alert(self) -> None:
        self.morning_run(MONDAY)
        self.assertEqual(self.runs(at(MONDAY, "08:20"), 3), [])

    def test_missing_alerts_once_after_two_runs(self) -> None:
        self.assertEqual(self.watch(at(MONDAY, "08:20")), [])  # seen once: confirming
        sent = self.watch(at(MONDAY, "08:25"))
        self.assertEqual(len(sent), 1)
        self.assertIn("No morning run today: it was due at 08:01", sent[0])
        self.assertEqual(self.runs(at(MONDAY, "08:30"), 6), [])

    def test_the_next_day_alerts_again(self) -> None:
        self.runs(at(MONDAY, "08:20"), 2)
        sent = self.runs(at(TUESDAY, "08:20"), 3)
        self.assertEqual(len(sent), 1)

    def test_a_late_wake_that_runs_the_morning_job_does_not_alert(self) -> None:
        self.watch(at(MONDAY, "08:20"))  # seen once, then the Mac slept
        self.assertEqual(self.watch(at(MONDAY, "14:00")), [])  # long gap: observation starts over
        self.morning_run(MONDAY, start="14:00:04")
        self.assertEqual(self.runs(at(MONDAY, "14:05"), 3), [])

    def test_a_late_wake_without_a_morning_run_alerts_once(self) -> None:
        sent = self.runs(at(MONDAY, "14:00"), 6)
        self.assertEqual(len(sent), 1)
        self.assertIn("No morning run today", sent[0])

    def test_what_one_run_finds_goes_out_as_one_message(self) -> None:
        self.waiting(ORCH_PID, at(MONDAY, "07:00"))
        self.waiting(REPO_PID, at(MONDAY, "07:00"))
        # The Mac woke late: the missing run is seen for the first time, so the open prompts wait
        # one run for it and all three go out together.
        self.assertEqual(self.watch(at(MONDAY, "14:00")), [])
        sent = self.runs(at(MONDAY, "14:05"), 3)
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0].startswith("3 problems:\n- No morning run today"))
        self.assertIn("The alpha session has waited", sent[0])

    def test_a_ready_alert_waits_for_company_at_most_once(self) -> None:
        self.morning_run(MONDAY)
        self.waiting(ORCH_PID, at(MONDAY, "07:00"))
        dead = replace(self.facts, checkin_loop=False)
        self.assertEqual(self.watch(at(MONDAY, "10:00"), facts=dead), [])  # check-in loop: confirming
        sent = self.watch(at(MONDAY, "11:00"), facts=dead)  # a long gap: the loop is still confirming
        self.assertEqual(len(sent), 1)
        self.assertIn("The orch session has waited", sent[0])

    def test_outside_the_awake_window_nothing_alerts(self) -> None:
        self.assertEqual(self.runs(at(MONDAY, "20:00"), 6), [])

    def test_a_dry_run_does_not_count_as_a_morning_run(self) -> None:
        self.morning_run(MONDAY, dry_run="1")
        self.assertEqual(len(self.runs(at(MONDAY, "08:20"), 2)), 1)

    def installed(self, moment: datetime) -> None:
        (self.state_dir / watchdog.LOADED.format(role="morning")).write_text(f"{moment:%Y-%m-%d %H:%M:%S}\n")

    def test_set_up_after_the_start_time_owes_no_run_today(self) -> None:
        """Installed on a scheduled day after the start time: the morning job was not loaded at 08:00, so
        no alert today, and the gate says why; tomorrow's run is owed as usual."""
        self.installed(at(MONDAY, "14:00:30"))
        self.assertEqual(self.runs(at(MONDAY, "14:05"), 6), [])
        ctx = self.inputs(at(MONDAY, "14:10")).context(watchdog.State())
        self.assertIn("loaded at 14:00", watchdog.check_morning_missing(ctx).note)
        self.assertEqual(
            watchdog.session_gate_kind(ctx),
            (
                watchdog.GATE_NO_MORNING,
                "no morning run today: its launchd job was loaded at 14:00, after its time",
            ),
        )
        self.assertEqual(len(self.runs(at(TUESDAY, "08:20"), 2)), 1)

    def test_on_install_day_a_session_started_after_the_load_is_watched(self) -> None:
        """No run is owed today, but the wizard's Start (`bosun start`) made the session after the job was
        loaded: the session, check-in and orchestrator checks expect it from then on, and a crash alerts."""
        self.installed(at(MONDAY, "14:00"))
        (self.state_dir / "started-main").write_text(f"{MONDAY} 14:01:00\n")
        ctx = self.inputs(at(MONDAY, "14:10")).context(watchdog.State())
        self.assertIsNone(watchdog.session_gate_kind(ctx))
        self.assertEqual(watchdog.check_morning_missing(ctx).findings, [])  # still no run owed
        gone = Facts(morning_job_state="not running", morning_job_exit="0")
        sent = self.runs(at(MONDAY, "15:00"), 2, facts=gone)
        self.assertEqual(len(sent), 1)
        self.assertIn("tmux session 'main' is not running", sent[0])
        (self.state_dir / "started-main").write_text(f"{MONDAY} 13:59:00\n")  # before the load: not today's
        ctx = self.inputs(at(MONDAY, "14:10")).context(watchdog.State())
        self.assertEqual(watchdog.session_gate_kind(ctx)[0], watchdog.GATE_NO_MORNING)  # type: ignore[index]

    def test_set_up_after_the_start_time_but_before_the_run_is_due_is_not_starting(self) -> None:
        """At 08:05, between the start time and when the run is due: no run is coming today, so the gate is
        not "not due yet", which the menu would show as a run starting."""
        self.installed(at(MONDAY, "08:03"))
        ctx = self.inputs(at(MONDAY, "08:05")).context(watchdog.State())
        self.assertEqual(watchdog.session_gate_kind(ctx)[0], watchdog.GATE_NO_MORNING)  # type: ignore[index]

    def test_set_up_before_the_start_time_still_owes_the_run(self) -> None:
        self.installed(at(MONDAY, "07:59"))
        self.assertEqual(len(self.runs(at(MONDAY, "08:20"), 2)), 1)
        self.installed(at(TUESDAY, "23:00"))  # a stamp later than now (the clock moved back) owes it too
        self.assertEqual(len(self.runs(at(TUESDAY, "08:20"), 2)), 1)


class MorningFailedTest(WatchdogCase):
    def test_problems_alert_once_with_the_failing_step(self) -> None:
        self.morning_run(
            MONDAY,
            [
                f"{MONDAY} 08:06:20 [setup] FAIL: aws profile dev still invalid after sso login",
                f"{MONDAY} 08:06:20 [setup] setup finished with 1 failed step(s)",
                f"{MONDAY} 08:06:30 [morning] morning run finished with problems: setup (log: x)",
            ],
        )
        sent = self.watch(at(MONDAY, "08:10"))
        self.assertEqual(len(sent), 1)
        self.assertIn("reported problems: [setup] FAIL: aws profile dev still invalid", sent[0])
        self.assertEqual(self.runs(at(MONDAY, "08:15"), 3), [])

    def test_window_failures_alert_even_if_the_run_completed(self) -> None:
        self.morning_run(
            MONDAY,
            [
                f"{MONDAY} 08:01:30 [start] beta: directory /x does not exist; skipping the window",
                f"{MONDAY} 08:01:50 [morning] morning run complete",
            ],
        )
        self.assertIn("skipping the window", self.watch(at(MONDAY, "08:10"))[0])

    def test_a_later_dry_run_with_errors_is_ignored(self) -> None:
        self.morning_run(MONDAY)
        self.morning_run(
            MONDAY, [f"{MONDAY} 15:30:00 [refresh] ERROR: no tmux session"], start="15:30:00", dry_run="1"
        )
        self.assertEqual(self.runs(at(MONDAY, "15:35"), 3), [])

    def test_a_run_in_progress_does_not_alert(self) -> None:
        self.morning_run(MONDAY, [f"{MONDAY} 08:01:06 [morning] network is up"])
        running = replace(self.facts, morning_job_state="running")
        self.assertEqual(self.runs(at(MONDAY, "08:05"), 3, facts=running), [])

    def test_a_run_that_never_finishes_alerts(self) -> None:
        self.morning_run(MONDAY, [f"{MONDAY} 08:01:06 [morning] network is up"], trigger="manual")
        self.assertEqual(self.runs(at(MONDAY, "08:20"), 3), [])
        sent = self.runs(at(MONDAY, "08:50"), 3)
        self.assertEqual(len(sent), 1)
        self.assertIn("is still not done", sent[0])

    def test_a_run_that_skipped_for_a_quit_is_an_outcome(self) -> None:
        """The morning start paused (or a quit during the run): its end line says it was skipped, so after
        `bosun start` it is neither a run still going nor a failed one, and the session is expected again."""
        for line in (
            "morning run skipped: the morning start is paused (bosun quit at 17:02); start bosun to resume",
            "morning run skipped: bosun quit during the run, so it did not start bosun",
        ):
            with self.subTest(line=line):
                (self.log_dir / f"morning-{MONDAY}.log").unlink(missing_ok=True)
                self.morning_run(MONDAY, [f"{MONDAY} 08:01:06 [morning] {line}"])
                run = watchdog.last_real_run(self.log_dir / f"morning-{MONDAY}.log")
                self.assertEqual(run.outcome if run else None, "skipped")
                ctx = self.inputs(at(MONDAY, "10:10")).context(watchdog.State())
                self.assertEqual(
                    watchdog.check_morning_failed(ctx).note, "the 08:01 run was skipped: bosun was quit"
                )
                self.assertIsNone(watchdog.session_gate_kind(ctx))
        self.assertEqual(self.runs(at(MONDAY, "10:10"), 3), [])
        gone = Facts(morning_job_state="not running", morning_job_exit="0")
        self.assertEqual(len(self.runs(at(MONDAY, "11:00"), 3, facts=gone)), 1)  # session-missing alerts

    def test_a_launchd_run_that_crashed_alerts(self) -> None:
        self.morning_run(MONDAY, [f"{MONDAY} 08:01:06 [morning] network is up"])
        crashed = replace(self.facts, morning_job_exit="2")
        sent = self.runs(at(MONDAY, "08:05"), 2, facts=crashed)
        self.assertEqual(len(sent), 1)
        self.assertIn("exited with code 2 without finishing", sent[0])


class WaitingTest(WatchdogCase):
    def setUp(self) -> None:
        super().setUp()
        self.morning_run(MONDAY)

    def test_a_short_wait_does_not_alert(self) -> None:
        self.waiting(ORCH_PID, at(MONDAY, "09:40"))
        self.assertEqual(self.watch(at(MONDAY, "10:09")), [])

    def test_a_long_wait_alerts_once_per_prompt(self) -> None:
        self.waiting(ORCH_PID, at(MONDAY, "09:40"))
        sent = self.watch(at(MONDAY, "10:10"))
        self.assertEqual(len(sent), 1)
        self.assertIn("The orch session has waited 30 min", sent[0])
        self.assertIn("check-ins are paused", sent[0])
        self.assertEqual(self.runs(at(MONDAY, "10:15"), 6), [])
        self.waiting(ORCH_PID, at(MONDAY, "11:00"))  # answered, then a new prompt
        self.assertEqual(len(self.runs(at(MONDAY, "11:30"), 3)), 1)

    def test_busy_and_idle_windows_do_not_alert(self) -> None:
        self.assertEqual(self.runs(at(MONDAY, "10:00"), 3), [])

    def test_repo_windows_alert_too(self) -> None:
        self.waiting(REPO_PID, at(MONDAY, "09:00"))
        sent = self.watch(at(MONDAY, "10:00"))
        self.assertIn("The alpha session has waited 60 min", sent[0])
        self.assertIn("(bosun attach alpha, or Remote Control)", sent[0])
        self.assertFalse((self.state_dir / "alerted-alpha").exists())

    def test_a_prompt_the_check_in_loop_already_alerted_about_is_skipped(self) -> None:
        since = at(MONDAY, "09:00")
        self.waiting(ORCH_PID, since)
        (self.state_dir / "alerted-orch").write_text(f"{ORCH_PID}:{ms(since)}\n")
        self.assertEqual(self.watch(at(MONDAY, "10:00")), [])

    def test_an_alert_updates_the_check_in_loop_marker(self) -> None:
        since = at(MONDAY, "09:00")
        self.waiting(ORCH_PID, since)
        self.watch(at(MONDAY, "10:00"))
        self.assertEqual((self.state_dir / "alerted-orch").read_text(), f"{ORCH_PID}:{ms(since)}\n")

    def test_a_wait_overnight_alerts_when_the_window_opens(self) -> None:
        self.waiting(ORCH_PID, at(MONDAY, "19:50"))
        self.assertEqual(self.runs(at(MONDAY, "19:55"), 12), [])  # until 20:50
        self.morning_run(TUESDAY)
        sent = self.runs(at(TUESDAY, "08:02"), 3)
        self.assertEqual(len(sent), 1)
        self.assertIn("has waited 732 min", sent[0])

    def test_a_resolved_wait_does_not_alert(self) -> None:
        self.waiting(ORCH_PID, at(MONDAY, "06:00"))
        self.records[ORCH_PID] = {"status": "idle", "statusUpdatedAt": ms(at(MONDAY, "09:00"))}
        self.assertEqual(self.watch(at(MONDAY, "10:00")), [])

    def test_the_alert_says_what_the_window_was_asked(self) -> None:
        self.waiting(REPO_PID, at(MONDAY, "09:00"))
        self.records[REPO_PID]["sessionId"] = "alpha-session"
        add_signal(self.state_dir, "alpha", at(MONDAY, "09:00"), PERMISSION)
        sent = self.watch(at(MONDAY, "10:00"))
        self.assertIn("at a permission prompt or question (Bash: make deploy)", sent[0])

    def test_an_agents_own_dialog_is_named_as_one_with_no_question(self) -> None:
        self.waiting(REPO_PID, at(MONDAY, "09:00"))
        self.records[REPO_PID].update(sessionId="alpha-session", waitingFor=agent_files.OWN_DIALOG)
        add_signal(self.state_dir, "alpha", at(MONDAY, "09:00"), PERMISSION)
        sent = self.watch(at(MONDAY, "10:00"))
        self.assertIn(
            f"has waited 60 min at {agent_files.OWN_SCREENS[agent_files.OWN_DIALOG]} (bosun attach alpha",
            sent[0],
        )
        self.assertNotIn("make deploy", sent[0])

    def test_without_hook_signals_the_alert_has_no_question(self) -> None:
        self.config = replace(self.config, hook_signals=False)
        self.waiting(REPO_PID, at(MONDAY, "09:00"))
        self.records[REPO_PID]["sessionId"] = "alpha-session"
        add_signal(self.state_dir, "alpha", at(MONDAY, "09:00"), PERMISSION)
        self.assertNotIn("make deploy", self.watch(at(MONDAY, "10:00"))[0])

    def test_off_when_the_threshold_is_zero(self) -> None:
        self.config = replace(self.config, waiting_minutes=0)
        self.waiting(ORCH_PID, at(MONDAY, "06:00"))
        self.assertEqual(self.watch(at(MONDAY, "10:00")), [])


class LogErrorsTest(WatchdogCase):
    def setUp(self) -> None:
        super().setUp()
        self.morning_run(MONDAY)
        self.checkin = f"checkin-{MONDAY}.log"

    def error(self, text: str, command: str = "checkin") -> str:
        return f"{MONDAY} 09:00:00 [{command}] ERROR: {text}"

    def test_the_first_run_baselines_old_lines(self) -> None:
        self.append(self.checkin, self.error("old"))
        self.assertEqual(self.watch(at(MONDAY, "09:00")), [])
        self.assertIn(str(self.log_dir / self.checkin), self.state()["logs"])

    def test_new_errors_alert_once_in_one_message(self) -> None:
        self.watch(at(MONDAY, "09:00"))
        self.append(self.checkin, self.error("one"), f"{MONDAY} 09:01:00 [checkin] fine", self.error("two"))
        self.append("launchd.err", self.error("three", "morning"), self.error("four", "send"))
        sent = self.watch(at(MONDAY, "09:05"))
        self.assertEqual(len(sent), 1)
        self.assertIn("4 problems:", sent[0])
        self.assertIn(f"- new ERROR line in the bosun logs ({self.checkin}): [checkin] ERROR: one", sent[0])
        self.assertIn("(launchd.err): [send] ERROR: four", sent[0])
        self.assertEqual(self.runs(at(MONDAY, "09:10"), 3), [])

    def failing(self, start: datetime, runs: int) -> list[str]:
        """What <runs> runs from <start>, 5 minutes apart, send while each finds the same error again."""
        sent = []
        for index in range(runs):
            now = start + timedelta(minutes=5 * index)
            self.append(
                self.checkin, f"{now:%Y-%m-%d %H:%M:%S} [sessions] ERROR: could not read sessions.yml"
            )
            sent += self.watch(now)
        return sent

    def test_an_error_that_lasts_alerts_once_and_says_when_it_stopped(self) -> None:
        self.watch(at(MONDAY, "09:00"))
        [alert] = self.failing(at(MONDAY, "09:05"), 6)
        self.assertIn("[sessions] ERROR: could not read sessions.yml", alert)
        self.assertEqual(self.runs(at(MONDAY, "09:35"), 24), [])  # twice the check-ins' 60 minutes
        [over] = self.runs(at(MONDAY, "11:35"), 24)
        self.assertIn("stopped: this error has not been logged since 2026", over)

    def test_the_line_that_it_stopped_is_no_problem(self) -> None:
        """Sent once, but never listed among a check's findings (`--status`, the console)."""
        self.watch(at(MONDAY, "09:00"))
        self.failing(at(MONDAY, "09:05"), 6)
        self.runs(at(MONDAY, "09:35"), 24)
        inputs = self.inputs(at(MONDAY, "11:35"))
        log_check = watchdog.select_checks("log-errors")
        self.assertEqual(watchdog.status_data(inputs, log_check)["checks"][0]["findings"], [])
        self.assertIn("stopped: ", self.watch(at(MONDAY, "11:35"))[0])

    def test_a_log_at_its_days_cap_never_says_that_it_stopped(self) -> None:
        self.watch(at(MONDAY, "09:00"))
        self.failing(at(MONDAY, "09:05"), 6)
        self.append(
            self.checkin, f"{MONDAY} 09:31:00 this log is capped at 2097152 bytes for today; the rest"
        )
        self.assertEqual(self.runs(at(MONDAY, "09:35"), 40), [])

    def test_alert_and_watchdog_errors_never_alert(self) -> None:
        self.watch(at(MONDAY, "09:00"))
        self.append(self.checkin, self.error("not delivered", "alert"), self.error("x", "watchdog"))
        self.assertEqual(self.watch(at(MONDAY, "09:05")), [])

    def test_morning_logs_are_left_to_the_morning_checks(self) -> None:
        self.watch(at(MONDAY, "09:00"))
        self.append(f"morning-{MONDAY}.log", self.error("reported by morning-failed", "refresh"))
        self.assertEqual(self.watch(at(MONDAY, "09:05"), only="log-errors"), [])

    def test_a_replaced_file_is_read_from_the_start(self) -> None:
        self.append(self.checkin, *(f"{MONDAY} 08:00:00 [checkin] ok {n}" for n in range(20)))
        self.watch(at(MONDAY, "09:00"))
        (self.log_dir / self.checkin).unlink()
        self.append(self.checkin, self.error("after rotation"))
        self.assertIn("after rotation", self.watch(at(MONDAY, "09:05"))[0])

    def test_a_new_day_file_is_read_from_the_start(self) -> None:
        self.watch(at(MONDAY, "09:00"))
        self.morning_run(TUESDAY)
        self.append(f"checkin-{TUESDAY}.log", self.error("tuesday"))
        self.assertIn("tuesday", self.watch(at(TUESDAY, "09:00"))[0])

    def test_a_new_line_outside_the_awake_window_is_held_until_it_opens(self) -> None:
        """What the smoke suite asserted end to end: an ERROR line written in the evening is no alert then,
        the dry run saying the log-errors verdict is held until the awake window."""
        self.watch(at(MONDAY, "09:00"))
        self.append(self.checkin, f"{MONDAY} 21:00:00 [checkin] ERROR: late")
        with redirect_stdout(io.StringIO()) as out:
            watchdog.run_dry(self.inputs(at(MONDAY, "21:00")), CHECKS, sinks=(self.sink,))
        self.assertEqual(self.dry_sent, [])
        self.assertIn("log-errors: held until the awake window", out.getvalue())
        self.assertIn("ERROR: late", self.watch(at(TUESDAY, "08:30"), only="log-errors")[0])

    def test_a_partial_line_waits_until_it_is_complete(self) -> None:
        self.watch(at(MONDAY, "09:00"))
        with (self.log_dir / self.checkin).open("a") as fh:
            fh.write(self.error("half"))
        self.assertEqual(self.watch(at(MONDAY, "09:05")), [])
        self.append(self.checkin, " written")
        self.assertIn("half written", self.watch(at(MONDAY, "09:10"))[0])

    def test_lines_found_outside_the_window_alert_when_it_opens(self) -> None:
        self.watch(at(MONDAY, "09:00"))
        self.append(self.checkin, self.error("at night"))
        self.assertEqual(self.runs(at(MONDAY, "21:00"), 3), [])
        self.morning_run(TUESDAY)
        self.assertIn("at night", self.watch(at(TUESDAY, "08:00"))[0])

    def test_lines_held_for_a_finding_being_confirmed_go_out_with_it(self) -> None:
        # The session dies as the ERROR line is written: the run that sees both holds the log error until
        # session-missing is confirmed, and the next run reads the same lines again and sends both at once.
        gone = Facts(morning_job_state="not running", morning_job_exit="0")
        self.assertEqual(self.watch(at(MONDAY, "10:00")), [])
        self.append(self.checkin, self.error("something broke"))
        self.assertEqual(self.watch(at(MONDAY, "10:05"), facts=gone), [])
        sent = self.watch(at(MONDAY, "10:10"), facts=gone)
        self.assertEqual(len(sent), 1)
        self.assertIn("tmux session 'main' is not running", sent[0])
        self.assertIn("ERROR: something broke", sent[0])
        self.assertEqual(self.runs(at(MONDAY, "10:15"), 3, facts=gone), [])  # each once

    def test_a_new_line_while_held_goes_out_with_the_held_ones(self) -> None:
        gone = Facts(morning_job_state="not running", morning_job_exit="0")
        self.watch(at(MONDAY, "10:00"))
        self.append(self.checkin, self.error("first"))
        self.assertEqual(self.watch(at(MONDAY, "10:05"), facts=gone), [])
        self.append(self.checkin, self.error("second"))
        sent = self.runs(at(MONDAY, "10:10"), 4, facts=gone)
        self.assertEqual(len(sent), 1)
        self.assertIn("tmux session 'main' is not running", sent[0])
        self.assertIn("ERROR: first", sent[0])
        self.assertIn("ERROR: second", sent[0])


class SessionTest(WatchdogCase):
    def setUp(self) -> None:
        super().setUp()
        self.gone = Facts(morning_job_state="not running", morning_job_exit="0")

    def test_a_missing_session_alerts_once_after_two_runs(self) -> None:
        self.morning_run(MONDAY)
        self.assertEqual(self.watch(at(MONDAY, "10:00"), facts=self.gone), [])
        sent = self.runs(at(MONDAY, "10:05"), 4, facts=self.gone)
        self.assertEqual(len(sent), 1)
        self.assertIn("tmux session 'main' is not running", sent[0])
        self.assertNotIn("checkin", sent[0])  # no separate check-in alert without a session

    def test_a_session_you_stopped_today_does_not_alert(self) -> None:
        self.morning_run(MONDAY)
        (self.state_dir / "stopped-main").write_text(f"{MONDAY} 09:30:00\n")
        self.assertEqual(self.runs(at(MONDAY, "10:00"), 4, facts=self.gone), [])

    def test_a_session_bosun_was_quit_is_not_missing(self) -> None:
        # `bosun quit` is a gate like `bosun stop`: no session-missing while the quit record is there, also
        # when status, the console and --status ask (they judge by the same gate), not only the scheduled run
        self.morning_run(MONDAY)
        quit_state.write(self.state_dir, False, now=datetime(2026, 1, 5, 9, 30, tzinfo=UTC))
        self.assertEqual(self.runs(at(MONDAY, "10:00"), 4, facts=self.gone), [])
        quit_state.clear(self.state_dir)
        self.assertEqual(len(self.runs(at(MONDAY, "10:10"), 4, facts=self.gone)), 1)

    def test_a_stop_on_an_earlier_day_does_not_count(self) -> None:
        self.morning_run(TUESDAY)
        (self.state_dir / "stopped-main").write_text(f"{MONDAY} 19:30:00\n")
        self.assertEqual(len(self.runs(at(TUESDAY, "10:00"), 2, facts=self.gone)), 1)

    def test_no_session_alert_while_the_morning_run_is_going_or_missing(self) -> None:
        self.morning_run(MONDAY, [f"{MONDAY} 08:01:06 [morning] network is up"])
        running = replace(self.gone, morning_job_state="running")
        self.assertEqual(self.runs(at(MONDAY, "08:20"), 3, facts=running), [])

    def test_no_session_alert_after_the_awake_window(self) -> None:
        self.morning_run(MONDAY)
        self.assertEqual(self.runs(at(MONDAY, "20:00"), 3, facts=self.gone), [])


class PastMidnightTest(WatchdogCase):
    """An awake window that runs past midnight (BOSUN_AWAKE_UNTIL at or before the start): from 00:00 to its
    end the day is still the one the window began on: for the gate, the morning's due time, log and keys."""

    def setUp(self) -> None:
        super().setUp()
        self.config = replace(self.config, awake_until=time(1, 0))
        self.gone = Facts(morning_job_state="not running", morning_job_exit="0")

    def gate(self, now: datetime) -> tuple[str, str] | None:
        return watchdog.session_gate_kind(self.inputs(now, self.gone).context(watchdog.State()))

    def test_the_workday_is_the_day_the_window_began(self) -> None:
        def workday(now: datetime) -> date:
            return self.inputs(now).context(watchdog.State()).workday

        self.assertEqual(workday(at(TUESDAY, "00:30")), MONDAY)
        self.assertEqual(workday(at(TUESDAY, "01:00")), TUESDAY)  # the window is over
        self.assertEqual(workday(at(MONDAY, "23:30")), MONDAY)
        self.assertEqual(workday(at(SATURDAY, "00:30")), FRIDAY)

    def test_after_midnight_the_session_is_still_expected(self) -> None:
        self.morning_run(MONDAY)
        self.assertIsNone(self.gate(at(TUESDAY, "00:30")))  # not "not expected before 08:16" of Tuesday
        ctx = self.inputs(at(TUESDAY, "00:30")).context(watchdog.State())
        self.assertEqual(ctx.morning_log.name, f"morning-{MONDAY}.log")
        self.assertEqual(watchdog.check_morning_missing(ctx).note, "ran at 08:01 (launchd)")

    def test_a_crash_before_midnight_is_confirmed_after_it(self) -> None:
        self.morning_run(MONDAY)
        self.assertEqual(self.watch(at(MONDAY, "23:57"), facts=self.gone), [])  # seen once: confirming
        sent = self.watch(at(TUESDAY, "00:02"), facts=self.gone)
        self.assertEqual(len(sent), 1)
        self.assertIn("tmux session 'main' is not running", sent[0])
        self.assertIn(f"session-missing:{MONDAY}", self.state()["alerted"])

    def test_a_late_run_past_midnight_is_the_workday_s(self) -> None:
        """The Mac asleep all day, opened at 00:30 Tuesday: launchd runs the missed 08:00 job then, and `bosun
        morning` writes it in the workday's log (awake.py morning-log), which the watchdog reads: no false
        "No morning run today", and the session is expected."""
        name = awake.morning_log_name(awake.workday(self.config.awake, at(TUESDAY, "00:30")))
        self.assertEqual(name, f"morning-{MONDAY}.log")
        (self.log_dir / name).write_text(
            f"{TUESDAY} 00:30:00 [morning] === morning run (trigger=launchd, session=main, dry_run=0) ===\n"
            f"{TUESDAY} 00:32:00 [morning] morning run complete\n"
        )
        ctx = self.inputs(at(TUESDAY, "00:40")).context(watchdog.State())
        self.assertEqual(watchdog.check_morning_missing(ctx).findings, [])
        self.assertIsNone(watchdog.session_gate_kind(ctx))
        self.assertEqual(self.runs(at(TUESDAY, "00:40"), 2), [])

    def test_a_stop_before_or_after_midnight_counts_until_the_window_ends(self) -> None:
        self.morning_run(MONDAY)
        for stopped in (f"{MONDAY} 23:50:00", f"{TUESDAY} 00:10:00"):
            with self.subTest(stopped=stopped):
                (self.state_dir / "stopped-main").write_text(f"{stopped}\n")
                self.assertEqual(self.gate(at(TUESDAY, "00:30"))[0], watchdog.GATE_STOPPED)  # type: ignore[index]
        self.morning_run(TUESDAY)
        (self.state_dir / "stopped-main").write_text(f"{MONDAY} 23:50:00\n")
        self.assertIsNone(self.gate(at(TUESDAY, "10:00")))  # Monday's stop is over by Tuesday's window
        (self.state_dir / "stopped-main").write_text(f"{TUESDAY} 00:10:00\n")
        self.assertEqual(self.gate(at(TUESDAY, "10:00"))[0], watchdog.GATE_STOPPED)  # type: ignore[index]


class CheckinTest(WatchdogCase):
    def setUp(self) -> None:
        super().setUp()
        self.morning_run(MONDAY)

    def test_a_dead_check_in_loop_alerts_once(self) -> None:
        dead = replace(self.facts, checkin_loop=False)
        sent = self.runs(at(MONDAY, "10:00"), 4, facts=dead)
        self.assertEqual(len(sent), 1)
        self.assertIn("checkin window is not running the check-in loop", sent[0])

    def test_a_missing_checkin_window(self) -> None:
        gone = replace(self.facts, checkin_window=False, checkin_loop=False)
        self.assertIn("bosun refresh checkin", self.runs(at(MONDAY, "10:00"), 2, facts=gone)[0])

    def test_nothing_when_check_ins_are_off(self) -> None:
        self.config = replace(self.config, checkin_minutes=0)
        dead = replace(self.facts, checkin_loop=False)
        self.assertEqual(self.runs(at(MONDAY, "10:00"), 3, facts=dead), [])

    def test_a_dead_loop_alerts_when_events_run_without_check_ins(self) -> None:
        self.config = replace(
            self.config, checkin_minutes=0, events_enabled=True, events_without_checkins=True
        )
        dead = replace(self.facts, checkin_loop=False)
        sent = self.runs(at(MONDAY, "10:00"), 4, facts=dead)
        self.assertEqual(len(sent), 1)
        self.assertIn("the orchestrator gets no events", sent[0])

    def test_the_loop_is_wanted_only_with_check_ins_or_events_alone(self) -> None:
        for minutes, events_on, alone, wanted in (
            (60, False, False, True),
            (0, True, False, False),
            (0, False, True, False),
            (0, True, True, True),
        ):
            config = replace(
                self.config, checkin_minutes=minutes, events_enabled=events_on, events_without_checkins=alone
            )
            self.assertEqual(config.loop_wanted, wanted, (minutes, events_on, alone))
        self.assertFalse(replace(self.config, orchestrator="").loop_wanted)


class OrchestratorDownTest(WatchdogCase):
    def setUp(self) -> None:
        super().setUp()
        self.morning_run(MONDAY)
        self.restarts: list[str] = []
        self.down = replace(self.facts, windows=(WindowFact("orch", None), WindowFact("alpha", REPO_PID)))

    def restart(self, window: str) -> bool:
        self.restarts.append(window)
        return True

    def inputs(self, now: datetime, facts: Facts | None = None) -> Inputs:
        return replace(super().inputs(now, facts), restart=self.restart)

    def test_alerts_once_after_the_threshold_and_relaunches_once(self) -> None:
        self.assertEqual(self.runs(at(MONDAY, "10:00"), 3, facts=self.down), [])  # 10:00 to 10:10
        self.assertEqual(self.restarts, [])
        sent = self.runs(at(MONDAY, "10:15"), 4, facts=self.down)
        self.assertEqual(len(sent), 1)
        self.assertIn("orchestrator has been down for 15 min", sent[0])
        self.assertIn("no Claude runs in its window 'orch'", sent[0])
        self.assertIn("relaunching it once", sent[0])
        self.assertEqual(self.restarts, ["orch"])

    def test_a_missing_window_is_named(self) -> None:
        gone = replace(self.facts, windows=(WindowFact("alpha", REPO_PID),))
        sent = self.runs(at(MONDAY, "10:00"), 4, facts=gone)
        self.assertIn("its window 'orch' is missing", sent[0])

    def test_a_running_orchestrator_clears_the_outage(self) -> None:
        self.runs(at(MONDAY, "10:00"), 2, facts=self.down)
        self.assertIn("since", self.state()["orchestrator_down"])
        self.watch(at(MONDAY, "10:10"))
        self.assertEqual(self.state()["orchestrator_down"], {})
        # A new outage starts its own clock.
        self.assertEqual(self.runs(at(MONDAY, "11:00"), 3, facts=self.down), [])

    def test_without_restart_it_only_says_how(self) -> None:
        self.config = replace(self.config, orchestrator_restart=False)
        sent = self.runs(at(MONDAY, "10:00"), 5, facts=self.down)
        self.assertIn("start it with: bosun refresh orch", sent[0])
        self.assertEqual(self.restarts, [])

    def test_quiet_before_the_morning_run_and_when_off(self) -> None:
        self.assertEqual(
            self.runs(at(TUESDAY, "08:30"), 6, facts=self.down, only="orchestrator-down"), []
        )  # no Tuesday run
        self.config = replace(self.config, orchestrator_down_minutes=0)
        self.assertEqual(self.runs(at(MONDAY, "10:00"), 6, facts=self.down), [])
        self.assertEqual(self.restarts, [])


class LedgerStuckTest(WatchdogCase):
    def setUp(self) -> None:
        super().setUp()
        self.morning_run(MONDAY)

    def delegate(
        self,
        item_id: str,
        since: datetime,
        notes: list[datetime] | None = None,
        reports: list[datetime] | None = None,
        updates: list[datetime] | None = None,
        update_says: str = "more",
    ) -> None:
        history = [{"at": iso(since), "event": "transition", "from": "requested", "to": "delegated"}]
        history += [{"at": iso(note), "event": "note", "note": "x"} for note in notes or []]
        history += [{"at": iso(report), "event": "report", "note": "done"} for report in reports or []]
        history += [
            {"at": iso(update), "event": "update", "note": update_says, "window": "w"}
            for update in updates or []
        ]
        history.sort(key=lambda entry: entry["at"])
        item = {
            "id": item_id,
            "kind": "review-request",
            "state": "delegated",
            "created_at": iso(since - timedelta(hours=1)),
            "history": history,
        }
        path = self.state_dir / "ledger.json"
        ledger_data = json.loads(path.read_text()) if path.exists() else {"items": {}}
        ledger_data["items"][item_id] = item
        path.write_text(json.dumps(ledger_data))

    def test_an_item_delegated_for_a_working_day_alerts_once(self) -> None:
        self.delegate("review:o/r#1", at(MONDAY, "08:30"), notes=[at(MONDAY, "15:00")])
        self.assertEqual(self.watch(at(MONDAY, "16:00")), [])
        sent = self.watch(at(MONDAY, "16:30"))
        self.assertEqual(len(sent), 1)
        self.assertIn("review:o/r#1 has been delegated for 8 awake hours", sent[0])
        self.assertIn("with no report", sent[0])
        self.assertEqual(self.runs(at(MONDAY, "16:35"), 3), [])

    def test_a_session_that_reported_counts_from_its_report(self) -> None:
        self.delegate("review:o/r#4", at(MONDAY, "08:30"), reports=[at(MONDAY, "12:00")])
        self.assertEqual(self.watch(at(MONDAY, "16:30")), [])
        tuesday = MONDAY + timedelta(days=1)
        self.morning_run(tuesday)
        sent = self.watch(at(tuesday, "10:00"))
        self.assertEqual(len(sent), 1)
        self.assertIn("reported at Mon 12:00 and nothing has moved it on since", sent[0])

    def test_an_item_waiting_on_outreach_is_left_to_the_nudges(self) -> None:
        self.delegate("review:o/r#5", at(MONDAY, "08:30"))
        path = self.state_dir / "ledger.json"
        data = json.loads(path.read_text())
        data["items"]["out:review:o/r#5/1"] = {
            "id": "out:review:o/r#5/1",
            "kind": "outreach",
            "state": "sent",
            "created_at": iso(at(MONDAY, "09:00")),
            "fields": {"parent": "review:o/r#5"},
            "history": [],
        }
        path.write_text(json.dumps(data))
        self.assertEqual(self.watch(at(MONDAY, "18:00")), [])

    def produce(self, item_id: str, pr_states: list[str]) -> None:
        """Link <item_id> to one my-pr item per state, as `ledger link <task> produces <mypr>` does."""
        path = self.state_dir / "ledger.json"
        data = json.loads(path.read_text())
        links = []
        for number, state in enumerate(pr_states, start=1):
            pr_id = f"mypr:o/r#{100 + number}"
            data["items"][pr_id] = {
                "id": pr_id,
                "kind": "my-pr",
                "state": state,
                "created_at": iso(at(MONDAY, "09:00")),
                "history": [],
            }
            links.append({"at": iso(at(MONDAY, "09:00")), "id": pr_id, "rel": "produces"})
        data["items"][item_id]["links"] = links
        path.write_text(json.dumps(data))

    def test_a_reported_task_whose_prs_wait_on_review_is_left_to_the_nudges(self) -> None:
        self.delegate("task:2026-01-05/1", at(MONDAY, "08:30"), reports=[at(MONDAY, "09:00")])
        self.produce("task:2026-01-05/1", ["awaiting-review", "merged"])
        self.assertEqual(self.watch(at(MONDAY, "18:00")), [])

    def test_a_task_is_still_stuck_when_a_pr_is_not_waiting_on_reviewers(self) -> None:
        for item_id, pr_states, reports in [
            ("task:2026-01-05/2", ["awaiting-review", "addressing"], [at(MONDAY, "09:00")]),
            ("task:2026-01-05/3", ["merged"], [at(MONDAY, "09:00")]),
            ("task:2026-01-05/4", ["awaiting-review"], []),  # no report: the session may be stuck
        ]:
            with self.subTest(item_id=item_id):
                self.delegate(item_id, at(MONDAY, "08:30"), reports=reports)
                self.produce(item_id, pr_states)
                self.assertTrue(any(item_id in message for message in self.watch(at(MONDAY, "18:00"))))

    def test_an_update_after_the_report_restarts_the_clock(self) -> None:
        self.delegate(
            "review:o/r#6", at(MONDAY, "08:30"), reports=[at(MONDAY, "09:00")], updates=[at(MONDAY, "15:00")]
        )
        self.assertEqual(
            self.watch(at(MONDAY, "18:00")), []
        )  # 9 awake hours since the report, 3 since the update
        tuesday = MONDAY + timedelta(days=1)
        self.morning_run(tuesday)
        sent = self.watch(at(tuesday, "17:00"))
        self.assertEqual(len(sent), 1)
        self.assertIn("since Mon 15:00) with no report since its last hand-over", sent[0])

    def test_an_item_told_to_wait_does_not_alert(self) -> None:
        wait = (
            "PR #7 is merged. Wait for my go on Monday; no need to report before then. Main stays as it is."
        )
        order = "The runs have started. Wait for them, mark PR #7 ready once both pass, and report."
        for says, reports, alerts in (
            (wait, [], []),
            (order, [], []),
            ("Mark PR #7 ready and report once CI is green.", [], ["with no report"]),
            (wait, [at(MONDAY, "09:30")], ["reported at Mon 09:30 and nothing has moved it on since"]),
        ):
            with self.subTest(says=says, reports=reports):
                item_id = f"task:2026-01-05/{len(says)}{len(reports)}"
                self.delegate(
                    item_id,
                    at(MONDAY, "08:30"),
                    reports=reports,
                    updates=[at(MONDAY, "09:00")],
                    update_says=says,
                )
                sent = [m for m in self.watch(at(MONDAY, "18:00")) if item_id in m]
                self.assertEqual(len(sent), len(alerts), sent)
                for part in alerts:
                    self.assertIn(part, sent[0])

    def test_a_reported_task_whose_open_pr_is_approved_is_left_to_the_merge(self) -> None:
        self.delegate("task:2026-01-05/5", at(MONDAY, "08:30"), reports=[at(MONDAY, "09:00")])
        self.produce("task:2026-01-05/5", ["approved", "merged", "merged"])
        self.assertEqual(self.watch(at(MONDAY, "18:00")), [])

    def test_a_long_running_task_with_recent_updates_and_an_approved_pr_is_not_stuck(self) -> None:
        """The case that alerted falsely: delegated for days, last report two days ago, updates
        since, and its one open PR approved and being prepared for merge."""
        wednesday = MONDAY + timedelta(days=2)
        self.morning_run(wednesday)
        self.delegate(
            "task:2026-01-05/6",
            at(MONDAY, "08:30") - timedelta(days=7),
            reports=[at(MONDAY, "17:29")],
            updates=[at(wednesday, "08:15"), at(wednesday, "08:56")],
        )
        self.produce("task:2026-01-05/6", ["approved", "merged", "merged", "merged", "merged"])
        self.assertEqual(self.watch(at(wednesday, "11:00")), [])
        self.produce(
            "task:2026-01-05/6", ["addressing", "merged"]
        )  # not waiting on others: the updates still count
        self.assertEqual(self.watch(at(wednesday, "11:00")), [])

    def test_a_task_with_no_movement_since_its_report_still_alerts(self) -> None:
        self.delegate(
            "task:2026-01-05/7",
            at(MONDAY, "08:30"),
            reports=[at(MONDAY, "09:00")],
            updates=[at(MONDAY, "08:45")],
        )
        self.produce("task:2026-01-05/7", ["changes-requested"])
        sent = self.watch(at(MONDAY, "18:00"))
        self.assertTrue(
            any(
                "task:2026-01-05/7 has reported at Mon 09:00 and nothing has moved it on since" in m
                for m in sent
            )
        )

    def test_nights_and_weekends_do_not_count(self) -> None:
        self.delegate("review:o/r#2", at(FRIDAY, "17:00"))
        monday = MONDAY + timedelta(days=7)
        self.morning_run(monday)
        self.assertEqual(self.watch(at(monday, "12:00")), [])  # 3 + 4 awake hours

    def test_off_when_zero(self) -> None:
        self.config = replace(self.config, delegated_hours=0)
        self.delegate("review:o/r#3", at(MONDAY, "08:00") - timedelta(days=3))
        self.assertEqual(self.watch(at(MONDAY, "19:00")), [])


class LongShellTest(WatchdogCase):
    """A background command keeping a Claude window in "shell": its turn is over, the command runs."""

    NEW_PID = 103

    def setUp(self) -> None:
        super().setUp()
        self.morning_run(MONDAY)
        self.morning_run(TUESDAY)

    def status(self, pid: int, status: str, since: datetime) -> None:
        self.records[pid] = {"status": status, "statusUpdatedAt": ms(since)}

    def test_four_awake_hours_in_shell_warn_once(self) -> None:
        self.status(REPO_PID, "shell", at(MONDAY, "09:00"))
        self.assertEqual(self.watch(at(MONDAY, "12:55")), [])
        sent = self.watch(at(MONDAY, "13:00"))
        self.assertEqual(len(sent), 1)
        self.assertIn("A background command has kept alpha in shell for 4h", sent[0])
        self.assertIn("check it is still wanted", sent[0])
        self.assertEqual(self.runs(at(MONDAY, "13:05"), 3), [])

    def test_turns_in_between_do_not_end_the_episode(self) -> None:
        """A check-in or an event makes the orchestrator busy for a turn; the command still runs."""
        self.status(ORCH_PID, "shell", at(MONDAY, "09:00"))
        self.watch(at(MONDAY, "09:05"))
        self.status(ORCH_PID, "busy", at(MONDAY, "10:00"))
        self.watch(at(MONDAY, "10:01"))
        self.status(ORCH_PID, "shell", at(MONDAY, "10:02"))
        sent = self.watch(at(MONDAY, "13:00"))
        self.assertEqual(len(sent), 1)
        self.assertIn("kept orch in shell for 4h (awake hours, since Mon 09:00)", sent[0])

    def test_the_warning_names_what_is_still_running(self) -> None:
        self.status(REPO_PID, "shell", at(MONDAY, "09:00"))
        self.records[REPO_PID]["sessionId"] = "alpha-session"
        stop = {
            "session_id": "alpha-session",
            "hook_event_name": "Stop",
            "background_tasks": [{"type": "shell", "status": "running", "command": "make watch"}],
        }
        add_signal(self.state_dir, "alpha", at(MONDAY, "09:00"), stop)
        sent = self.watch(at(MONDAY, "13:00"))
        self.assertIn("(shell `make watch`)", sent[0])

    def test_idle_ends_the_episode_and_the_next_one_warns_again(self) -> None:
        self.status(REPO_PID, "shell", at(MONDAY, "08:30"))
        self.assertEqual(len(self.watch(at(MONDAY, "12:30"))), 1)
        self.status(REPO_PID, "idle", at(MONDAY, "12:40"))
        self.watch(at(MONDAY, "12:45"))
        self.assertNotIn("alpha", self.state()["shells"])
        self.status(REPO_PID, "shell", at(MONDAY, "13:00"))
        self.assertEqual(self.watch(at(MONDAY, "16:55")), [])
        self.assertEqual(len(self.watch(at(MONDAY, "17:00"))), 1)

    def test_a_new_claude_in_the_window_starts_over(self) -> None:
        self.status(REPO_PID, "shell", at(MONDAY, "08:30"))
        self.watch(at(MONDAY, "09:00"))
        facts = replace(self.facts, windows=(WindowFact("orch", ORCH_PID), WindowFact("alpha", self.NEW_PID)))
        self.status(self.NEW_PID, "shell", at(MONDAY, "11:00"))
        self.assertEqual(self.watch(at(MONDAY, "13:00"), facts=facts), [])

    def test_nights_do_not_count(self) -> None:
        self.status(REPO_PID, "shell", at(MONDAY, "18:00"))
        self.assertEqual(self.watch(at(TUESDAY, "09:30")), [])  # 2 + 1.5 awake hours
        self.assertEqual(len(self.watch(at(TUESDAY, "10:00"))), 1)

    def test_a_dry_run_records_no_episode_and_zero_turns_it_off(self) -> None:
        self.status(REPO_PID, "shell", at(MONDAY, "08:30"))
        with redirect_stdout(io.StringIO()):
            watchdog.run_dry(self.inputs(at(MONDAY, "13:00")), CHECKS, sinks=(self.sink,))
        self.assertFalse((self.state_dir / watchdog.STATE_FILE).exists())
        self.assertIn("kept alpha in shell", self.dry_sent[0])
        self.config = replace(self.config, long_shell_hours=0)
        self.assertEqual(self.watch(at(MONDAY, "13:00")), [])


class RunTest(WatchdogCase):
    def setUp(self) -> None:
        super().setUp()
        self.morning_run(MONDAY)

    def verdict(self, severity: str, message: str) -> watchdog.Verdict:
        check = watchdog.Check("x", severity, "", watchdog.check_waiting)
        return watchdog.Verdict(check, watchdog.Finding(f"x:{message}", message), watchdog.SEND)

    def test_many_problems_are_one_message_most_severe_first(self) -> None:
        verdicts = [self.verdict("warn", f"w{n}") for n in range(5)] + [self.verdict("error", "e")]
        message = watchdog.compose([*verdicts, self.verdict("warn", "w5")])
        self.assertTrue(message.startswith("7 problems:\n- e\n- w0"))
        self.assertIn("- and 2 more: bosun watchdog --status", message)

    def test_a_dry_run_sends_nothing_and_writes_no_state(self) -> None:
        self.waiting(ORCH_PID, at(MONDAY, "09:00"))
        with redirect_stdout(io.StringIO()) as out:
            watchdog.run_dry(self.inputs(at(MONDAY, "10:00")), CHECKS, sinks=(self.sink,))
        self.assertEqual(self.sent, [])
        self.assertEqual(len(self.dry_sent), 1)
        self.assertIn("waiting: alerts now", out.getvalue())
        self.assertEqual(sorted(p.name for p in self.state_dir.iterdir()), ["logs"])

    def test_a_dry_run_sees_what_the_real_run_will_send(self) -> None:
        self.waiting(ORCH_PID, at(MONDAY, "09:00"))
        with redirect_stdout(io.StringIO()):
            watchdog.run_dry(self.inputs(at(MONDAY, "10:00")), CHECKS, sinks=(self.sink,))
        self.assertEqual(self.watch(at(MONDAY, "10:00")), self.dry_sent)

    def test_only_runs_the_named_checks_and_leaves_the_rest_alone(self) -> None:
        self.waiting(ORCH_PID, at(MONDAY, "09:00"))
        self.assertEqual(len(self.watch(at(MONDAY, "10:00"), only="waiting")), 1)
        state = self.state()
        self.assertIsNone(state["last_run"])
        self.assertIsNone(state["logs"])
        self.assertEqual(self.watch(at(MONDAY, "10:05")), [])  # the full run shares the de-dup state

    def test_a_failed_delivery_is_not_retried(self) -> None:
        self.sink_ok = False
        self.waiting(ORCH_PID, at(MONDAY, "09:00"))
        with redirect_stdout(io.StringIO()):
            code = watchdog.run_once(self.inputs(at(MONDAY, "10:00")), CHECKS, True, sinks=(self.sink,))
        self.assertEqual(code, 1)
        self.assertEqual(self.watch(at(MONDAY, "10:05")), [])

    def test_status_lists_every_check(self) -> None:
        self.waiting(ORCH_PID, at(MONDAY, "09:00"))
        status = watchdog.render_status(self.inputs(at(MONDAY, "10:00")), CHECKS)
        for check in CHECKS:
            self.assertIn(f" {check.name} ", status)
        self.assertIn("WARN  waiting", status)
        self.assertIn("[alerts now]", status)
        self.assertFalse((self.state_dir / watchdog.STATE_FILE).exists())

    def test_status_as_data_reads_only(self) -> None:
        self.waiting(ORCH_PID, at(MONDAY, "09:00"))
        data = watchdog.status_data(self.inputs(at(MONDAY, "10:00")), CHECKS)
        self.assertEqual([c["name"] for c in data["checks"]], [c.name for c in CHECKS])
        waiting = next(c for c in data["checks"] if c["name"] == "waiting")
        self.assertEqual(waiting["severity"], "warn")
        self.assertEqual([f["decision"] for f in waiting["findings"]], ["alerts now"])
        self.assertTrue(data["in_window"])
        self.assertEqual((data["last_run"], data["last_alert"]), (None, None))
        self.assertFalse((self.state_dir / watchdog.STATE_FILE).exists())
        self.assertEqual((self.sent, self.dry_sent), ([], []))

    def test_unknown_checks_are_refused(self) -> None:
        with self.assertRaises(watchdog.ConfigError):
            watchdog.select_checks("waiting,nope")

    def test_old_alert_keys_are_pruned(self) -> None:
        self.waiting(ORCH_PID, at(MONDAY, "09:00"))
        self.watch(at(MONDAY, "10:00"))
        self.morning_run(MONDAY + timedelta(days=21))
        self.watch(at(MONDAY + timedelta(days=21), "10:00"))
        self.assertEqual(self.state()["alerted"], {})

    def test_a_corrupt_state_file_starts_afresh(self) -> None:
        (self.state_dir / watchdog.STATE_FILE).write_text("{")
        self.morning_run(MONDAY)
        self.assertEqual(self.watch(at(MONDAY, "10:00")), [])


class AppMissingTest(WatchdogCase):
    """app-missing: with BOSUN_MENU_APP=1, bosun.app is not in ~/Applications (moved to the Trash?)."""

    def setUp(self) -> None:
        super().setUp()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        patch = unittest.mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.config = replace(self.config, menu_app=True)
        self.morning_run(MONDAY)

    def put_the_app_there(self) -> None:
        app_release.app_path(self.home).mkdir(parents=True)

    def found(self) -> list[watchdog.Finding]:
        return watchdog.check_app_missing(
            self.inputs(at(MONDAY, "09:00")).context(watchdog.State.load(self.state_dir))
        ).findings

    def test_the_app_gone_is_a_warning_with_the_words_that_say_what_to_do(self) -> None:
        [finding] = self.found()
        self.assertEqual(finding.key, "app-missing")
        self.assertEqual(
            finding.message,
            "bosun.app is not in ~/Applications (moved to the Trash?); bosun still runs. "
            "`bosun uninstall` removes bosun; `bosun app install` brings the app back.",
        )
        [check] = [c for c in CHECKS if c.name == "app-missing"]
        self.assertEqual(check.severity, "warn")

    def test_the_app_there_is_nothing_to_say(self) -> None:
        self.put_the_app_there()
        self.assertEqual(self.found(), [])

    def test_without_the_menu_app_it_is_never_looked_for(self) -> None:
        self.config = replace(self.config, menu_app=False)
        self.assertEqual(self.found(), [])

    def test_it_alerts_once_and_again_after_the_app_was_back_and_gone(self) -> None:
        sent = self.runs(at(MONDAY, "09:00"), 3, only="app-missing")
        self.assertEqual(len(sent), 1)
        self.assertIn("bosun.app is not in ~/Applications", sent[0])
        self.put_the_app_there()
        self.assertEqual(self.watch(at(MONDAY, "09:20"), only="app-missing"), [])
        (app_release.app_path(self.home)).rmdir()
        self.assertEqual(len(self.runs(at(MONDAY, "09:25"), 2, only="app-missing")), 1)

    def test_the_setting_is_read_from_the_environment(self) -> None:
        env = InputsTest().env()
        self.assertFalse(Config.from_env(env).menu_app)
        self.assertTrue(Config.from_env({**env, "BOSUN_MENU_APP": "1"}).menu_app)
        self.assertFalse(Config.from_env({**env, "BOSUN_MENU_APP": "0"}).menu_app)


class InputsTest(unittest.TestCase):
    def env(self, **overrides: str) -> dict[str, str]:
        values = {
            "STATE_DIR": "/s",
            "LOG_DIR": "/s/logs",
            "SESSION_NAME": "main",
            "ORCHESTRATOR": "orch",
            "DAYS": "MTWRF",
            "START_TIME": "08:00",
            "WAKE_DELAY_MINUTES": "1",
            "AWAKE_UNTIL": "20:00",
            "WATCHDOG_GRACE_MINUTES": "15",
            "ALERT_WAITING_MINUTES": "30",
            "CHECKIN_MINUTES": "60",
            "WATCHDOG_DELEGATED_HOURS": "8",
            "LEARN_ENABLED": "0",
            "LEARN_AT": "18:30",
            "LEARN_TIMEOUT_MINUTES": "30",
            **overrides,
        }
        return {f"BOSUN_{k}": v for k, v in values.items()}

    def test_reads_the_settings(self) -> None:
        config = Config.from_env(self.env())
        self.assertEqual((config.start, config.grace_minutes), (time(8, 0), 15))

    def test_bad_settings_are_reported(self) -> None:
        for bad in ({"START_TIME": "8am"}, {"WATCHDOG_GRACE_MINUTES": "soon"}):
            with self.subTest(bad=bad), self.assertRaises(watchdog.ConfigError):
                Config.from_env(self.env(**bad))
        env = self.env()
        del env["BOSUN_DAYS"]
        with self.assertRaises(watchdog.ConfigError):
            Config.from_env(env)

    def test_now_can_be_injected(self) -> None:
        self.assertEqual(watchdog.current_time("2026-01-05 10:00"), at(MONDAY, "10:00"))
        self.assertEqual(
            watchdog.current_time(str(int(at(MONDAY, "10:00").timestamp()))), at(MONDAY, "10:00")
        )
        with self.assertRaises(watchdog.ConfigError):
            watchdog.current_time("tomorrow")

    def test_facts_from_json(self) -> None:
        facts = Facts.from_json(
            {
                "session_exists": True,
                "windows": [{"name": "a", "agent_pid": 5}, {"name": "b", "agent_pid": None}],
                "morning_job": {"state": "", "last_exit_code": ""},
            }
        )
        self.assertEqual(facts.windows, (WindowFact("a", 5), WindowFact("b", None)))

    def test_main_reports_a_usage_error_for_unknown_checks(self) -> None:
        with redirect_stdout(io.StringIO()), unittest.mock.patch.dict(os.environ, self.env()):
            err = io.StringIO()
            with unittest.mock.patch("sys.stderr", err):
                self.assertEqual(watchdog.main(["--only", "nope"]), 2)
        self.assertIn("unknown check", err.getvalue())


class TranscriptCase(WatchdogCase):
    """Windows whose Claude has a transcript (fictional ones), each with a normal reply first."""

    def setUp(self) -> None:
        super().setUp()
        self.morning_run(MONDAY)
        self.morning_run(TUESDAY)
        patch = unittest.mock.patch.object(claude_state, "PROJECTS_DIR", self.state_dir / "projects")
        patch.start()
        self.addCleanup(patch.stop)
        for pid, session in ((ORCH_PID, "orch-session"), (REPO_PID, "alpha-session")):
            self.records[pid].update(cwd="/work/invoice-exporter", sessionId=session)
            self.reply(pid, at(MONDAY, "08:30"))

    def transcript(self, pid: int) -> Path:
        return claude_state.transcript_path("/work/invoice-exporter", self.records[pid]["sessionId"])

    def add(self, pid: int, entry: dict[str, Any]) -> None:
        path = self.transcript(pid)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as fh:
            fh.write(json.dumps(entry) + "\n")

    def reply(self, pid: int, moment: datetime) -> None:
        message = {"model": "claude-model", "content": [{"type": "text", "text": "Checked in."}]}
        self.add(pid, {"type": "assistant", "timestamp": iso(moment), "message": message})

    def login_error(self, pid: int, moment: datetime) -> None:
        message = {"model": "<synthetic>", "content": [{"type": "text", "text": "Login expired"}]}
        entry = {"type": "assistant", "timestamp": iso(moment), "isApiErrorMessage": True, "message": message}
        self.add(pid, {**entry, "error": "authentication_failed"})

    def credit_error(self, pid: int, moment: datetime) -> None:
        """Claude Code 2.1.308's reply to every prompt while its API key's organization has no credit."""
        message = {"model": "<synthetic>", "content": [{"type": "text", "text": "Credit balance is too low"}]}
        entry = {"type": "assistant", "timestamp": iso(moment), "isApiErrorMessage": True, "message": message}
        self.add(pid, {**entry, "error": "billing_error", "apiErrorStatus": 400})


class LoginExpiredTest(TranscriptCase):
    """An expired or revoked Claude Code login."""

    def test_healthy_windows_do_not_alert(self) -> None:
        self.assertEqual(self.runs(at(MONDAY, "10:00"), 3, only="login-expired"), [])

    def test_login_errors_alert_once_per_outage(self) -> None:
        self.login_error(ORCH_PID, at(MONDAY, "09:00"))
        sent = self.watch(at(MONDAY, "09:05"), only="login-expired")
        self.assertEqual(len(sent), 1)
        self.assertIn("Claude Code needs a login: every prompt in orch (since", sent[0])
        self.login_error(ORCH_PID, at(MONDAY, "10:00"))
        self.login_error(REPO_PID, at(MONDAY, "10:01"))
        self.assertEqual(self.runs(at(MONDAY, "10:05"), 6, only="login-expired"), [])

    def test_it_clears_when_the_login_works_again_and_the_next_outage_alerts(self) -> None:
        self.login_error(ORCH_PID, at(MONDAY, "09:00"))
        self.watch(at(MONDAY, "09:05"), only="login-expired")
        self.reply(ORCH_PID, at(MONDAY, "09:30"))
        self.assertEqual(self.watch(at(MONDAY, "09:35"), only="login-expired"), [])
        self.assertNotIn("login-expired:outage", self.state()["alerted"])
        self.login_error(ORCH_PID, at(MONDAY, "11:00"))
        self.assertEqual(len(self.watch(at(MONDAY, "11:05"), only="login-expired")), 1)

    def test_a_repo_window_alone_alerts_too(self) -> None:
        self.login_error(REPO_PID, at(MONDAY, "09:00"))
        sent = self.watch(at(MONDAY, "09:05"), only="login-expired")
        self.assertIn("alpha (since", sent[0])

    def test_logged_out_alerts_without_any_failed_prompt(self) -> None:
        self.logged_in = False
        sent = self.watch(at(MONDAY, "09:05"), only="login-expired")
        self.assertIn("claude auth status: not logged in", sent[0])

    def test_a_failed_login_check_alerts(self) -> None:
        probe = login.Probe(
            at(MONDAY, "08:01").astimezone(UTC), "auth", "structured", "authentication_failed"
        )
        login.State(probe=probe.to_json()).save(self.state_dir)
        sent = self.watch(at(MONDAY, "09:05"), only="login-expired")
        self.assertIn("the login check at", sent[0])

    def test_an_unreadable_auth_status_alone_does_not_alert(self) -> None:
        self.logged_in = None
        self.assertEqual(self.watch(at(MONDAY, "09:05"), only="login-expired"), [])

    def test_an_outage_overnight_alerts_when_the_window_opens(self) -> None:
        self.login_error(ORCH_PID, at(MONDAY, "21:00"))
        self.assertEqual(self.runs(at(MONDAY, "21:05"), 6, only="login-expired"), [])
        sent = self.watch(at(TUESDAY, "08:05"), only="login-expired")
        self.assertEqual(len(sent), 1)

    def test_status_shows_it(self) -> None:
        self.login_error(ORCH_PID, at(MONDAY, "09:00"))
        text = watchdog.render_status(
            self.inputs(at(MONDAY, "09:05")), watchdog.select_checks("login-expired")
        )
        self.assertIn("FAIL  login-expired", text)

    def test_a_login_check_that_worked_clears_an_idle_window_and_the_next_outage_alerts(self) -> None:
        # Overnight both windows got a login error; in the morning a check-in's login check works and
        # the orchestrator replies, while alpha gets no prompt.
        self.login_error(ORCH_PID, at(MONDAY, "21:00"))
        self.login_error(REPO_PID, at(MONDAY, "21:05"))
        self.assertEqual(len(self.watch(at(TUESDAY, "08:05"), only="login-expired")), 1)
        worked = login.Probe(at(TUESDAY, "08:10").astimezone(UTC), claude_state.PROBE_OK)
        login.State(probe=worked.to_json()).save(self.state_dir)
        self.assertEqual(self.watch(at(TUESDAY, "08:15"), only="login-expired"), [])
        self.assertNotIn("login-expired:outage", self.state()["alerted"])
        self.login_error(ORCH_PID, at(TUESDAY, "11:00"))
        self.assertEqual(len(self.watch(at(TUESDAY, "11:05"), only="login-expired")), 1)

    def test_a_reply_in_another_window_clears_it(self) -> None:
        self.login_error(REPO_PID, at(MONDAY, "09:00"))
        self.reply(ORCH_PID, at(MONDAY, "09:30"))
        self.assertEqual(self.watch(at(MONDAY, "09:35"), only="login-expired"), [])

    def test_credit_errors_are_no_login_error(self) -> None:
        self.credit_error(ORCH_PID, at(MONDAY, "09:00"))
        self.assertEqual(self.watch(at(MONDAY, "09:05"), only="login-expired"), [])


class NoCreditTest(TranscriptCase):
    """A window whose every reply is "Credit balance too low"."""

    def test_healthy_windows_do_not_alert(self) -> None:
        self.assertEqual(self.runs(at(MONDAY, "10:00"), 3, only="no-credit"), [])

    def test_it_alerts_once_per_row_naming_the_window_and_what_to_do(self) -> None:
        self.credit_error(ORCH_PID, at(MONDAY, "09:00"))
        sent = self.watch(at(MONDAY, "09:05"), only="no-credit")
        self.assertEqual(len(sent), 1)
        since = login.shown(at(MONDAY, "09:00"))
        self.assertIn(f"orch: every prompt gets 'Credit balance too low' since {since}", sent[0])
        self.assertIn(
            "Add credit in the Console's billing, then tell the window to carry on (bosun send orch ...); or "
            "use your subscription: remove the API key (ANTHROPIC_API_KEY in your shell profile, or "
            "apiKeyHelper in ~/.claude/settings.json), restart the window (bosun refresh orch), then /login "
            "in it.",
            sent[0],
        )
        self.assertIn("bosun send orch", sent[0])
        self.credit_error(ORCH_PID, at(MONDAY, "10:00"))
        self.assertEqual(self.runs(at(MONDAY, "10:05"), 6, only="no-credit"), [])

    def test_the_finding_names_its_window(self) -> None:
        self.credit_error(REPO_PID, at(MONDAY, "09:00"))
        result = watchdog.check_no_credit(self.inputs(at(MONDAY, "09:05")).context(watchdog.State()))
        self.assertEqual([f.window for f in result.findings], ["alpha"])
        self.assertTrue(result.findings[0].key.startswith("no-credit:alpha:"))

    def test_a_normal_reply_ends_it_and_a_new_row_alerts_again(self) -> None:
        self.credit_error(ORCH_PID, at(MONDAY, "09:00"))
        self.watch(at(MONDAY, "09:05"), only="no-credit")
        self.reply(ORCH_PID, at(MONDAY, "09:30"))
        self.assertEqual(self.watch(at(MONDAY, "09:35"), only="no-credit"), [])
        self.credit_error(ORCH_PID, at(MONDAY, "11:00"))
        sent = self.watch(at(MONDAY, "11:05"), only="no-credit")
        self.assertEqual(len(sent), 1)
        self.assertIn(f"since {login.shown(at(MONDAY, '11:00'))}", sent[0])

    def test_a_reply_in_another_window_shows_that_credit_is_back(self) -> None:
        self.credit_error(REPO_PID, at(MONDAY, "09:00"))
        self.reply(ORCH_PID, at(MONDAY, "09:30"))
        self.assertEqual(self.watch(at(MONDAY, "09:35"), only="no-credit"), [])

    def test_a_login_check_that_worked_does_not(self) -> None:
        self.credit_error(REPO_PID, at(MONDAY, "09:00"))
        worked = login.Probe(at(MONDAY, "09:30").astimezone(UTC), claude_state.PROBE_OK)
        login.State(probe=worked.to_json()).save(self.state_dir)
        self.assertEqual(len(self.watch(at(MONDAY, "09:35"), only="no-credit")), 1)

    def test_credit_back_then_gone_again_alerts_again_from_its_new_first_error(self) -> None:
        self.credit_error(REPO_PID, at(MONDAY, "09:00"))
        self.assertEqual(len(self.watch(at(MONDAY, "09:05"), only="no-credit")), 1)
        self.reply(ORCH_PID, at(MONDAY, "09:30"))  # credit was added: another window works
        self.assertEqual(self.watch(at(MONDAY, "09:35"), only="no-credit"), [])
        self.credit_error(REPO_PID, at(MONDAY, "11:00"))  # and it ran out again
        sent = self.watch(at(MONDAY, "11:05"), only="no-credit")
        self.assertEqual(len(sent), 1)
        self.assertIn(
            f"alpha: every prompt gets 'Credit balance too low' since {login.shown(at(MONDAY, '11:00'))}",
            sent[0],
        )

    def test_login_errors_are_not_it(self) -> None:
        self.login_error(ORCH_PID, at(MONDAY, "09:00"))
        self.assertEqual(self.watch(at(MONDAY, "09:05"), only="no-credit"), [])

    def test_status_shows_it(self) -> None:
        self.credit_error(ORCH_PID, at(MONDAY, "09:00"))
        text = watchdog.render_status(self.inputs(at(MONDAY, "09:05")), watchdog.select_checks("no-credit"))
        self.assertIn("FAIL  no-credit        orch: every prompt gets 'Credit balance too low'", text)


class EventsHeldTest(TranscriptCase):
    """The events check while the check-in loop holds events back for the orchestrator's login."""

    def setUp(self) -> None:
        super().setUp()
        self.config = replace(self.config, events_enabled=True, events_interval_seconds=30)
        directory = events.events_dir(self.state_dir)
        directory.mkdir(parents=True)
        events.State(last_tick=iso(at(MONDAY, "09:00"))).save(directory)
        self.login_error(ORCH_PID, at(MONDAY, "09:01"))
        login.State(gated={"orch": iso(at(MONDAY, "09:01"))}).save(self.state_dir)

    def check(self, now: datetime) -> watchdog.Result:
        return watchdog.check_events(self.inputs(now).context(watchdog.State()))

    def test_no_stall_while_the_orchestrator_needs_a_login(self) -> None:
        result = self.check(at(MONDAY, "09:40"))
        self.assertEqual(result.findings, [])
        self.assertIn("holds events back while orch needs /login (since Mon 09:01", result.note)

    def test_a_gate_held_past_a_reply_in_another_window_is_a_stall(self) -> None:
        # The loop lets the gate go on the same signs; one that has not runs older code.
        self.reply(REPO_PID, at(MONDAY, "09:10"))
        [finding] = self.check(at(MONDAY, "09:40")).findings
        self.assertTrue(finding.key.startswith("events:stalled:"))
        self.assertIn("bosun refresh checkin", finding.message)


if __name__ == "__main__":
    unittest.main()


class SpendLimitTest(WatchdogCase):
    """A usage limit (spend limit) stops a window or its subagents (fictional transcripts)."""

    def setUp(self) -> None:
        super().setUp()
        self.morning_run(MONDAY)
        patch = unittest.mock.patch.object(claude_state, "PROJECTS_DIR", self.state_dir / "projects")
        patch.start()
        self.addCleanup(patch.stop)
        for pid, session in ((ORCH_PID, "orch-session"), (REPO_PID, "alpha-session")):
            self.records[pid].update(cwd="/work/invoice-exporter", sessionId=session)
            self.add(self.transcript(pid), self.reply(at(MONDAY, "08:30")))
        self.probes: list[str] = []
        self.probe_outcome = "usage-limit"
        self.prompts: list[tuple[str, str]] = []
        self.send_ok = True

    def transcript(self, pid: int) -> Path:
        return claude_state.transcript_path("/work/invoice-exporter", self.records[pid]["sessionId"])

    def subagent(self, pid: int) -> Path:
        transcript = self.transcript(pid)
        return transcript.parent / transcript.stem / "subagents" / "agent-a1.jsonl"

    def add(self, path: Path, entry: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as fh:
            fh.write(json.dumps(entry) + "\n")

    def reply(self, moment: datetime, **extra: Any) -> dict[str, Any]:
        message = {"model": "claude-model", "content": [{"type": "text", "text": "Done."}]}
        return {"type": "assistant", "timestamp": iso(moment), "message": message, **extra}

    def limit(self, moment: datetime, **extra: Any) -> dict[str, Any]:
        message = {"model": "<synthetic>", "content": [{"type": "text", "text": "Spend limit reached"}]}
        fields = {"isApiErrorMessage": True, "error": "rate_limit", "apiError": "usage_limit_reached"}
        return {"type": "assistant", "timestamp": iso(moment), "message": message, **fields, **extra}

    def hold(self, item_id: str, window: str) -> None:
        item = {"id": item_id, "kind": "task", "state": "delegated", "delegation": {"window": window}}
        path = self.state_dir / "ledger.json"
        data = json.loads(path.read_text()) if path.exists() else {"items": {}}
        data["items"][item_id] = item
        path.write_text(json.dumps(data))

    def probe(self, _claude_bin: str) -> claude_state.ProbeResult:
        self.probes.append(self.probe_outcome)
        outcome = claude_state.PROBE_OK if self.probe_outcome == "ok" else self.probe_outcome
        return claude_state.ProbeResult(outcome)

    def send(self, window: str, prompt: str) -> bool:
        self.prompts.append((window, prompt))
        return self.send_ok

    def inputs(self, now: datetime, facts: Facts | None = None) -> Inputs:
        return replace(super().inputs(now, facts), probe=self.probe, send=self.send)

    def test_a_stopped_window_alerts_once_with_the_items_it_holds(self) -> None:
        self.hold("task:2026-01-05/1", "alpha")
        self.add(self.transcript(REPO_PID), self.limit(at(MONDAY, "09:00")))
        sent = self.watch(at(MONDAY, "09:05"), only="spend-limit")
        self.assertEqual(len(sent), 1)
        self.assertIn("alpha: it stopped on a usage limit (spend limit) at Mon 09:00", sent[0])
        self.assertIn("it holds task:2026-01-05/1", sent[0])
        self.add(self.transcript(REPO_PID), self.limit(at(MONDAY, "09:20")))
        self.assertEqual(self.runs(at(MONDAY, "09:25"), 3, only="spend-limit"), [])

    def test_a_stop_only_the_hook_saw_alerts(self) -> None:
        failure = {
            "session_id": "alpha-session",
            "hook_event_name": "StopFailure",
            "error": "rate_limit",
            "last_assistant_message": "You've hit your individual spend limit",
        }
        add_signal(self.state_dir, "alpha", at(MONDAY, "09:00"), failure)
        sent = self.watch(at(MONDAY, "09:05"), only="spend-limit")
        self.assertIn("alpha: it stopped on a usage limit (spend limit) at Mon 09:00", sent[0])
        stop = {"session_id": "alpha-session", "hook_event_name": "Stop", "background_tasks": []}
        add_signal(self.state_dir, "alpha", at(MONDAY, "09:30"), stop)
        self.assertEqual(watchdog.check_spend_limit(self.context(at(MONDAY, "09:35"))).findings, [])

    def test_a_short_rate_limit_is_not_a_stop(self) -> None:
        self.add(self.transcript(REPO_PID), self.limit(at(MONDAY, "09:00"), apiError=None))
        self.assertEqual(self.watch(at(MONDAY, "09:05"), only="spend-limit"), [])

    def test_a_stopped_subagent_alerts_and_an_old_one_does_not(self) -> None:
        self.add(self.subagent(REPO_PID), {**self.limit(at(MONDAY, "09:00")), "isSidechain": True})
        sent = self.watch(at(MONDAY, "09:05"), only="spend-limit")
        self.assertIn("alpha: 1 of its subagent(s) stopped on a usage limit", sent[0])
        old = (at(MONDAY, "09:05") - timedelta(hours=watchdog.SUBAGENT_HOURS + 1)).timestamp()
        os.utime(self.subagent(REPO_PID), (old, old))
        self.assertEqual(watchdog.check_spend_limit(self.context(at(MONDAY, "09:10"))).findings, [])

    def context(self, now: datetime) -> watchdog.Context:
        return self.inputs(now).context(watchdog.State.load(self.state_dir))

    def test_the_window_is_asked_to_resume_once_the_probe_works(self) -> None:
        self.add(self.transcript(REPO_PID), self.limit(at(MONDAY, "09:00")))
        self.watch(at(MONDAY, "09:05"))
        self.assertEqual((self.probes, self.prompts), (["usage-limit"], []))
        self.watch(at(MONDAY, "09:10"))
        self.assertEqual(len(self.probes), 1)  # at most every LIMIT_PROBE_MINUTES
        self.probe_outcome = "ok"
        self.watch(at(MONDAY, "09:40"))
        self.assertEqual(self.prompts, [("alpha", watchdog.RESUME_PROMPT)])
        self.add(self.transcript(REPO_PID), self.limit(at(MONDAY, "09:00")))
        self.watch(at(MONDAY, "09:45"))
        self.assertEqual(len(self.prompts), 1)  # asked once: it has not replied yet
        self.add(self.transcript(REPO_PID), self.limit(at(MONDAY, "09:50")))  # it failed again
        self.probe_outcome = "usage-limit"
        self.watch(at(MONDAY, "10:15"))
        self.assertEqual((len(self.prompts), self.probes[-1]), (1, "usage-limit"))
        self.probe_outcome = "ok"
        self.watch(at(MONDAY, "10:45"))
        self.assertEqual(len(self.prompts), 2)  # a newer working probe, after the newer failure

    def test_a_normal_reply_ends_the_stop_and_resumes_it_without_a_probe(self) -> None:
        self.probe_outcome = "usage-limit"
        self.add(self.transcript(REPO_PID), self.limit(at(MONDAY, "09:00")))
        self.watch(at(MONDAY, "09:05"))
        self.add(self.transcript(REPO_PID), self.reply(at(MONDAY, "09:20")))
        self.watch(at(MONDAY, "09:25"))
        self.assertEqual(self.prompts, [("alpha", watchdog.RESUME_PROMPT)])
        self.assertEqual(self.probes, ["usage-limit"])
        self.assertEqual(self.state()["limits"], {})

    def test_a_failed_send_is_retried_and_a_restarted_claude_is_left_to_its_drain_prompt(self) -> None:
        self.add(self.transcript(REPO_PID), self.limit(at(MONDAY, "09:00")))
        self.watch(at(MONDAY, "09:05"))
        self.add(self.transcript(REPO_PID), self.reply(at(MONDAY, "09:20")))
        self.send_ok = False
        self.watch(at(MONDAY, "09:25"))
        self.assertIn("alpha", self.state()["limits"])
        restarted = Facts(**{**self.facts.__dict__, "windows": (WindowFact("alpha", 999),)})
        self.watch(at(MONDAY, "09:30"), facts=restarted)
        self.assertEqual(self.state()["limits"], {})
        self.assertEqual(len(self.prompts), 1)

    def test_a_probe_that_could_not_tell_says_why_in_the_log(self) -> None:
        reason = "/Users/me/.claude/plugins/installed_plugins.json does not parse, so bosun cannot tell which"
        state = watchdog.State(limits={"alpha": {"stopped": True, "since": "2026-01-05 09:00:00"}})
        lines = []
        for result in (
            claude_state.ProbeResult("unknown", code=reason),
            claude_state.ProbeResult("ok", code="x"),
        ):

            def answer(_bin: str, result: claude_state.ProbeResult = result) -> claude_state.ProbeResult:
                return result

            out = io.StringIO()
            with redirect_stdout(out):
                watchdog.probe_if_due(replace(self.inputs(at(MONDAY, "09:05")), probe=answer), state)
            lines.append(out.getvalue().split("[watchdog] ", 1)[-1].strip())
        self.assertEqual(lines, [f"usage-limit probe: unknown ({reason})", "usage-limit probe: ok"])

    def test_dry_run_and_status_make_no_probe_and_send_nothing(self) -> None:
        self.add(self.transcript(REPO_PID), self.limit(at(MONDAY, "09:00")))
        self.watch(at(MONDAY, "09:05"))
        out = io.StringIO()
        with redirect_stdout(out):
            watchdog.run_dry(self.inputs(at(MONDAY, "09:40")), CHECKS, sinks=(self.sink,))
        self.assertIn("dry-run: spend-limit: alpha: still stopped; a run would probe", out.getvalue())
        status = watchdog.render_status(self.inputs(at(MONDAY, "09:40")), CHECKS)
        self.assertIn("spend-limit", status)
        self.assertEqual((len(self.probes), self.prompts), (1, []))


class OverheadChecksTest(WatchdogCase):
    """context-size (a conversation that stays long) and overhead-share (from the Impact snapshot)."""

    def setUp(self) -> None:
        super().setUp()
        self.morning_run(MONDAY)
        self.morning_run(TUESDAY)
        patch = unittest.mock.patch.object(claude_state, "PROJECTS_DIR", self.state_dir / "projects")
        patch.start()
        self.addCleanup(patch.stop)
        self.records[REPO_PID].update(cwd="/work/invoice-exporter", sessionId="alpha-session")
        self.path = claude_state.transcript_path("/work/invoice-exporter", "alpha-session")
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def reply(self, moment: datetime, context: int) -> None:
        usage = {"input_tokens": 1000, "cache_read_input_tokens": context - 1000, "output_tokens": 50}
        entry = {"type": "assistant", "timestamp": iso(moment), "message": {"model": "m", "usage": usage}}
        with self.path.open("a") as fh:
            fh.write(json.dumps(entry) + "\n")

    def test_a_long_conversation_for_a_day_warns_once(self) -> None:
        self.reply(at(MONDAY, "08:00"), 120_000)
        self.reply(at(MONDAY, "08:30"), 320_000)
        self.reply(at(MONDAY, "17:00"), 350_000)
        self.assertEqual(self.watch(at(MONDAY, "18:00"), only="context-size"), [])  # not a day yet
        self.reply(at(TUESDAY, "09:00"), 380_000)
        sent = self.watch(at(TUESDAY, "09:05"), only="context-size")
        self.assertEqual(len(sent), 1)
        self.assertIn("the alpha window's conversation has re-read 380k tokens a turn for 25 h", sent[0])
        self.assertEqual(self.watch(at(TUESDAY, "09:10"), only="context-size"), [])

    def test_a_compacted_conversation_starts_over(self) -> None:
        self.reply(at(MONDAY, "08:30"), 320_000)
        self.reply(at(TUESDAY, "08:00"), 60_000)  # after /compact
        self.reply(at(TUESDAY, "09:00"), 310_000)
        self.assertEqual(self.watch(at(TUESDAY, "09:05"), only="context-size"), [])

    def snapshot(self, collected: datetime, work: int, overhead: int) -> None:
        def bucket(cache_read: int) -> dict[str, Any]:
            usage = {"claude-opus-5-5": {"input": 0, "output": 0, "cache_write": 0, "cache_read": cache_read}}
            return {"turns": 1, "usage": usage, "contexts": [100_000]}

        row = {
            "window": "orch",
            "day": (collected.date() - timedelta(days=1)).isoformat(),
            "triggers": {"work": bucket(work), "check-in": bucket(overhead)},
        }
        (self.state_dir / "impact").mkdir(exist_ok=True)
        data = {"collected_at": iso(collected), "activity": [row], "guardrails": [], "settings": {}}
        (self.state_dir / "impact" / "snapshot.json").write_text(json.dumps(data))

    def test_overhead_over_the_share_warns_once_a_week(self) -> None:
        self.assertEqual(self.watch(at(TUESDAY, "09:00"), only="overhead-share"), [])  # no snapshot
        self.snapshot(at(TUESDAY, "08:00"), work=1_000_000, overhead=3_000_000)
        sent = self.watch(at(TUESDAY, "09:05"), only="overhead-share")
        self.assertEqual(len(sent), 1)
        self.assertIn(
            "bosun's own turns (check-ins, events, notifications, resumes) cost 75% of the last 7 days",
            sent[0],
        )
        self.assertEqual(self.watch(at(TUESDAY, "09:10"), only="overhead-share"), [])

    def test_overhead_under_the_share_or_a_stale_snapshot_is_quiet(self) -> None:
        self.snapshot(at(TUESDAY, "08:00"), work=3_000_000, overhead=1_000_000)
        self.assertEqual(self.watch(at(TUESDAY, "09:05"), only="overhead-share"), [])
        self.snapshot(at(MONDAY, "08:00") - timedelta(days=5), work=1_000_000, overhead=3_000_000)
        result = watchdog.check_overhead_share(
            self.inputs(at(TUESDAY, "09:10")).context(watchdog.State.load(self.state_dir))
        )
        self.assertIn("over 3 days old", result.note)


class AcknowledgeTest(WatchdogCase):
    """A clear (`bosun status --clear`) acknowledges a clearable finding by key (a warning's, or one about
    something that is over): status_data marks it, a full run forgets it once the finding is gone, so the next
    time it comes back it shows again, and one that is over shows again once it happens again."""

    def finding(self, name: str, now: datetime) -> dict[str, Any]:
        data = watchdog.status_data(self.inputs(now), CHECKS)
        found = next(c for c in data["checks"] if c["name"] == name)
        return dict(found["findings"][0])

    def waiting_finding(self, now: datetime) -> dict[str, Any]:
        found = self.finding("waiting", now)
        self.assertTrue(found["clearable"])
        return found

    def failed_run(self, start: str) -> None:
        hour = start[:5]
        self.morning_run(
            MONDAY,
            [
                f"{MONDAY} {hour}:20 [setup] FAIL: aws profile dev still invalid after sso login",
                f"{MONDAY} {hour}:30 [morning] morning run finished with problems: setup (log: x)",
            ],
            start=start,
        )

    def test_a_cleared_warning_is_marked_until_a_full_run_no_longer_finds_it(self) -> None:
        self.waiting(ORCH_PID, at(MONDAY, "09:00"))
        found = self.waiting_finding(at(MONDAY, "10:00"))
        self.assertFalse(found["acknowledged"])
        with watchdog.locked_state(self.state_dir) as state:
            watchdog.acknowledge(state, [found["key"]], at(MONDAY, "10:00"))
        self.assertTrue(self.waiting_finding(at(MONDAY, "10:05"))["acknowledged"])
        data = watchdog.status_data(self.inputs(at(MONDAY, "10:05")), CHECKS)
        self.assertEqual(data["logs_acknowledged"], watchdog.stamp(at(MONDAY, "10:00")))
        self.watch(at(MONDAY, "10:10"))
        self.assertTrue(
            self.waiting_finding(at(MONDAY, "10:15"))["acknowledged"]
        )  # still found: still cleared
        self.records[ORCH_PID] = {"status": "idle", "statusUpdatedAt": ms(at(MONDAY, "10:16"))}
        self.watch(at(MONDAY, "10:20"))
        self.assertEqual(watchdog.State.load(self.state_dir).acknowledged, {})
        self.waiting(ORCH_PID, at(MONDAY, "10:21"))
        self.assertFalse(self.waiting_finding(at(MONDAY, "11:00"))["acknowledged"])  # back: shown again

    def test_an_error_still_going_on_or_a_re_arming_checks_finding_is_never_clearable(self) -> None:
        by_name = {check.name: check for check in CHECKS}
        now = watchdog.Finding("x:1", "x")
        over = watchdog.Finding("x:1", "x", happened=at(MONDAY, "08:00"))
        self.assertFalse(watchdog.clearable(by_name["session-missing"], now))  # an error still going on
        self.assertTrue(watchdog.clearable(by_name["morning-failed"], over))  # an error that is over
        self.assertFalse(
            watchdog.clearable(by_name["app-missing"], over)
        )  # a warning whose key never changes
        self.assertTrue(watchdog.clearable(by_name["ledger-stuck"], now))

    def test_a_failed_morning_run_is_over_cleared_and_shows_again_when_a_later_run_fails(self) -> None:
        self.failed_run("08:01:05")
        found = self.finding("morning-failed", at(MONDAY, "09:00"))
        self.assertEqual(
            (found["clearable"], found["happened"], found["acknowledged"]),
            (True, f"{MONDAY} 08:01:05", False),
        )
        with watchdog.locked_state(self.state_dir) as state:
            watchdog.acknowledge(state, [found["key"]], at(MONDAY, "09:00"))
        self.watch(at(MONDAY, "09:05"))
        self.assertTrue(self.finding("morning-failed", at(MONDAY, "09:10"))["acknowledged"])
        self.failed_run("11:00:05")  # Start bosun now, the same day: the same key, a later run
        again = self.finding("morning-failed", at(MONDAY, "11:10"))
        self.assertEqual((again["key"], again["acknowledged"]), (found["key"], False))

    def test_a_morning_run_that_crashed_or_hangs_is_never_clearable(self) -> None:
        self.morning_run(MONDAY, [], start="08:01:05")  # no end line, and long past its time
        found = self.finding("morning-failed", at(MONDAY, "11:00"))
        self.assertEqual((found["clearable"], found["happened"]), (False, None))

    def test_no_morning_run_is_over_only_while_the_session_is_up(self) -> None:
        up = self.finding("morning-missing", at(MONDAY, "10:00"))
        self.assertTrue(up["clearable"])
        down = replace(self.facts, session_exists=False, windows=())
        data = watchdog.status_data(self.inputs(at(MONDAY, "10:00"), down), CHECKS)
        missing = next(c for c in data["checks"] if c["name"] == "morning-missing")
        self.assertEqual(
            (missing["findings"][0]["clearable"], missing["findings"][0]["happened"]), (False, None)
        )


class FindingWindowTest(WatchdogCase):
    """A finding about one open window names it (Finding.window, never parsed from its key), and status_data
    carries it: what `bosun status --json` lists among the windows that need you."""

    def context(self, now: datetime) -> watchdog.Context:
        return self.inputs(now).context(watchdog.State.load(self.state_dir))

    def test_status_data_carries_the_window_of_a_finding_and_none_for_one_about_no_window(self) -> None:
        self.morning_run(MONDAY)
        self.waiting(REPO_PID, at(MONDAY, "09:00"))
        facts = replace(self.facts, checkin_loop=False)
        data = watchdog.status_data(self.inputs(at(MONDAY, "10:00"), facts), CHECKS)
        found = {c["name"]: [f["window"] for f in c["findings"]] for c in data["checks"] if c["findings"]}
        self.assertEqual(found["waiting"], ["alpha"])
        self.assertEqual(found["checkin-missing"], [None])

    def test_long_shell_spend_limit_and_context_size_name_their_window(self) -> None:
        ctx = self.context(at(MONDAY, "17:00"))
        shell = watchdog.long_shell_finding(ctx, "alpha", {"pid": REPO_PID, "since": ms(at(MONDAY, "08:30"))})
        assert shell is not None
        stop = {"pid": REPO_PID, "since": watchdog.stamp(at(MONDAY, "09:00")), "main": True, "subagents": 0}
        run = claude_state.ContextRun(400_000, at(MONDAY, "07:00") - timedelta(days=2))
        with (
            unittest.mock.patch.object(claude_state, "transcript_of", return_value=Path("/nowhere.jsonl")),
            unittest.mock.patch.object(claude_state, "context_run", return_value=run),
        ):
            context = watchdog.context_finding(ctx, WindowFact("alpha", REPO_PID))
        assert context is not None
        self.assertEqual(
            [shell.window, watchdog.stop_finding("alpha", stop, []).window, context.window], ["alpha"] * 3
        )
