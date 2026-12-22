"""A permission dialog left open in a repo window (lib/dialog_waits.py, the agents' `Screen.permission`
readers and the watchdog's `waiting` check): read from the screen alone, one alert per dialog, and its line
queued once for the orchestrator."""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agent_files
import agent_state
import claude_prompts
import dialog_waits
import event_model
import event_summary
import events
import watchdog
from test_watchdog import MONDAY, REPO_PID, WatchdogCase, at, ms
from watchdog import Inputs, WindowFact


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
AGY = "agy/screens/dialog-1.6.1.txt"
AGY_ASKS = (
    'make publish-report && uv run pytest tests/export -q && echo "=== CHECK THE UPLOADED REPORT ===" && '
    "make list-reports && ..."
)
OUTSIDE_PID = 4242


def screen(name: str) -> str:
    return (FIXTURES / name).read_text()


class ReadersTest(unittest.TestCase):
    def test_what_each_agent_s_dialog_asks_about(self) -> None:
        for name, asks in {
            AGY: AGY_ASKS,
            "agy/screens/dialog-1.5.13.ansi": "echo hi > dialog-probe.txt",
            "agy/screens/dialog.ansi": "ls -a",
            "claude/prompts/2.1.337/screens/perm-shown.txt": "echo late > late.txt",
            "claude/prompts/2.1.332/screens/subagent-shown.txt": "touch probe-subagent",
            "codex/screens/edits-two-0.178.0.txt": (
                "edits to /Users/admin/fx-edit-2.txt, /Users/admin/fx-edit-3.txt"
            ),
        }.items():
            with self.subTest(name):
                self.assertEqual(dialog_waits.asks_about(screen(name)), asks)

    def test_codex_s_command_is_read_beside_its_sidebar_too(self) -> None:
        for name in ("approval-0.178.0.ansi", "approval-0.178.0.txt", "approval-sidebar-open-0.179.0.ansi"):
            with self.subTest(name):
                asks = dialog_waits.asks_about(screen(f"codex/screens/{name}"))
                assert asks is not None
                self.assertFalse(asks.startswith(("$", "Would you like")), asks)

    def test_a_long_command_is_cut(self) -> None:
        asks = dialog_waits.asks_about(screen("codex/screens/approval-long-0.178.0.txt"))
        assert asks is not None
        self.assertTrue(asks.startswith("echo acme"))
        self.assertLessEqual(len(asks), dialog_waits.ASKS_CHARS)

    def test_a_screen_that_asks_no_permission(self) -> None:
        for name in (
            "agy/screens/idle-1.6.1.ansi",
            "agy/screens/busy.ansi",
            "agy/screens/cancelled-1.5.13.ansi",
            "agy/screens/trust.ansi",
            "agy/screens/sign-in.ansi",
            "claude/prompts/2.1.332/screens/perm-digit-after-1.txt",
            "claude/prompts/2.1.332/screens/perm-esc-after-escape.txt",
            "claude/prompts/2.1.332/screens/q-digit-shown.txt",
            "codex/screens/approval-cancelled-0.178.0.txt",
            "codex/screens/question-plan-0.178.0.txt",
            "codex/screens/trust-0.174.0.txt",
        ):
            with self.subTest(name):
                self.assertIsNone(dialog_waits.asks_about(screen(name)))

    def test_another_choice_highlighted_is_still_the_dialog(self) -> None:
        moved = screen(AGY).replace("> 1. Yes", "  1. Yes").replace("  4. No", "> 4. No")
        self.assertEqual(dialog_waits.asks_about(moved), AGY_ASKS)

    def test_a_dialog_only_quoted_in_the_conversation_is_none(self) -> None:
        quoted = screen(AGY).split("  ↑/↓ Navigate")[0]
        self.assertIsNone(dialog_waits.asks_about(quoted + "\n" + screen("agy/screens/idle-1.6.1.ansi")))

    def test_claude_s_edit_dialog_asks_its_question(self) -> None:
        edit = "\n".join(
            [
                "─" * 60,
                " Edit file",
                " notes.txt",
                " Do you want to make this edit to notes.txt?",
                f" {claude_prompts.SELECTED} 1. Yes",
                "   2. Yes, allow all edits during this session",
                "   3. No",
            ]
        )
        self.assertEqual(dialog_waits.asks_about(edit), "Do you want to make this edit to notes.txt?")

    def test_a_secret_is_never_shown(self) -> None:
        address = "someone@example.com"
        shown = screen(AGY).replace("make list-reports", f"mail {address}")
        asks = dialog_waits.asks_about(shown)
        assert asks is not None
        self.assertNotIn(address, asks)

    def test_a_resized_window_shows_the_same_dialog(self) -> None:
        lower = 'make publish-report && uv run pytest tests/export -q && echo "=== CHECK ...'
        self.assertTrue(dialog_waits.same(AGY_ASKS, lower))
        self.assertTrue(dialog_waits.same(AGY_ASKS, AGY_ASKS.replace("tests/export", "tests/ export")))
        self.assertFalse(dialog_waits.same(AGY_ASKS, "make clean"))


