"""Unit tests for an approval typed in a window that waits for nothing (lib/misplaced_approval.py): run
through the prompt hook and the phone report's own facts. Fictional data: acme's invoice exporter."""

from __future__ import annotations

import io
import json
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import events
import hook
import ledger
import misplaced_approval as misplaced
import phone_live
import phone_proposals
import phone_report
import prompt_bridge
import signals


WINDOW = "exporter"
DONE = "The export fix is merged. Nothing is left here."


class World:
    """A state folder with the ledger, the window's transcript and its hook."""

    def __init__(self, root: Path) -> None:
        self.state = root
        self.env = {
            "BOSUN_STATE_DIR": str(root),
            "BOSUN_LOG_DIR": str(root / "logs"),
            "BOSUN_EVENTS_ENABLED": "1",
            "BOSUN_HOOK_SYNC": "1",
        }
        self.transcript = root / "s-1.jsonl"
        self.says(DONE)

    def says(self, text: str) -> None:
        at = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
        message = {"role": "assistant", "content": [{"type": "text", "text": text}]}
        self.transcript.write_text(
            json.dumps({"type": "assistant", "timestamp": at, "message": message}) + "\n"
        )

    def ledger(self, *argv: str) -> str:
        args = ledger.build_parser().parse_args(argv)
        return str(args.func(args))

    def spawned(self, title: str) -> str:
        """A proposed task, which waits for my yes; its id."""
        self.ledger("spawn", "--title", title, "--ask", "do it", "--via", "slack:C0000000000")
        items = json.loads(ledger.STORE.ledger_file.read_text())["items"].values()
        task = next(str(item["id"]) for item in items if item["title"] == title)
        self.ledger("propose", task, f"Accept {title}")
        return task

    def types(self, prompt: str, prompt_id: str = "p-1", **over: str) -> None:
        payload = {
            "hook_event_name": "UserPromptSubmit",
            "session_id": "s-1",
            "prompt_id": prompt_id,
            "transcript_path": str(self.transcript),
            "prompt": prompt,
            **over,
        }
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(payload))):
            assert hook.main(["user-prompt", "--window", WINDOW], self.env) == 0

    def notices(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """The asks the phone's report makes of the notices now."""
        items = phone_live.ledger_items(self.state)
        found = misplaced.current(self.state, misplaced.waiting(items), now or datetime.now(UTC))
        return [phone_report._notice(FACTS, notice)[1] for notice in found]

    def log(self) -> str:
        return "".join(path.read_text() for path in (self.state / "logs").glob("hook-*.log"))


def held_back(world: World, why: str) -> bool:
    """No notice, for the reason given: never only because the test left nothing waiting."""
    return world.notices() == [] and f"in the wrong window: {why}\n" in world.log()


FACTS = phone_report.PhoneFacts(
    deployment="acme",
    mac_name=None,
    bosun_version="1",
    running=True,
    since=None,
    schedule=None,
    wake_locked=None,
    update_available=None,
    idle_seconds=0,
    now=datetime(2026, 12, 30, 9, 0, tzinfo=UTC),
    windows=(),
    watch=(),
    window="orchestrator",
)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    made = World(tmp_path)
    for key, value in made.env.items():
        monkeypatch.setenv(key, value)
    ledger.configure(str(tmp_path))
    return made


# ---- the three conditions ----------------------------------------------------------------------------------


def test_an_approval_in_a_window_that_waits_for_nothing_is_told_on_the_phone(world: World) -> None:
    world.spawned("Round the totals")
    world.spawned("Archive the old exports")
    world.types("Approved all")
    [ask] = world.notices()
    assert ask["body"] == (
        'Your "Approved all" went to the exporter window and approved nothing. 2 items still wait: answer '
        "them here or in the orchestrator."
    )
    assert (ask["kind"], ask["category"], ask["options"], ask["takesText"]) == (
        "dialog",
        "ASK_AT_MAC",
        [],
        False,
    )
    assert (ask["held"], ask["heldUntil"]) == (False, None)  # at once, though the Mac is in use
    assert ask["window"] == "orchestrator"
    assert "it approved nothing: a notice for the phone, 2 waiting" in world.log()


def test_one_item_is_said_as_one(world: World) -> None:
    world.spawned("Round the totals")
    world.types("approved")
    assert world.notices()[0]["body"].endswith("1 item still waits: answer it here or in the orchestrator.")


def test_an_open_decision_waits_too(world: World) -> None:
    ledger.cmd_upsert(
        ledger.build_parser().parse_args(["upsert", "mypr:acme/web#7", "--kind", "my-pr", "--title", "T"])
    )
    world.ledger(
        "decide", "mypr:acme/web#7", "--subject", "Round per line?", "--option", "yes", "--option", "no"
    )
    world.types("approved")
    assert len(world.notices()) == 1


def test_nothing_is_said_when_nothing_waits(world: World) -> None:
    world.types("Approved all")
    assert held_back(world, "nothing waits")


@pytest.mark.parametrize(
    "said",
    [
        "Shall I delete the old exports?",
        "The PR is ready to merge on your approval.",
        "Still waiting on your go for the rounding fix.",
    ],
)
def test_nothing_is_said_when_the_window_s_last_reply_asks(world: World, said: str) -> None:
    world.spawned("Round the totals")
    world.says(said)
    world.types("approved")
    assert held_back(world, "the window's last reply asks for something")


def test_a_question_mark_in_code_or_an_address_asks_nothing(world: World) -> None:
    world.spawned("Round the totals")
    world.says("Fixed `total ?? 0`, see https://example.com/log?run=7.\n```\nwhy?\n```")
    world.types("approved")
    assert len(world.notices()) == 1


def test_nothing_is_said_when_the_window_holds_an_item(world: World) -> None:
    world.spawned("Round the totals")
    task = world.spawned("Archive the old exports")
    world.ledger("transition", task, "accepted", "--note", "x", "--evidence", "user: yes")
    world.ledger("record-delegation", task, "--window", WINDOW, "--task", "implement")
    world.types("approved")
    assert held_back(world, "the window holds an item")


def test_nothing_is_said_when_the_window_has_a_decision_open(world: World) -> None:
    task = world.spawned("Round the totals")
    with mock.patch.object(ledger.STORE, "caller_window", WINDOW):
        world.ledger("decide", task, "--subject", "Round per line?", "--option", "yes", "--option", "no")
    world.types("approved")
    assert held_back(world, "the window has a decision open")


def test_nothing_is_said_while_a_command_is_held_for_the_phone(world: World) -> None:
    world.spawned("Round the totals")
    prompt_bridge.request(world.state, WINDOW, "toolu-1", "s-1", "Bash")
    world.types("approved")
    assert held_back(world, "the window waits at a prompt")
    # one no hook touches any more was answered, or its window is gone
    long_ago = time.time() - prompt_bridge.FRESH_SECONDS - 60
    os.utime(prompt_bridge.path(world.state, WINDOW, "toolu-1", "json"), (long_ago, long_ago))
    world.types("approved", "p-2")
    assert len(world.notices()) == 1


def test_nothing_is_said_when_the_window_waits_at_a_question(world: World) -> None:
    world.spawned("Round the totals")
    asked = {
        "at": datetime.now(UTC).isoformat(),
        "session": "s-1",
        "event": signals.PERMISSION_REQUEST,
        "kind": "AskUserQuestion",
        "detail": "Which rounding",
    }
    path = signals.signals_path(world.state, WINDOW)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asked) + "\n")
    world.types("approved")
    assert held_back(world, "the window waits at a prompt")


