"""A repo window that stopped on an API error with work unfinished (lib/failed_turns.py): its event, once per
failed turn, and its line in `bosun context`'s Stuck section. Transcripts are fictional, their entries in the
shapes Claude Code and Codex write."""

from __future__ import annotations

import io
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agent_state
import agy_state
import claude_state
import codex_state
import events
import failed_turns
import ledger
import stuck_items
from event_model import Event


ERROR = "API Error: The response stopped arriving. The response above may be incomplete."
FAILED_AT = datetime(2026, 1, 5, 10, 0, tzinfo=UTC)
NOW = FAILED_AT + timedelta(minutes=3)
PID, ORCHESTRATOR_PID = 4343, 4242
TASK, OTHER = "task:2026-01-05/aaaaaa", "task:2026-01-05/bbbbbb"


def iso(at: datetime) -> str:
    return at.isoformat(timespec="seconds")


def said(kind: str, text: str, at: datetime = FAILED_AT, **more: Any) -> dict[str, Any]:
    return {
        "type": kind,
        "timestamp": iso(at),
        "message": {"content": [{"type": "text", "text": text}]},
        **more,
    }


def prompt(text: str, minutes: float = 1, **more: Any) -> dict[str, Any]:
    return said("user", text, FAILED_AT + timedelta(minutes=minutes), **more)


def reply(text: str, minutes: float = 0) -> dict[str, Any]:
    return said("assistant", text, FAILED_AT + timedelta(minutes=minutes))


def failure(minutes: float = 0, text: str = ERROR, **more: Any) -> dict[str, Any]:
    at = FAILED_AT + timedelta(minutes=minutes)
    fields = {"isApiErrorMessage": True, "error": "server_error", "apiError": "stream_idle_timeout"}
    return said("assistant", text, at, **{**fields, **more})


BEFORE = (prompt("Fix the export", -9), reply("Looking at the exporter", -8))


class World:
    """The ledger's items, a state folder, and the exporter window's session."""

    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.state_dir = folder / "state"
        self.transcript = folder / "session.jsonl"
        self.status, self.idle_since = "idle", FAILED_AT
        self.monkeypatch = monkeypatch
        self.real_record = agent_state.record
        monkeypatch.setattr(agent_state, "record", self.record)
        monkeypatch.setattr(claude_state, "transcript_of", lambda _entry: self.transcript)
        self.items: dict[str, Any] = {}
        self.real_load = ledger.load
        monkeypatch.setattr(ledger, "load", lambda: {"items": self.items})
        self.write(*BEFORE, failure())

    def record(self, _pid: int | str) -> dict[str, Any]:
        since = self.idle_since.timestamp() * 1000
        return {
            "status": self.status, "statusUpdatedAt": since, "sessionId": "s1",
            "harness": claude_state.HARNESS,
        }  # fmt: skip

    def write(self, *entries: dict[str, Any]) -> None:
        self.transcript.write_text("".join(json.dumps(entry) + "\n" for entry in entries))

    def holds(self, item_id: str, *activity: tuple[str, float], window: str = "exporter") -> None:
        """<window> was handed <item_id> 10 minutes before the failure, then <activity>: (event, minutes)."""
        handed = [("delegated", -10.0), *activity]
        history = [
            {"at": iso(FAILED_AT + timedelta(minutes=m)), "event": event, "note": ""} for event, m in handed
        ]
        self.items[item_id] = {
            "id": item_id, "kind": "task", "state": "delegated", "history": history,
            "delegation": {"window": window},
        }  # fmt: skip

    def run(self, now: datetime = NOW) -> list[Event]:
        """A run of the check as `bosun events` makes it; the events queued so far."""
        windows = [
            {"name": "orchestrator", "agent_pid": ORCHESTRATOR_PID},
            {"name": "exporter", "agent_pid": PID},
        ]
        self.monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"windows": windows})))
        env = {
            "BOSUN_STATE_DIR": str(self.state_dir), "BOSUN_ORCHESTRATOR": "orchestrator",
            "BOSUN_EVENTS_NOW": str(now.timestamp()),
        }  # fmt: skip
        assert failed_turns.main(env) == 0
        return events.read_queue(events.events_dir(self.state_dir))

    def stuck(self, now: datetime = NOW) -> list[str]:
        return stuck_items.failed_lines([("exporter", PID)], now, self.items)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    made = World(tmp_path, monkeypatch)
    made.holds(TASK, ("working", -9))
    return made