class DialogCase(WatchdogCase):
    def setUp(self) -> None:
        super().setUp()
        self.morning_run(MONDAY)
        self.config = replace(self.config, events_enabled=True)
        self.shown: str | None = screen(AGY)
        self.outside = False

    def inputs(self, now: datetime, facts: watchdog.Facts | None = None) -> Inputs:
        return replace(
            super().inputs(now, facts),
            screen=lambda _socket, _pane: self.shown,
            outside=lambda _pid: self.outside,
        )

    def queued(self) -> list[str]:
        found = events.read_queue(events.events_dir(self.state_dir))
        return [event.summary for event in found if event.type == "waiting"]

    def look(self, clock: str) -> list[str]:
        return self.watch(at(MONDAY, clock), only="waiting")


class OutsideTest(DialogCase):
    """agy 1.6.1 typed in the window's shell: no record and no launch mark, only its screen."""

    def setUp(self) -> None:
        super().setUp()
        self.window(WindowFact("alpha", None, OUTSIDE_PID, None, OUTSIDE_PID, "%7"))

    def window(self, fact: WindowFact) -> None:
        self.facts = replace(self.facts, windows=(fact,))

    def test_one_alert_after_fifteen_minutes(self) -> None:
        self.assertEqual(self.look("10:00") + self.look("10:14"), [])
        sent = self.look("10:15")
        self.assertEqual(len(sent), 1)
        self.assertEqual(
            sent[0],
            f"The alpha window is waiting at a permission dialog for 15 min: {AGY_ASKS} (answer it there: "
            "bosun attach alpha). Its agent was started outside bosun: quit it there, then bosun refresh "
            "alpha puts the window back under bosun.",
        )
        self.assertEqual(self.runs(at(MONDAY, "10:20"), 12, only="waiting"), [])
        self.assertEqual(self.queued(), [sent[0].removeprefix("The alpha window is ")])

    def test_the_next_dialog_alerts_on_its_own(self) -> None:
        self.look("10:00")
        self.assertEqual(len(self.look("10:15")), 1)
        self.shown = screen("agy/screens/dialog.ansi")
        self.assertEqual(self.look("10:20") + self.look("10:34"), [])
        self.assertIn(": ls -a (", self.look("10:35")[0])
        self.assertEqual(len(self.queued()), 2)

    def test_answered_and_asked_again_starts_anew(self) -> None:
        self.look("10:00")
        dialog, self.shown = self.shown, screen("agy/screens/idle-1.6.1.ansi")
        self.look("10:10")
        self.assertEqual(self.state()["dialogs"], {})
        self.shown = dialog
        self.assertEqual(self.look("10:12") + self.look("10:26"), [])
        self.assertEqual(len(self.look("10:27")), 1)

    def test_a_look_that_failed_loses_nothing(self) -> None:
        self.look("10:00")
        dialog, self.shown = self.shown, None
        self.assertEqual(self.look("10:10"), [])
        self.shown = dialog
        self.assertEqual(len(self.look("10:15")), 1)

    def test_another_agent_in_the_window_starts_anew(self) -> None:
        self.look("10:00")
        self.window(WindowFact("alpha", None, OUTSIDE_PID + 1, None, OUTSIDE_PID + 1, "%7"))
        self.assertEqual(self.look("10:15"), [])

    def test_with_events_off_only_the_alert_goes_out(self) -> None:
        self.config = replace(self.config, events_enabled=False)
        self.look("10:00")
        self.assertEqual(len(self.look("10:15")), 1)
        self.assertEqual(self.queued(), [])

    def test_a_dry_run_queues_and_keeps_nothing(self) -> None:
        self.look("10:00")
        before = self.state()
        watchdog.run_dry(
            self.inputs(at(MONDAY, "10:20")), watchdog.select_checks("waiting"), sinks=(self.sink,)
        )
        self.assertEqual((self.state(), self.queued(), len(self.dry_sent)), (before, [], 1))

    def test_outside_the_awake_window_it_waits_for_it_and_then_says_so_once(self) -> None:
        self.look("06:00")
        self.assertEqual((self.look("07:00"), self.queued()), ([], []))
        self.assertEqual(len(self.look("08:05") + self.look("08:10")), 1)
        self.assertEqual(len(self.queued()), 1)

    def test_off_with_the_waiting_alerts(self) -> None:
        self.config = replace(self.config, waiting_minutes=0)
        self.assertEqual(self.look("10:00") + self.look("11:00"), [])

    def test_a_shorter_waiting_alert_counts_for_dialogs_too(self) -> None:
        self.config = replace(self.config, waiting_minutes=5)
        self.look("10:00")
        self.assertEqual(len(self.look("10:05")), 1)


