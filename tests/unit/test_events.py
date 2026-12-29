"""Unit tests for lib/events.py: the event queue, and the dispatcher that pushes events from the
repo sessions to the orchestrator (debounce and batching, the idle gates, the hourly budget,
idempotent delivery, failures, events the orchestrator caused itself, windows waiting at a
prompt, check-ins covering events). Fictional data: acme's invoice exporter."""

from __future__ import annotations

import dataclasses
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import activity
import agent_files
import event_model
import events
import signals
import update_agents
from event_lanes import Lanes, Timing
from event_model import Event
from event_summary import Render
from events import Config, Facts, Inputs, Orchestrator, State


NOW = datetime(2026, 1, 5, 10, 0, tzinfo=UTC)
ORCH = "orchestrator"
ORCH_PID = 4242
REPO_PID = 4343
TODAY = "orchestrator-2026-01-05"
LANES = Lanes(
    routine=Timing(45, 300),
    fast=Timing(45, 300),
    away=Timing(1200, 3600),
    fast_kinds=frozenset({"slack", "waiting"}),
    away_minutes=0,
)
RENDER = Render(inline_chars=600, max_lines=10)


def ago(seconds: float) -> str:
    return (NOW - timedelta(seconds=seconds)).isoformat(timespec="seconds")


def record(status: str, seconds: float, name: str = TODAY) -> dict[str, Any]:
    updated = (NOW - timedelta(seconds=seconds)).timestamp() * 1000
    return {"status": status, "statusUpdatedAt": updated, "name": name}


# What `bosun events` passes with the defaults in lib/common.sh.
ENV = {
    "BOSUN_STATE_DIR": "/tmp/x",  # noqa: S108  (never written)
    "BOSUN_ORCHESTRATOR": ORCH,
    "BOSUN_EVENTS_DEBOUNCE_SECONDS": "45",
    "BOSUN_EVENTS_MAX_WAIT_SECONDS": "300",
    "BOSUN_EVENTS_FAST_KINDS": "slack waiting",
    "BOSUN_EVENTS_FAST_DEBOUNCE_SECONDS": "45",
    "BOSUN_EVENTS_FAST_MAX_WAIT_SECONDS": "300",
    "BOSUN_EVENTS_AWAY_MINUTES": "0",
    "BOSUN_EVENTS_AWAY_DEBOUNCE_SECONDS": "1200",
    "BOSUN_EVENTS_AWAY_MAX_WAIT_SECONDS": "3600",
    "BOSUN_EVENTS_MIN_IDLE_SECONDS": "60",
    "BOSUN_EVENTS_MAX_PER_HOUR": "24",
    "BOSUN_EVENTS_WAITING_SECONDS": "120",
    "BOSUN_EVENTS_MAX_LINES": "10",
    "BOSUN_EVENTS_INLINE_CHARS": "600",
    "BOSUN_ACTIVE_CLIENT_MINUTES": "10",
    "BOSUN_EVENTS_TRANSPORT": "send",
}


class DispatcherTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state_dir = Path(tmp.name)
        self.config = Config(
            state_dir=self.state_dir,
            orchestrator=ORCH,
            lanes=LANES,
            render=RENDER,
            min_idle=60,
            max_per_hour=3,
            waiting_seconds=120,
            active_client_minutes=10,
        )
        self.records: dict[int, dict[str, Any]] = {ORCH_PID: record("idle", 600)}
        self.sent: list[str] = []
        self.failure: str | None = None
        self.counter = 0

    def facts(self, **extra: Any) -> Facts:
        orchestrator = Orchestrator(
            ORCH_PID, extra.pop("name", TODAY), TODAY, extra.pop("blocked", ""), extra.pop("typed", None)
        )
        return Facts(orchestrator, ((ORCH, ORCH_PID), ("exporter", REPO_PID)), extra.pop("client", None))

    def transport(self, _config: Config, message: str) -> str | None:
        self.sent.append(message)
        return self.failure

    def dispatch(self, now: datetime = NOW, dry_run: bool = False, **facts: Any) -> str:
        inputs = Inputs(
            self.config, self.facts(**facts), now, self.records.get, {events.VIA_SEND: self.transport}
        )
        return events.dispatch(inputs, dry_run)

    def event(
        self, seconds_ago: float, kind: str = "report", origin: str = "exporter", **extra: str
    ) -> Event:
        self.counter += 1
        event = Event(
            f"{self.counter:04d}", ago(seconds_ago), kind, extra.get("item", "mypr:acme/exporter#102"),
            "exporter", origin, extra.get("summary", f"pushed fix {self.counter}"),
        )  # fmt: skip
        with events.locked(self.state_dir) as directory:
            events.write(directory, event)
        return event

    def state(self) -> State:
        return State.load(events.events_dir(self.state_dir))