def test_a_turn_that_ended_on_an_api_error_with_a_working_item_is_reported_once(world: World) -> None:
    (event,) = world.run()
    assert (event.type, event.window, event.item) == ("waiting", "exporter", TASK)
    assert ERROR in event.summary and "with " + TASK + " unfinished" in event.summary
    assert f"bosun delegate --update {TASK} --details '" in event.summary
    assert "Check what is already done, then carry on" in event.summary
    assert len(world.run(NOW + timedelta(minutes=1))) == 1
    assert len(world.run(NOW + timedelta(days=9))) == 1


def test_stuck_shows_the_same_line_for_as_long_as_it_lasts(world: World) -> None:
    (event,) = world.run()
    assert world.stuck() == [f"- exporter is {event.summary}"] == world.stuck(NOW + timedelta(hours=5))
    world.write(*BEFORE, failure(), prompt("carry on"), reply("Done", 2))
    assert world.stuck() == []


@pytest.mark.parametrize(
    "after",
    [
        pytest.param([reply("The export is fixed")], id="a normal end"),
        pytest.param([failure(), prompt("carry on"), reply("Done", 2)], id="a new turn that ended"),
        pytest.param([failure(), prompt("carry on")], id="a new turn with no reply yet"),
        pytest.param(
            [failure(), prompt("<task-notification>x", origin={"kind": "task-notification"})],
            id="a background task's turn",
        ),
        pytest.param([failure(-1), reply("Retried, and done")], id="an error it got over in the turn"),
    ],
)
def test_a_normal_end_or_an_error_followed_by_a_new_turn_is_not(
    world: World, after: list[dict[str, Any]]
) -> None:
    world.write(*BEFORE, *after)
    assert world.run() == [] and world.stuck() == []


def test_a_command_claude_code_runs_itself_and_a_subagents_reply_begin_no_turn(world: World) -> None:
    world.write(
        *BEFORE,
        failure(),
        {"type": "system", "subtype": "turn_duration", "timestamp": iso(FAILED_AT)},
        prompt("<local-command-caveat>The command below", isMeta=True),
        prompt("<command-name>/login</command-name>"),
        prompt("<local-command-stdout>Login successful</local-command-stdout>"),
        said("assistant", "A subagent's reply", NOW, isSidechain=True),
    )
    assert len(world.run()) == 1


def test_a_second_failed_turn_is_reported_too(world: World) -> None:
    world.run()
    world.write(
        *BEFORE, failure(), prompt("carry on"), failure(5, "API Error: Connection lost mid-response.")
    )
    world.idle_since = FAILED_AT + timedelta(minutes=5)
    assert len(world.run(FAILED_AT + timedelta(minutes=6))) == 1
    found = world.run(FAILED_AT + timedelta(minutes=7))
    assert len(found) == 2 and "Connection lost" in found[1].summary


@pytest.mark.parametrize(
    ("status", "minutes", "reported"),
    [("idle", 1.9, 0), ("idle", 2, 1), ("shell", 2, 1), ("busy", 9, 0), ("waiting", 9, 0)],
)
def test_only_a_window_whose_turn_is_over_for_two_minutes(
    world: World, status: str, minutes: float, reported: int
) -> None:
    world.status = status
    assert len(world.run(FAILED_AT + timedelta(minutes=minutes))) == reported


def test_an_item_handed_over_without_a_working_mark_counts(world: World) -> None:
    world.holds(TASK)
    assert len(world.run()) == 1


@pytest.mark.parametrize("end", ["report", "idle"])
def test_an_item_reported_or_put_aside_does_not(world: World, end: str) -> None:
    world.holds(TASK, ("working", -9), (end, -1))
    assert world.run() == [] and world.stuck() == []


def test_a_report_on_one_item_leaves_the_other_unfinished(world: World) -> None:
    world.holds(OTHER, ("working", -9), ("report", -9))  # the same second as TASK's mark
    (event,) = world.run()
    assert event.item == TASK