def test_nothing_is_said_when_the_last_reply_cannot_be_read(world: World) -> None:
    world.spawned("Round the totals")
    world.types("approved", transcript_path="")
    world.types("approved", "p-2", transcript_path=str(world.state))
    assert held_back(world, "the window's last reply is not known")
    world.types("approved", "p-3", transcript_path=str(world.state / "new.jsonl"))  # a session's first prompt
    assert len(world.notices()) == 1


def test_a_message_from_the_phone_gets_none(world: World) -> None:
    world.spawned("Round the totals")
    events.note_phone(world.state, WINDOW, "approved", datetime.now(UTC))
    world.types("approved")
    assert world.notices() == [] and "(from the phone) recorded" in world.log()


@pytest.mark.parametrize(
    "text",
    [
        "approved",
        "Approved.",
        "approved all",
        "yes to all",
        "1 and 3 approved",
        "Re 1 - approved\nre 2 - approved",
        "Item 1 approved. Item 2 approved.",
        "Approved all three",
        "yes to 1",
        "Proved all of 9, yes.",
    ],
)
def test_a_short_approval(text: str) -> None:
    assert misplaced.is_short_approval(text)


@pytest.mark.parametrize(
    "text",
    [
        "approved, and then run the export",
        "approved all PRs of the exporter, but wait for the last one",
        "yes",
        "all 3",
        "not approved",
        "I approved 1 on the phone",
        "go ahead",
        "",
        "approved " * 41,
    ],
)
def test_no_short_approval(text: str) -> None:
    assert not misplaced.is_short_approval(text)