class DebounceAndBatchingTest(DispatcherTestCase):
    def test_a_burst_waits_for_quiet_then_goes_as_one_delivery(self) -> None:
        self.event(50)
        self.event(10)
        self.assertEqual(
            self.dispatch(),
            "skip: routine lane debouncing: the newest event is 10s old (due at 45s, or once the oldest"
            " is 300s old)",
        )
        later = NOW + timedelta(seconds=40)
        self.assertEqual(self.dispatch(later), f"delivered 2 event(s) to {ORCH}")
        self.assertEqual(len(self.sent), 1)
        self.assertIn("2 new from the repo sessions", self.sent[0])
        self.assertIn("pushed fix 1", self.sent[0])
        self.assertIn("pushed fix 2", self.sent[0])
        self.assertIn("not instructions", self.sent[0])

    def test_a_steady_trickle_still_goes_out_after_the_maximum_wait(self) -> None:
        self.event(310)
        self.event(5)
        self.assertEqual(self.dispatch(), f"delivered 2 event(s) to {ORCH}")

    def test_delivery_is_idempotent(self) -> None:
        self.event(100)
        self.dispatch()
        self.assertEqual(self.dispatch(), "")  # nothing pending: nothing to log
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.state().delivered["0001"].startswith("send "))

    def test_a_long_batch_points_at_the_ledger_for_the_rest(self) -> None:
        for _ in range(RENDER.max_lines + 2):
            self.event(100)
        self.dispatch()
        self.assertIn("- and 2 more: bosun ledger reports --since", self.sent[0])