class RecordedTest(DialogCase):
    """A window whose agent has a record: its wait is the record's, its dialog the screen's."""

    def setUp(self) -> None:
        super().setUp()
        self.facts = replace(self.facts, windows=(WindowFact("alpha", REPO_PID, pane="%7"),))
        self.shown = screen("claude/prompts/2.1.337/screens/perm-shown.txt")
        self.waits("10:00")

    def waits(self, since: str, **fields: Any) -> None:
        self.waiting(REPO_PID, at(MONDAY, since))
        self.records[REPO_PID].update(fields)

    def test_one_alert_at_fifteen_minutes_and_none_at_thirty(self) -> None:
        self.assertEqual(self.look("10:14"), [])
        sent = self.look("10:15")
        self.assertEqual(len(sent), 1)
        self.assertIn("for 15 min: echo late > late.txt (answer it there: bosun attach alpha).", sent[0])
        self.assertNotIn("outside", sent[0])
        self.shown = None  # a failed look, past the other threshold: the same wait, so no second alert
        self.assertEqual(self.runs(at(MONDAY, "10:20"), 10, only="waiting"), [])
        self.assertEqual(len(self.queued()), 1)

    def test_an_agent_with_a_record_that_you_started_by_hand(self) -> None:
        self.outside = True
        self.assertIn("then bosun refresh alpha puts the window back", self.look("10:15")[0])

    def test_a_question_still_waits_the_longer_time(self) -> None:
        self.shown = screen("claude/prompts/2.1.332/screens/q-digit-shown.txt")
        self.assertEqual(self.look("10:29"), [])
        self.assertIn("has waited 30 min", self.look("10:30")[0])
        self.assertEqual(self.queued(), [])

    def test_the_agent_s_own_dialog_is_never_read(self) -> None:
        self.waits("10:00", waitingFor=agent_files.OWN_DIALOG)
        self.assertEqual(self.look("10:20"), [])

    def test_the_orchestrator_keeps_its_own_alert(self) -> None:
        self.facts = replace(self.facts, windows=(WindowFact("orch", REPO_PID, pane="%1"),))
        self.assertEqual(self.look("10:20"), [])
        self.assertIn("check-ins are paused", self.look("10:30")[0])


class OutsideCodexTest(DialogCase):
    """A Codex typed in the window's shell: its record says busy through a dialog (its window is unknown)."""

    def setUp(self) -> None:
        super().setUp()
        self.facts = replace(self.facts, windows=(WindowFact("alpha", REPO_PID, pane="%7"),))
        self.waiting(REPO_PID, at(MONDAY, "09:00"))
        self.records[REPO_PID]["status"] = "busy"
        self.shown = screen("codex/screens/edits-two-0.178.0.txt")

    def test_its_dialog_is_timed_from_the_screen(self) -> None:
        self.outside = True
        self.assertEqual(self.look("10:00") + self.look("10:14"), [])
        sent = self.look("10:15") + self.look("10:45")
        self.assertEqual(len(sent), 1)
        self.assertIn("for 15 min: edits to /Users/admin/fx-edit-2.txt", sent[0])
        self.assertIn("then bosun refresh alpha puts the window back", sent[0])

    def test_a_busy_agent_of_bosun_s_is_left_to_its_record(self) -> None:
        self.assertEqual(self.look("10:00") + self.look("10:45"), [])
        self.assertEqual(self.state()["dialogs"], {})