def test_a_window_that_holds_nothing_and_the_orchestrator_are_left_out(world: World) -> None:
    world.holds(TASK, ("working", -9), window="orchestrator")
    assert world.run() == []


def test_an_unreadable_ledger_is_said_and_queues_nothing(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.monkeypatch.setattr(ledger, "load", world.real_load)
    world.state_dir.mkdir()
    (world.state_dir / "ledger.json").write_text("{broken")
    world.monkeypatch.setattr(
        sys, "stdin", io.StringIO('{"windows": [{"name": "exporter", "agent_pid": 1}]}')
    )
    env = {"BOSUN_STATE_DIR": str(world.state_dir), "BOSUN_EVENTS_NOW": str(NOW.timestamp())}
    assert failed_turns.main(env) == 2
    assert "failed turns: " in capsys.readouterr().err
    assert events.read_queue(events.events_dir(world.state_dir)) == []


def rollout(folder: Path, *payloads: dict[str, Any]) -> dict[str, Any]:
    path = folder / "rollout.jsonl"
    lines = [json.dumps({"timestamp": iso(FAILED_AT), "type": "event_msg", "payload": p}) for p in payloads]
    path.write_text("\n".join(lines) + "\n")
    return {"transcript": str(path)}


STARTED = {"type": "task_started"}
LIMIT = {"message": "You've hit your usage limit.", "codex_error_info": "usage_limit_exceeded"}
CODEX_FAILED = {"type": "task_complete", "last_agent_message": None, "error": LIMIT}


def test_a_codex_turn_that_completed_with_an_error_failed(tmp_path: Path) -> None:
    failed = codex_state.failed_turn(rollout(tmp_path, STARTED, CODEX_FAILED))
    assert failed is not None
    assert (failed.at, failed.text) == (FAILED_AT, LIMIT["message"])


@pytest.mark.parametrize(
    "later",
    [
        [{"type": "task_complete", "last_agent_message": "Done"}],
        [CODEX_FAILED, STARTED],
        [CODEX_FAILED, STARTED, {"type": "turn_aborted"}],
    ],
)
def test_another_codex_turn_did_not(tmp_path: Path, later: list[dict[str, Any]]) -> None:
    assert codex_state.failed_turn(rollout(tmp_path, STARTED, *later)) is None


def test_a_codex_window_is_reported_from_its_own_record(world: World, tmp_path: Path) -> None:
    """The record is the one codex_state builds of a running Codex, through the dispatch by agent."""
    path = Path(rollout(tmp_path, STARTED, CODEX_FAILED)["transcript"])
    patch = world.monkeypatch.setattr
    patch(codex_state, "command_line", lambda _pid: "codex")
    patch(codex_state, "running_version", lambda _program, _meta: "0.174.0")
    patch(claude_state, "record", lambda _pid: None)
    patch(codex_state, "record", lambda pid: codex_state.build_record(pid, path, None))
    patch(agent_state, "record", world.real_record)
    assert world.run(FAILED_AT + timedelta(minutes=1.9)) == []
    (event,) = world.run(FAILED_AT + timedelta(minutes=2))
    assert (event.window, event.item) == ("exporter", TASK) and LIMIT["message"] in event.summary
    assert len(world.run()) == 1


def test_a_secret_in_the_error_is_left_out(world: World, tmp_path: Path) -> None:
    said_error = "API Error: aws_secret_access_key = " + "made" * 10
    world.write(*BEFORE, failure(text=said_error))
    (event,) = world.run()
    codex = codex_state.failed_turn(rollout(tmp_path, {**CODEX_FAILED, "error": {"message": said_error}}))
    assert codex is not None
    for text in (event.summary, codex.text):
        assert "aws_secret_access_key = <redacted>" in text and "mademade" not in text


def test_agy_is_not_known() -> None:
    assert agy_state.failed_turn({"transcript": None}) is None


def test_the_windows_that_run_an_agent_are_read_from_the_shells_lines() -> None:
    assert stuck_items.agent_windows("exporter\t4343\ncheckin\t\n") == [("exporter", 4343)]