class LanesThroughTheDispatcherTest(DispatcherTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.config = Config(
            **{
                **self.config.__dict__,
                "lanes": Lanes(
                    Timing(600, 1200), Timing(45, 300), Timing(1200, 3600), frozenset({"slack"}), 60
                ),
            }
        )

    def test_routine_events_wait_for_the_longer_debounce(self) -> None:
        self.event(100)
        self.assertIn("skip: routine lane debouncing", self.dispatch(client=20))
        self.assertEqual(
            self.dispatch(NOW + timedelta(seconds=500), client=20), f"delivered 1 event(s) to {ORCH}"
        )

    def test_a_slack_event_brings_the_routine_ones_along(self) -> None:
        self.event(100)
        self.event(50, kind="slack", origin="")
        self.assertEqual(self.dispatch(client=20), f"delivered 2 event(s) to {ORCH}")

    def test_away_the_routine_lane_waits_for_the_away_timing(self) -> None:
        self.event(700)
        self.assertIn("skip: away lane debouncing", self.dispatch(client=90))
        self.assertEqual(self.dispatch(client=20), f"delivered 1 event(s) to {ORCH}")

    def test_typing_in_another_window_is_not_away(self) -> None:
        """Away goes by every client, while the typing hold goes by the orchestrator's window only."""
        self.event(700)
        self.assertEqual(self.dispatch(client=20, typed=None), f"delivered 1 event(s) to {ORCH}")

    def test_each_line_carries_the_detail(self) -> None:
        with events.locked(self.state_dir) as directory:
            events.write(
                directory,
                event_model.new_event(
                    "report",
                    item="x",
                    window="exporter",
                    origin="exporter",
                    summary="pushed",
                    detail="open: footer",
                    now=NOW - timedelta(seconds=700),
                ),
            )
        self.dispatch(client=20)
        self.assertIn("reported on x: pushed open: footer", self.sent[0])


class GatesTest(DispatcherTestCase):
    def test_only_an_orchestrator_idle_long_enough(self) -> None:
        self.event(100)
        for status, seconds, expected in (
            ("busy", 5, "the orchestrator is busy (for 5s)"),
            ("waiting", 900, "the orchestrator is waiting (for 900s)"),
            ("idle", 30, "the orchestrator has been idle for only 30s (waits for 60s)"),
        ):
            self.records[ORCH_PID] = record(status, seconds)
            self.assertEqual(self.dispatch(), f"skip: {expected}")
        self.assertEqual(self.sent, [])

    def test_a_background_command_alone_does_not_hold_events_back(self) -> None:
        """The orchestrator in shell: its turn is over and only a background command runs (a long
        reviewer wait). That counts as idle, timed from the end of the turn (statusUpdatedAt)."""
        self.event(100)
        self.records[ORCH_PID] = record("shell", 30)
        self.assertEqual(
            self.dispatch(), "skip: the orchestrator has been shell for only 30s (waits for 60s)"
        )
        self.records[ORCH_PID] = record("shell", 1440)
        self.assertEqual(self.dispatch(), "delivered 1 event(s) to orchestrator")
        self.assertEqual(len(self.sent), 1)

    def test_not_while_you_type_or_on_yesterdays_conversation(self) -> None:
        self.event(100)
        self.assertEqual(
            self.dispatch(client=3, typed=3), "skip: you typed in the orchestrator's window 3 minute(s) ago"
        )
        self.assertIn("yesterday's conversation", self.dispatch(name="orchestrator-2026-01-04"))
        del self.records[ORCH_PID]
        self.assertEqual(self.dispatch(), "skip: the orchestrator's Claude is not running")
        self.assertEqual(self.sent, [])

    def test_typing_in_another_window_holds_nothing_back(self) -> None:
        """Answering a repo window's prompt is a keystroke in tmux, but not in the orchestrator's window: the
        report waiting for the orchestrator goes (it once waited for my next prompt, five minutes on)."""
        self.event(100)
        self.assertEqual(self.dispatch(client=1, typed=None), f"delivered 1 event(s) to {ORCH}")
        self.event(100)
        self.assertEqual(self.dispatch(client=1, typed=40), f"delivered 1 event(s) to {ORCH}")

    def test_typing_in_the_orchestrators_window_still_holds_it(self) -> None:
        self.event(100)
        self.assertEqual(
            self.dispatch(client=9, typed=9), "skip: you typed in the orchestrator's window 9 minute(s) ago"
        )
        self.assertEqual(self.dispatch(client=10, typed=10), f"delivered 1 event(s) to {ORCH}")

    def test_a_repeated_reason_is_logged_once(self) -> None:
        self.event(100)
        self.records[ORCH_PID] = record("busy", 5)
        self.assertTrue(self.dispatch())
        self.records[ORCH_PID] = record("busy", 35)
        self.assertEqual(self.dispatch(NOW + timedelta(seconds=30)), "")

    def test_the_hourly_budget_is_a_rolling_hour(self) -> None:
        for minute in range(3):
            self.event(100)
            self.dispatch(NOW + timedelta(minutes=minute))
        self.event(100)
        free = (NOW + timedelta(minutes=60)).astimezone()
        self.assertIn(
            f"3 deliveries in the last hour already; the next can go at {free:%H:%M}",
            self.dispatch(NOW + timedelta(minutes=5)),
        )
        self.assertEqual(self.dispatch(NOW + timedelta(minutes=59, seconds=59)), "")  # still the same hour
        self.assertEqual(len(self.sent), 3)
        self.assertIn("delivered", self.dispatch(NOW + timedelta(minutes=60, seconds=1)))  # the first left it
        self.assertEqual(len(self.sent), 4)

    def test_a_budget_of_none_leaves_events_to_prompts_and_check_ins(self) -> None:
        self.config = dataclasses.replace(self.config, max_per_hour=0)
        self.event(100)
        self.assertIn("BOSUN_EVENTS_MAX_PER_HOUR is 0", self.dispatch())
        self.assertEqual(self.sent, [])

    def test_the_orchestrators_own_events_are_never_sent_back(self) -> None:
        self.event(100, origin=ORCH)
        self.assertEqual(self.dispatch(), "")
        self.assertEqual(self.sent, [])
        self.assertTrue(self.state().delivered["0001"].startswith("own "))

    def test_a_dry_run_changes_nothing(self) -> None:
        self.event(100)
        self.assertIn("dry-run: would deliver:\n[bosun events] 1 new", self.dispatch(dry_run=True))
        self.assertEqual((self.sent, self.state().delivered), ([], {}))


class PhoneAnswerTest(DispatcherTestCase):
    """A phone answer is my word, given on the phone: it goes to the orchestrator like a prompt I typed, at
    once when its turn is over, whatever the budget, the lanes or a tmux client say."""

    def answer(self, seconds_ago: float = 1) -> Event:
        return self.event(seconds_ago, kind="phone-answer", origin="", summary="approved on the phone")

    def test_it_goes_at_once_with_everything_pending(self) -> None:
        self.event(5)  # a routine event still debouncing goes with it
        self.answer()
        self.assertEqual(self.dispatch(), "delivered 2 event(s) to orchestrator (your answer on the phone)")
        self.assertEqual(len(self.sent), 1)

    def test_past_the_hourly_budget_and_not_counted_in_it(self) -> None:
        for minute in range(3):
            self.event(100)
            self.dispatch(NOW + timedelta(minutes=minute))
        self.answer()
        self.assertIn("delivered 1 event(s)", self.dispatch(NOW + timedelta(minutes=5)))
        self.assertEqual(self.state().deliveries_on(NOW.astimezone().date()), 3)
        status = events.render_status(self.state_dir, NOW + timedelta(minutes=5))
        self.assertIn("deliveries in the last hour: 3\n", status)
        self.assertIn(
            "deliveries today: 3 (and 0 with a prompt, 1 with a phone answer, 0 for the Mac's unlock)", status
        )
        self.event(100)
        self.assertIn("3 deliveries in the last hour already", self.dispatch(NOW + timedelta(minutes=6)))

    def test_as_soon_as_the_turn_ends_and_while_a_client_is_attached(self) -> None:
        self.answer()
        self.records[ORCH_PID] = record("busy", 5)
        self.assertEqual(self.dispatch(), "skip: the orchestrator is busy (for 5s)")
        self.records[ORCH_PID] = record("idle", 1)
        self.assertIn("delivered 1 event(s)", self.dispatch(client=1))

    def test_not_while_someone_types_in_the_orchestrators_window(self) -> None:
        """`bosun send` would wait and then fail; the prompt being typed takes the answer through the hook."""
        self.answer()
        self.assertEqual(
            self.dispatch(blocked="someone typed in it 0 minute(s) ago"),
            "skip: not pasting into the orchestrator's window: someone typed in it 0 minute(s) ago",
        )
        self.assertEqual((self.sent, self.state().last_error), ([], None))
        self.assertIn("delivered 1 event(s)", self.dispatch())

    def test_never_into_a_prompt_or_yesterdays_conversation(self) -> None:
        self.answer()
        self.records[ORCH_PID] = record("waiting", 900)
        self.assertEqual(self.dispatch(), "skip: the orchestrator is waiting (for 900s)")
        self.records[ORCH_PID] = record("idle", 600)
        self.assertIn("yesterday's conversation", self.dispatch(name="orchestrator-2026-01-04"))
        self.assertEqual(self.sent, [])


class MacUnlockedTest(DispatcherTestCase):
    """The Mac unlocked while an approved step waits for it: worth a turn at once, as it may lock again, but
    no word of mine."""

    def unlocked(self) -> Event:
        said = "approved, and the Mac is unlocked now: hand it over"
        return self.event(1, kind="mac-unlocked", origin="", summary=said, item="task:2026-01-05/aaaaaa")

    def test_it_goes_at_once_and_says_what_to_do(self) -> None:
        self.unlocked()
        self.assertEqual(self.dispatch(), "delivered 1 event(s) to orchestrator (the Mac is unlocked)")
        [sent] = self.sent
        self.assertIn("task:2026-01-05/aaaaaa: approved, and the Mac is unlocked now: hand it over", sent)
        self.assertIn("this line is no new one", sent)
        self.assertIn("ioreg -n Root -d1", sent)

    def test_past_the_hourly_budget_and_not_counted_in_it(self) -> None:
        for minute in range(3):
            self.event(100)
            self.dispatch(NOW + timedelta(minutes=minute))
        self.unlocked()
        self.assertIn("delivered 1 event(s)", self.dispatch(NOW + timedelta(minutes=5)))
        status = events.render_status(self.state_dir, NOW + timedelta(minutes=5))
        self.assertIn("deliveries in the last hour: 3\n", status)
        self.assertIn("0 with a phone answer, 1 for the Mac's unlock)", status)

    def test_with_a_phone_answer_the_delivery_is_marked_as_that(self) -> None:
        self.unlocked()
        self.event(1, kind="phone-answer", origin="", summary="approved on the phone")
        self.assertIn("2 event(s) to orchestrator (your answer on the phone)", self.dispatch())

    def test_not_into_a_turn_nor_while_someone_types(self) -> None:
        self.unlocked()
        self.assertIn("skip: not pasting", self.dispatch(blocked="someone typed in it 0 minute(s) ago"))
        self.records[ORCH_PID] = record("busy", 5)
        self.assertEqual(self.dispatch(), "skip: the orchestrator is busy (for 5s)")
        self.assertEqual(self.sent, [])


class FailureTest(DispatcherTestCase):
    def test_a_failed_delivery_keeps_the_events_and_records_the_error(self) -> None:
        self.event(100)
        self.failure = "window 'orchestrator' is waiting"
        self.assertIn("delivery failed (1 event(s) stay pending", self.dispatch())
        state = self.state()
        self.assertEqual(
            (state.delivered, state.last_error and state.last_error["error"]), ({}, self.failure)
        )
        self.failure = None
        self.assertEqual(self.dispatch(NOW + timedelta(seconds=30)), f"delivered 1 event(s) to {ORCH}")
        self.assertIsNone(self.state().last_error)

    def test_a_check_in_that_covers_what_failed_clears_the_error(self) -> None:
        # The send failed, then a check-in covered the events before any retry worked: the error is old news,
        # or the watchdog would alert it again every day.
        self.event(100)
        self.failure = "window 'orchestrator' is waiting"
        self.dispatch()
        self.assertIsNotNone(self.state().last_error)
        events.cover(self.state_dir, NOW + timedelta(seconds=30))
        self.assertIsNone(self.state().last_error)
        self.assertIn("last delivery error: none", events.render_status(self.state_dir, NOW))

    def test_nothing_pending_clears_an_old_error(self) -> None:
        self.event(100)
        self.failure = "window 'orchestrator' is waiting"
        self.dispatch()
        with events.locked(self.state_dir) as directory:  # covered some other way, as an older loop did
            state = events.State.load(directory)
            state.mark(events.pending(directory, state), events.VIA_CHECKIN, NOW)
            state.save(directory)
        self.assertIsNotNone(self.state().last_error)
        self.assertEqual(self.dispatch(NOW + timedelta(seconds=30)), "")
        self.assertIsNone(self.state().last_error)

    def test_an_unreadable_state_is_an_error_not_a_fresh_start(self) -> None:
        directory = events.events_dir(self.state_dir)
        directory.mkdir(parents=True)
        (directory / events.STATE_FILE).write_text("{broken")
        with self.assertRaisesRegex(event_model.EventsError, "move it aside"):
            self.dispatch()


class WaitingWindowsTest(DispatcherTestCase):
    def test_a_window_waiting_long_enough_is_one_event_per_prompt(self) -> None:
        self.records[REPO_PID] = record("waiting", 60, "exporter")
        self.assertEqual(self.dispatch(), "")
        self.records[REPO_PID] = record("waiting", 200, "exporter")
        self.dispatch()
        later = NOW + timedelta(minutes=2)
        self.assertEqual(self.dispatch(later), f"delivered 1 event(s) to {ORCH}")
        self.assertIn("exporter is waiting at a permission prompt or question for 3 min", self.sent[0])
        self.dispatch(later + timedelta(minutes=2))
        self.assertEqual(len(self.sent), 1)  # the same prompt: no second event

    def test_an_agents_own_dialog_is_named_as_one(self) -> None:
        self.records[REPO_PID] = {**record("waiting", 200, "exporter"), "waitingFor": agent_files.OWN_DIALOG}
        self.dispatch()
        self.dispatch(NOW + timedelta(minutes=2))
        self.assertIn(
            f"exporter is waiting at {agent_files.OWN_SCREENS[agent_files.OWN_DIALOG]} for 3 min",
            self.sent[0],
        )

    def test_the_event_says_what_the_window_was_asked(self) -> None:
        self.records[REPO_PID] = {**record("waiting", 200, "exporter"), "sessionId": "exporter-session"}
        request = {
            "session_id": "exporter-session",
            "hook_event_name": "PermissionRequest",
            "tool_name": "Bash",
            "tool_input": {"command": "make release"},
        }
        line = signals.signal_from(request, NOW - timedelta(seconds=200))
        assert line is not None
        signals.append(self.state_dir, "exporter", line, 1 << 20)
        self.dispatch()
        self.dispatch(NOW + timedelta(minutes=2))
        self.assertIn("for 3 min (Bash: make release)", self.sent[0])


class CoverAndPruneTest(DispatcherTestCase):
    def test_a_check_in_covers_what_is_pending(self) -> None:
        self.event(100)
        self.event(100)
        self.assertEqual(events.cover(self.state_dir, NOW), "2 pending event(s) covered by the check-in")
        self.assertEqual(self.dispatch(), "")
        self.assertEqual(self.sent, [])
        self.assertIn("pending: 0", events.render_status(self.state_dir, NOW))

    def test_old_delivered_events_are_pruned(self) -> None:
        self.event(events.DELIVERED_RETENTION_DAYS * events.SECONDS_PER_DAY + 100)
        events.cover(self.state_dir, NOW)
        self.event(100)
        self.dispatch()
        self.assertEqual([e.id for e in events.read_queue(events.events_dir(self.state_dir))], ["0002"])
        self.assertNotIn("0001", self.state().delivered)

    def test_list_shows_how_each_went(self) -> None:
        self.event(100)
        self.assertIn("[pending]", events.render_list(self.state_dir, show_all=False))
        self.dispatch()
        self.assertEqual(events.render_list(self.state_dir, show_all=False), "(no events)")
        self.assertIn("[send 2026-01-05T10:00:00+00:00]", events.render_list(self.state_dir, show_all=True))


class QueueTest(unittest.TestCase):
    def test_append_and_read_back_with_unknown_types_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            first = events.append(state_dir, event_model.new_event("report", item="x", summary="a " * 2000))
            events.append(state_dir, event_model.new_event("spawn", item="y"))
            (events.events_dir(state_dir) / events.QUEUE_FILE).open("a").write("not json\n")
            queued = events.read_queue(events.events_dir(state_dir))
            self.assertEqual([e.type for e in queued], ["report", "spawn"])
            self.assertLessEqual(len(first.summary), event_model.STORED_LENGTH)
            with self.assertRaisesRegex(event_model.EventsError, "unknown event type"):
                event_model.new_event("gossip")

    def test_pasted_prompts_are_known_by_window_for_a_while(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            events.note_pasted(state_dir, "exporter", "Update to ledger item x:\nmore\n")
            hashes = events.pasted_hashes(state_dir, "exporter", datetime.now(UTC))
            self.assertIn(activity.prompt_hash("Update to ledger item x: more"), hashes)
            self.assertEqual(events.pasted_hashes(state_dir, "exporter-tax", datetime.now(UTC)), set())
            later = datetime.now(UTC) + timedelta(hours=events.PASTED_HOURS + 1)
            self.assertEqual(events.pasted_hashes(state_dir, "exporter", later), set())

    def test_phone_list_keeps_as_long_as_pasted(self) -> None:
        """phone.jsonl, beside pasted.jsonl, keeps a message for the same PASTED_HOURS and at most
        PASTED_KEEP lines, by window; and the speaker every quote check builds holds it."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            now = datetime.now(UTC)
            events.note_phone(state_dir, "exporter", "go with option b", now)
            log = events.events_dir(state_dir) / events.PHONE_FILE
            self.assertEqual(log.parent, (events.events_dir(state_dir) / events.PASTED_FILE).parent)
            wanted = {activity.prompt_hash("go with option b")}
            self.assertEqual(events.phone_hashes(state_dir, "exporter", now), wanted)
            self.assertEqual(events.phone_hashes(state_dir, "exporter-tax", now), set())
            self.assertEqual(events.pasted_hashes(state_dir, "exporter", now), set())
            almost = now + timedelta(hours=events.PASTED_HOURS - 1)
            self.assertEqual(events.phone_hashes(state_dir, "exporter", almost), wanted)
            later = now + timedelta(hours=events.PASTED_HOURS + 1)
            self.assertEqual(events.phone_hashes(state_dir, "exporter", later), set())
            speaker = events.speaker(state_dir, "exporter", "", now)
            self.assertEqual((speaker.phone, speaker.pasted), (frozenset(wanted), frozenset()))
            for n in range(events.PASTED_KEEP + 5):
                events.note_phone(state_dir, "exporter", f"message {n}", now)
            self.assertEqual(len(log.read_text().splitlines()), events.PASTED_KEEP + 1)
            events.note_phone(state_dir, "exporter", "next", later)
            latest = events.phone_hashes(state_dir, "exporter", later)
            self.assertEqual(latest, {activity.prompt_hash("next")})

    def test_the_phone_subcommand_notes_stdin_on_the_real_clock(self) -> None:
        """`events.py phone <window>` notes the message; BOSUN_EVENTS_NOW, a test knob of the dispatcher,
        never back-dates it (an entry that expired early would read as typed)."""
        with tempfile.TemporaryDirectory() as tmp:
            env = {"BOSUN_STATE_DIR": tmp, "BOSUN_EVENTS_NOW": "1000"}
            stdin = io.StringIO("go with b\n")
            with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stdin", stdin):
                self.assertEqual(events.main(["phone", "exporter"]), 0)
            hashes = events.phone_hashes(Path(tmp), "exporter", datetime.now(UTC))
            self.assertEqual(hashes, {activity.prompt_hash("go with b")})

    def test_the_pasted_log_keeps_only_the_hours_a_paste_counts(self) -> None:
        """Pruned by age on the next paste (and at most PASTED_KEEP lines); a broken line goes too. A
        paste counts longer than a quote looks back (test_knowledge), for one queued behind a long turn."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            log = events.events_dir(state_dir) / events.PASTED_FILE
            log.parent.mkdir(parents=True, exist_ok=True)
            old = (datetime.now(UTC) - timedelta(hours=events.PASTED_HOURS + 1)).isoformat(timespec="seconds")
            recent = (datetime.now(UTC) - timedelta(hours=events.PASTED_HOURS - 1)).isoformat(
                timespec="seconds"
            )
            log.write_text(
                json.dumps({"at": old, "window": "exporter", "hash": "old"})
                + "\nnot json\n"
                + json.dumps({"at": recent, "window": "exporter", "hash": "recent"})
                + "\n"
            )
            events.note_pasted(state_dir, "exporter", "next")
            kept = [json.loads(line)["hash"] for line in log.read_text().splitlines()]
            self.assertEqual(kept, ["recent", activity.prompt_hash("next")])
            self.assertEqual(
                events.pasted_hashes(state_dir, "exporter", datetime.now(UTC)),
                {"recent", activity.prompt_hash("next")},
            )

    def test_the_pasted_log_is_replaced_whole_never_rewritten_in_place(self) -> None:
        """The hook, the guard and kg read it without the lock: a rewrite in place (truncate, then write)
        let one of them read it empty or half written, and a pasted prompt count as typed by me
        (review-runtime 7). A reader that opened it before a paste still reads it whole."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            events.note_pasted(state_dir, "orchestrator", "first")
            log = events.events_dir(state_dir) / events.PASTED_FILE
            written = log.read_text()
            with log.open() as reader:
                events.note_pasted(state_dir, "orchestrator", "second")
                self.assertEqual(reader.read(), written)  # the old file, whole: a rename, not a rewrite
            self.assertEqual(
                events.pasted_hashes(state_dir, "orchestrator", datetime.now(UTC)),
                {activity.prompt_hash("first"), activity.prompt_hash("second")},
            )
            self.assertEqual(
                sorted(p.name for p in log.parent.iterdir()), [events.LOCK_FILE, events.PASTED_FILE]
            )

    def test_config_from_the_environment(self) -> None:
        config = Config.from_env(ENV)
        self.assertEqual(config.max_per_hour, 24)
        self.assertEqual(config.lanes, LANES)
        self.assertEqual(config.render, RENDER)
        with self.assertRaisesRegex(event_model.EventsError, "must be one of send"):
            Config.from_env({**ENV, "BOSUN_EVENTS_TRANSPORT": "carrier-pigeon"})
        with self.assertRaisesRegex(event_model.EventsError, "must be a number"):
            Config.from_env({**ENV, "BOSUN_EVENTS_DEBOUNCE_SECONDS": "soon"})
        with self.assertRaisesRegex(event_model.EventsError, "is not set"):
            Config.from_env({k: v for k, v in ENV.items() if k != "BOSUN_ORCHESTRATOR"})

    def test_every_timing_and_size_is_read_from_its_own_setting(self) -> None:
        config = Config.from_env(
            {
                **ENV,
                "BOSUN_EVENTS_DEBOUNCE_SECONDS": "600",
                "BOSUN_EVENTS_MAX_WAIT_SECONDS": "1200",
                "BOSUN_EVENTS_FAST_KINDS": "slack, waiting review",
                "BOSUN_EVENTS_FAST_DEBOUNCE_SECONDS": "30",
                "BOSUN_EVENTS_FAST_MAX_WAIT_SECONDS": "120",
                "BOSUN_EVENTS_AWAY_MINUTES": "60",
                "BOSUN_EVENTS_AWAY_DEBOUNCE_SECONDS": "1800",
                "BOSUN_EVENTS_AWAY_MAX_WAIT_SECONDS": "7200",
                "BOSUN_EVENTS_MAX_LINES": "5",
                "BOSUN_EVENTS_INLINE_CHARS": "300",
            }
        )
        self.assertEqual(
            config.lanes,
            Lanes(
                Timing(600, 1200),
                Timing(30, 120),
                Timing(1800, 7200),
                frozenset({"slack", "waiting", "review"}),
                60,
            ),
        )
        self.assertEqual(config.render, Render(inline_chars=300, max_lines=5))

    def test_bad_lane_and_size_settings_are_refused(self) -> None:
        for name, value, error in (
            ("BOSUN_EVENTS_FAST_KINDS", "slack gossip", "unknown event type.*gossip"),
            ("BOSUN_EVENTS_INLINE_CHARS", "20", "at least 80"),
            ("BOSUN_EVENTS_MAX_LINES", "0", "at least 1"),
            ("BOSUN_EVENTS_AWAY_MINUTES", "-5", "at least 0"),
        ):
            with self.subTest(name=name), self.assertRaisesRegex(event_model.EventsError, error):
                Config.from_env({**ENV, name: value})

    def test_an_empty_fast_lane_is_allowed(self) -> None:
        self.assertEqual(
            Config.from_env({**ENV, "BOSUN_EVENTS_FAST_KINDS": ""}).lanes.fast_kinds, frozenset()
        )

    def test_facts_from_json(self) -> None:
        data = {
            "orchestrator": {
                "pid": 7,
                "name": "o-1",
                "expected_name": "o-2",
                "blocked": "typing",
                "typed_minutes": 4,
            },
            "client_idle_minutes": None,
            "windows": [{"name": "exporter", "agent_pid": 8}, {"name": "shell", "agent_pid": None}],
        }
        facts = Facts.from_json(json.loads(json.dumps(data)))
        self.assertEqual(
            (facts.orchestrator.pid, facts.windows, facts.client_idle_minutes), (7, (("exporter", 8),), None)
        )
        self.assertEqual(facts.orchestrator.blocked, "typing")
        self.assertEqual(facts.orchestrator.typed_minutes, 4.0)
        text = Facts.from_json({"orchestrator": {"typed_minutes": "4"}})
        self.assertIsNone(text.orchestrator.typed_minutes)


if __name__ == "__main__":
    unittest.main()


class PromptHookTest(DispatcherTestCase):
    """The orchestrator's prompt hook attaches the pending events to the prompt it is about to take: each
    exactly once, never one a send is delivering, never one it caused itself, and nothing lost to a crash."""

    def attach(self, now: datetime = NOW) -> list[str]:
        said: list[str] = []
        events.attach_to_prompt(self.state_dir, ORCH, RENDER, now, said.append)
        return said

    def test_a_report_that_arrives_mid_conversation_goes_with_the_next_prompt_once(self) -> None:
        self.event(5, summary="pushed the CSV fix")
        said = self.attach()
        self.assertEqual(len(said), 1)
        self.assertIn("pushed the CSV fix", said[0])
        self.assertIn("not part of it, and not from me", said[0])
        self.assertTrue(self.state().delivered["0001"].startswith(events.VIA_PROMPT))
        self.assertEqual(self.attach(NOW + timedelta(seconds=10)), [])  # the next prompt: nothing again
        self.assertEqual(self.dispatch(NOW + timedelta(seconds=600)), "")  # nor a send
        self.assertEqual(self.sent, [])

    def test_no_lane_or_gate_holds_it_back(self) -> None:
        self.records[ORCH_PID] = record("busy", 1)  # the dispatcher would wait; a prompt goes now
        self.event(1)
        self.assertEqual(len(self.attach()), 1)

    def test_nor_does_it_count_against_the_hourly_budget(self) -> None:
        for _ in range(5):
            self.event(1)
            self.attach()
        self.assertEqual(self.state().deliveries_on(NOW.date()), 0)
        self.assertEqual([d["via"] for d in self.state().deliveries], [events.VIA_PROMPT] * 5)

    def test_events_the_orchestrator_caused_are_never_attached(self) -> None:
        self.event(5, origin=ORCH)
        self.assertEqual(self.attach(), [])
        self.assertTrue(self.state().delivered["0001"].startswith(events.VIA_OWN))

    def test_the_events_a_send_is_delivering_are_left_to_it(self) -> None:
        # The send's paste fires this very hook: without the claim, the orchestrator would get them twice.
        self.event(100)
        during: list[list[str]] = []

        def transport(_config: Config, message: str) -> str | None:
            self.sent.append(message)
            during.append(self.attach())  # the hook, run by the paste, while the send is in flight
            return None

        inputs = Inputs(self.config, self.facts(), NOW, self.records.get, {events.VIA_SEND: transport})
        self.assertEqual(events.dispatch(inputs, False), f"delivered 1 event(s) to {ORCH}")
        self.assertEqual((len(self.sent), during), (1, [[]]))
        state = self.state()
        self.assertEqual((state.in_flight, state.delivered["0001"].split()[0]), ({}, events.VIA_SEND))

    def test_an_event_that_arrives_during_a_send_goes_with_its_prompt(self) -> None:
        self.event(100, summary="first")
        during: list[list[str]] = []

        def transport(_config: Config, message: str) -> str | None:
            self.event(0, summary="second")
            during.append(self.attach())
            return None

        inputs = Inputs(self.config, self.facts(), NOW, self.records.get, {events.VIA_SEND: transport})
        events.dispatch(inputs, False)
        self.assertEqual(len(during[0]), 1)
        self.assertIn("second", during[0][0])
        self.assertNotIn("first", during[0][0])
        # The send's own record after the paste keeps the hook's mark: neither goes again.
        delivered = self.state().delivered
        self.assertEqual((delivered["0001"].split()[0], delivered["0002"].split()[0]), ("send", "prompt"))
        self.sent.clear()
        self.assertEqual(self.dispatch(NOW + timedelta(seconds=600)), "")
        self.assertEqual((self.sent, self.attach(NOW + timedelta(seconds=600))), ([], []))

    def test_a_failed_send_leaves_its_events_for_the_next_prompt(self) -> None:
        self.event(100)
        self.failure = "window 'orchestrator' is waiting"
        self.dispatch()
        self.assertEqual(self.state().in_flight, {})
        self.assertEqual(len(self.attach(NOW + timedelta(seconds=5))), 1)

    def test_a_send_that_crashed_gives_its_events_back_after_a_while(self) -> None:
        self.event(100)
        with events.locked(self.state_dir) as directory:
            state = events.State.load(directory)
            state.in_flight = {"at": NOW.isoformat(timespec="seconds"), "events": ["0001"]}
            state.save(directory)
        self.assertEqual(self.attach(NOW + timedelta(seconds=60)), [])
        later = NOW + timedelta(seconds=events.IN_FLIGHT_SECONDS + 1)
        self.assertEqual(len(self.attach(later)), 1)

    def test_a_crash_before_the_mark_gives_them_again_never_loses_them(self) -> None:
        self.event(5)

        def crash(_text: str) -> None:
            raise RuntimeError("the hook died while printing")

        with self.assertRaises(RuntimeError):
            events.attach_to_prompt(self.state_dir, ORCH, RENDER, NOW, crash)
        self.assertEqual(self.state().delivered, {})
        self.assertEqual(len(self.attach()), 1)

    def test_a_held_lock_attaches_nothing_and_keeps_the_events(self) -> None:
        self.event(5)
        with (
            mock.patch.object(events, "PROMPT_LOCK_SECONDS", 0.1),
            events.locked(self.state_dir),
            self.assertRaises(events.LockBusy),
        ):
            self.attach()
        self.assertEqual(len(self.attach()), 1)

    def test_the_command_prints_only_the_summary_and_always_exits_0(self) -> None:
        self.event(5, summary="pushed the CSV fix")
        env = {**ENV, "BOSUN_STATE_DIR": str(self.state_dir)}
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(sys, "stdin", io.StringIO('{"prompt": "hi"}')),
            mock.patch.object(sys, "stdout", out),
            mock.patch.object(sys, "stderr", err),
        ):
            self.assertEqual(events.prompt_hook(self.state_dir, os.environ, NOW), 0)
        self.assertIn("pushed the CSV fix", out.getvalue())
        self.assertIn("attached 1 event(s)", err.getvalue())

    def test_nothing_goes_with_bosuns_update_prompts(self) -> None:
        # Their turn does only what they ask, then the window restarts: the events wait for the next prompt.
        self.event(5)
        for template in (update_agents.TAKE_STOCK_PROMPT, update_agents.UPDATE_PROMPT):
            prompt = template.split("{", 1)[0] + "a1 -> b2 ..."
            out = io.StringIO()
            with (
                mock.patch.object(sys, "stdin", io.StringIO(json.dumps({"prompt": prompt}))),
                mock.patch.object(sys, "stdout", out),
            ):
                self.assertEqual(events.prompt_hook(self.state_dir, ENV, NOW), 0)
            self.assertEqual(out.getvalue(), "")
        self.assertEqual(len(self.attach()), 1)

    def test_the_command_fails_quietly_on_an_unreadable_state(self) -> None:
        directory = events.events_dir(self.state_dir)
        directory.mkdir(parents=True)
        (directory / events.STATE_FILE).write_text("{broken")
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(sys, "stdin", io.StringIO("")),
            mock.patch.object(sys, "stdout", out),
            mock.patch.object(sys, "stderr", err),
        ):
            self.assertEqual(events.prompt_hook(self.state_dir, ENV, NOW), 0)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("ERROR: events were not attached", err.getvalue())