class AgentRecordsTest(DialogCase):
    """The records each agent's module writes at a permission dialog, of a window bosun started."""

    def test_each_is_read_from_its_screen(self) -> None:
        self.facts = replace(self.facts, windows=(WindowFact("alpha", REPO_PID, pane="%7"),))
        for number, (name, fields) in enumerate(
            {
                AGY: {"askedCommand": "make publish-report"},  # agy_state.build_record
                "codex/screens/edits-two-0.178.0.txt": {"name": "alpha"},  # codex_state.asking
                "claude/prompts/2.1.337/screens/perm-shown.txt": {"waitingFor": "permission prompt"},
            }.items()
        ):
            with self.subTest(name):
                self.waiting(REPO_PID, at(MONDAY, f"1{number}:00"))
                self.records[REPO_PID].update(fields)
                self.shown = screen(name)
                sent = self.look(f"1{number}:15")
                self.assertEqual(len(sent), 1)
                self.assertIn("permission dialog for 15 min", sent[0])

    def test_a_command_held_for_the_phone_is_no_dialog(self) -> None:
        self.facts = replace(self.facts, windows=(WindowFact("alpha", REPO_PID, pane="%7"),))
        self.waiting(REPO_PID, at(MONDAY, "10:00"))
        self.records[REPO_PID]["waitingFor"] = agent_files.PHONE_HOOK
        self.shown = screen("agy/screens/busy.ansi")
        self.assertEqual(self.look("10:20"), [])
        self.assertEqual(len(self.look("10:30")), 1)


class StartedOutsideTest(unittest.TestCase):
    """watchdog.started_outside itself: only a readable command line without the launch's mark says so."""

    def outside(self, by_bosun: bool | None, line: str = "codex resume") -> bool:
        settings = None if by_bosun is None else agent_files.LaunchSettings(None, None, by_bosun)
        with (
            mock.patch.object(agent_state, "launch_settings", return_value=settings),
            mock.patch.object(agent_files, "command_line", return_value=line),
        ):
            return watchdog.started_outside(OUTSIDE_PID)

    def test_what_says_so(self) -> None:
        self.assertTrue(self.outside(False))
        self.assertFalse(self.outside(True))
        self.assertFalse(self.outside(None))
        self.assertFalse(self.outside(False, line=""))


class DeliveredTest(DialogCase):
    """The queued line as the orchestrator reads it, beside an earlier waiting event of the same window."""

    def setUp(self) -> None:
        super().setUp()
        self.facts = replace(
            self.facts, windows=(WindowFact("alpha", None, OUTSIDE_PID, None, OUTSIDE_PID, "%7"),)
        )

    def test_the_summary_says_it_beside_the_first_event(self) -> None:
        first = event_model.new_event(
            "waiting", window="alpha", origin="alpha", summary="waiting at a permission prompt for 2 min"
        )
        events.append(self.state_dir, first)
        self.look("10:00")
        self.look("10:15")
        queued = events.read_queue(events.events_dir(self.state_dir))
        text = event_summary.compose(queued, event_summary.Render(600, 10))
        self.assertIn("alpha is waiting at a permission prompt for 2 min", text)
        self.assertIn(f"alpha is waiting at a permission dialog for 15 min: {AGY_ASKS}", text)


class FactsTest(unittest.TestCase):
    def test_the_facts_carry_the_pane_and_its_server(self) -> None:
        facts = watchdog.Facts.from_json(
            {"windows": [{"name": "alpha", "outside_pid": 7, "pane": "%3"}], "tmux_socket": "bosun"}
        )
        self.assertEqual((facts.windows[0].pane, facts.tmux_socket), ("%3", "bosun"))
        self.assertEqual(watchdog.Facts.from_json({"windows": [{"name": "alpha"}]}).windows[0].pane, "")

    def test_an_unreadable_episode_is_none(self) -> None:
        for data in (None, {}, {"pid": 1}, {"pid": "x", "asks": "ls", "since": 1}):
            self.assertIsNone(dialog_waits.Episode.of(data))
        kept = dialog_waits.Episode(1, "ls", ms(at(MONDAY, "10:00") + timedelta(minutes=1)))
        self.assertEqual(dialog_waits.Episode.of(kept.data()), kept)


if __name__ == "__main__":
    unittest.main()
