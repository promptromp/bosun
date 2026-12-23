"""The watchdog's `agent-exited` check: a repo window holding open work, with no agent since one exited."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agent_exit
import event_model
import event_summary
import events
import watchdog
from test_watchdog import MONDAY, ORCH_PID, REPO_PID, WatchdogCase, at
from watchdog import WindowFact


CHECK = watchdog.AGENT_EXITED
ITEM = "task:2026-03-02/7k2m9q"
SAID = (
    "without an agent while it holds task:2026-03-02/7k2m9q: Claude Code exited there at 10:00 (status 3). "
    "bosun refresh alpha starts it again."
)


class ExitedCase(WatchdogCase):
    def setUp(self) -> None:
        super().setUp()
        self.morning_run(MONDAY)
        self.config = replace(self.config, events_enabled=True)
        self.gone()
        self.exits("alpha", "10:00")
        self.hold(ITEM, "alpha")

    def gone(self, **pids: Any) -> None:
        alpha = replace(WindowFact("alpha", None), **pids)
        self.facts = replace(self.facts, windows=(WindowFact("orch", ORCH_PID), alpha))

    def exits(self, window: str, clock: str, status: int = 3, days_ago: int = 0, **extra: Any) -> None:
        moment = (at(MONDAY, clock) - timedelta(days=days_ago)).astimezone()
        path = agent_exit.path_of(self.state_dir, "main", window)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"harness": "claude", "at": moment.isoformat(), "status": status, **extra})
        )

    def hold(self, item_id: str, window: str, state: str = "delegated") -> None:
        path = self.state_dir / "ledger.json"
        data = json.loads(path.read_text()) if path.exists() else {"items": {}}
        data["items"][item_id] = {
            "id": item_id,
            "kind": "task",
            "state": state,
            "delegation": {"window": window},
        }
        path.write_text(json.dumps(data))

    def queued(self) -> list[event_model.Event]:
        return events.read_queue(events.events_dir(self.state_dir))

    def look(self, clock: str) -> list[str]:
        return self.watch(at(MONDAY, clock), only=CHECK)

    def note(self, now: datetime) -> str:
        return watchdog.check_agent_exited(self.inputs(now).context(watchdog.State())).note


class ExitTest(ExitedCase):
    def test_one_alert_and_one_event_ten_minutes_after_the_exit(self) -> None:
        self.assertEqual(self.look("10:09"), [])
        self.assertEqual(self.look("10:10"), [f"The alpha window is {SAID}"])
        self.assertEqual(self.runs(at(MONDAY, "10:15"), 24, only=CHECK), [])
        self.assertEqual([(e.type, e.window, e.summary) for e in self.queued()], [("waiting", "alpha", SAID)])

    def test_the_event_s_line_for_the_orchestrator(self) -> None:
        self.look("10:10")
        self.assertIn(f"alpha is {SAID}", event_summary.compose(self.queued(), event_summary.Render(600, 10)))

    def test_the_next_exit_alerts_on_its_own(self) -> None:
        self.look("10:10")
        self.exits("alpha", "11:00", status=0)
        self.assertEqual(self.look("11:09"), [])
        self.assertIn("exited there at 11:00 (status 0)", self.look("11:10")[0])
        self.assertEqual(len(self.queued()), 2)

    def test_a_window_with_an_agent_of_any_kind_is_left_alone(self) -> None:
        for field in ("agent_pid", "starting_pid", "launching_pid", "outside_pid"):
            with self.subTest(field):
                self.gone(**{field: REPO_PID})
                self.assertEqual(self.look("10:30"), [])

    def test_only_open_work_of_that_window_counts(self) -> None:
        (self.state_dir / "ledger.json").unlink()
        self.assertEqual(self.look("10:30"), [])
        self.hold(ITEM, "alpha", state="done")
        self.hold("task:2026-03-02/aaaaaa", "beta")
        self.assertEqual(self.look("10:35"), [])

    def test_work_handed_over_after_the_exit_counts(self) -> None:
        (self.state_dir / "ledger.json").unlink()
        self.look("10:30")
        self.hold(ITEM, "alpha")
        self.assertEqual(len(self.look("10:35")), 1)

    def test_the_first_items_are_named_and_the_rest_counted(self) -> None:
        for number in range(watchdog.MAX_HELD_ITEMS):
            self.hold(f"task:2026-03-02/00000{number}", "alpha")
        self.assertIn(" and 1 more: Claude Code exited", self.look("10:10")[0])

    def test_no_exit_on_record_or_one_that_cannot_be_read(self) -> None:
        path = agent_exit.path_of(self.state_dir, "main", "alpha")
        for text in ("{", "[]", json.dumps({"harness": "claude", "pid": 7})):
            path.write_text(text)
            self.assertEqual(self.look("10:30"), [])
        path.unlink()
        self.assertEqual(self.look("10:30"), [])

    def test_a_ledger_that_cannot_be_read_alerts_nothing(self) -> None:
        (self.state_dir / "ledger.json").write_text("{")
        self.assertEqual(self.look("10:30"), [])

    def test_the_orchestrator_has_its_own_check(self) -> None:
        self.exits("orch", "10:00")
        self.hold(ITEM, "orch")
        self.facts = replace(self.facts, windows=(WindowFact("orch", None),))
        self.assertEqual(self.look("10:30"), [])

    def test_an_agent_bosun_stopped_and_could_not_start_again(self) -> None:
        self.exits("alpha", "10:00", status=143, stopping=True)
        self.assertIn(
            ": bosun stopped Claude Code there at 10:00 to start it again, and it did not come back. ",
            self.look("10:10")[0],
        )

    def test_a_restart_that_found_the_shell_busy_is_left_to_stalled_start(self) -> None:
        self.exits("alpha", "10:00", status=143, stopping=True)
        mark = watchdog.restart_blocked_file(self.config, "alpha")
        mark.write_text(json.dumps({"pane_pid": os.getpid(), "at": datetime.now().timestamp() + 60}))
        self.assertEqual(self.look("10:30"), [])

    def test_with_events_off_only_the_alert_goes_out(self) -> None:
        self.config = replace(self.config, events_enabled=False)
        self.assertEqual((len(self.look("10:10")), self.queued()), (1, []))

    def test_a_dry_run_queues_and_keeps_nothing(self) -> None:
        self.look("10:05")
        before = self.state()
        watchdog.run_dry(self.inputs(at(MONDAY, "10:20")), watchdog.select_checks(CHECK), sinks=(self.sink,))
        self.assertEqual((self.state(), self.queued(), len(self.dry_sent)), (before, [], 1))


class MorningTest(ExitedCase):
    """An exit from before the day began: the morning run starts a listed window's agent again."""

    def setUp(self) -> None:
        super().setUp()
        (self.log_dir / f"morning-{MONDAY}.log").unlink()
        self.exits("alpha", "22:00", days_ago=1)

    def test_nothing_before_the_morning_run_is_over(self) -> None:
        self.assertEqual(self.look("07:00") + self.look("08:00"), [])
        self.morning_run(MONDAY, body=[])
        self.assertEqual(self.look("08:20") + self.look("08:25"), [])
        self.assertEqual(self.note(at(MONDAY, "08:25")), "the morning run is still going")

    def test_one_it_did_not_start_again_alerts_once_confirmed(self) -> None:
        self.morning_run(MONDAY)
        self.assertEqual(self.look("08:20"), [])
        self.assertIn("exited there at Jan 4, 22:00", self.look("08:25")[0])
        self.assertEqual(self.look("08:30"), [])

    def test_a_day_without_a_morning_run_alerts_too(self) -> None:
        self.assertEqual(self.look("08:20"), [])
        self.assertEqual(len(self.look("08:25")), 1)

    def test_not_in_a_session_that_is_gone_or_stopped(self) -> None:
        self.morning_run(MONDAY)
        self.facts = replace(self.facts, session_exists=False)
        self.assertEqual(self.look("10:00") + self.look("10:05"), [])