# ---- once per prompt, and until I answer -------------------------------------------------------------------


def test_one_notice_per_prompt(world: World) -> None:
    world.spawned("Round the totals")
    world.types("approved")
    world.types("approved")  # the hook run again for the same prompt
    assert len({ask["id"] for ask in world.notices()}) == len(world.notices()) == 1
    world.types("approved", "p-2")
    assert len({ask["id"] for ask in world.notices()}) == 2


def test_it_goes_once_one_of_them_is_answered_and_not_for_a_new_one(world: World) -> None:
    first = world.spawned("Round the totals")
    world.spawned("Archive the old exports")
    world.types("approved")
    world.spawned("Another one")
    assert len(world.notices()) == 1
    world.ledger("transition", first, "accepted", "--note", "x", "--evidence", "user: yes")
    assert world.notices() == []


def test_an_approval_the_session_scheduled_is_skipped_before_this_check(world: World) -> None:
    world.spawned("Round the totals")
    call = {"type": "tool_use", "id": "toolu_1", "name": "CronCreate", "input": {"prompt": "Approved all"}}
    with world.transcript.open("a") as transcript:
        transcript.write(json.dumps({"type": "assistant", "message": {"content": [call]}}) + "\n")
    world.types("Approved all")
    assert world.notices() == [] and "wrong window" not in world.log()
    assert "skipped in exporter: scheduled by the session" in world.log()
    world.types("approved", "p-2")  # typed in the same session: told as ever
    assert len(world.notices()) == 1


def test_part_of_a_longer_message_gets_none(world: World) -> None:
    world.spawned("Round the totals")
    world.types("approved, and then run the export for October")
    assert world.notices() == [] and "wrong window" not in world.log()


def test_it_goes_after_a_day(world: World) -> None:
    world.spawned("Round the totals")
    world.types("approved")
    assert len(world.notices(datetime.now(UTC) + timedelta(hours=23))) == 1
    assert world.notices(datetime.now(UTC) + timedelta(hours=25)) == []


@pytest.mark.parametrize("text", ["not json", "{}", '[{"at": "x"}]', "[1]"])
def test_a_file_that_cannot_be_read_is_no_notice_and_the_next_one_is_kept(world: World, text: str) -> None:
    world.spawned("Round the totals")
    (world.state / misplaced.NOTICES_FILE).write_text(text)
    assert world.notices() == []
    world.types("approved")
    assert len(world.notices()) == 1


# ---- it is information only --------------------------------------------------------------------------------


def test_it_approves_and_answers_nothing(world: World) -> None:
    """The ledger with the notice is the one without it: only the `user-said` record, on no item."""
    task = world.spawned("Round the totals")
    world.ledger("decide", task, "--subject", "Round per line?", "--option", "yes", "--option", "no")
    before = json.loads(ledger.STORE.ledger_file.read_text())
    world.types("Approved all")
    after = json.loads(ledger.STORE.ledger_file.read_text())
    assert len(world.notices()) == 1
    assert after["items"] == before["items"]
    [said] = after["said"]
    assert (said["text"], said["items"], said["also_held"]) == ("Approved all", [], [])


def test_the_notice_is_no_ask_the_phone_can_answer(world: World) -> None:
    world.spawned("Round the totals")
    world.types("approved")
    [ask] = world.notices()
    items = {str(item["id"]): item for item in phone_live.ledger_items(world.state)}
    assert phone_proposals.find(items, ask["id"]) is None
    assert phone_proposals.find_offer(items, ask["id"]) is None


def test_a_failure_leaves_the_record_as_it_was(world: World) -> None:
    world.spawned("Round the totals")
    with mock.patch.object(misplaced, "keep", side_effect=OSError("disk full")):
        world.types("approved")
    assert json.loads(ledger.STORE.ledger_file.read_text())["said"][0]["text"] == "approved"
    assert "[hook] ERROR: no check for an approval in the wrong window, in exporter: disk full" in world.log()
    assert f"user-said in {WINDOW} recorded on no item" in world.log()


def test_the_words_are_what_i_typed_on_one_line(world: World) -> None:
    world.spawned("Round the totals")
    world.types("re 1 - approved\nre 2 - approved")
    assert world.notices()[0]["body"].startswith(
        'Your "re 1 - approved re 2 - approved" went to the exporter window'
    )
