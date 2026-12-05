"""Unit tests for lib/phone_notes.py: Other… on a proposal from the phone, my own words recorded on the item
and sent to the orchestrator, never an approval (docs/design/phone-relay.md, "Other…: your own words about a
proposal"), in a real scratch ledger."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

import event_summary
import events
import guard
import ledger
import ledger_changes
import phone_answer
import phone_notes
import phone_proposals
import phone_report
import pytest
from update_gate import WriteRefused


PR = "mypr:acme/web#9"
PR_URL = "https://github.com/acme/web/pull/9"
MERGE = f"gh pr merge {PR_URL} --squash --delete-branch"
SLACK_ITEM = "task:2026-12-05/dddddd"
ON = {"BOSUN_ORCHESTRATOR": "orchestrator", "BOSUN_EVENTS_ENABLED": "1"}
OFF = {"BOSUN_ORCHESTRATOR": "orchestrator", "BOSUN_EVENTS_ENABLED": "0"}
WORDS = "approve, but squash it into one commit first"


def run(*argv: str) -> Any:
    args = ledger.build_parser().parse_args(list(argv))
    return args.func(args)


@pytest.fixture
def state(tmp_path: Path) -> Iterator[Path]:
    directory = tmp_path / "state"
    ledger.configure(directory)
    run("upsert", PR, "--kind", "my-pr", "--title", "VAT breakdown", "--url", PR_URL)
    run("propose", PR, "--run", MERGE)
    yield directory
    ledger.configure(directory)


def items(directory: Path) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((directory / "ledger.json").read_text())["items"]
    return found


def ask_of(directory: Path, item_id: str) -> str:
    facts = phone_proposals.facts_of(items(directory)[item_id])
    assert facts is not None
    return phone_report.proposal_ask_id(facts)


class Sent:
    def __init__(self, takes: bool = True) -> None:
        self.messages: list[tuple[str, str]] = []
        self.takes = takes

    def __call__(self, window: str, text: str) -> bool:
        self.messages.append((window, text))
        return self.takes


def note(
    directory: Path,
    ask_id: str,
    text: str = WORDS,
    record: str = "",
    env: dict[str, str] | None = None,
    sent: Sent | None = None,
) -> phone_answer.Outcome:
    outcome = phone_notes.write(
        directory, phone_notes.Note(ask_id, text, record or ask_id), env or ON, sent or Sent()
    )
    ledger.configure(directory)
    return outcome


def guard_allows(directory: Path, tmp_path: Path, command: str) -> bool:
    transcript = tmp_path / "session.jsonl"
    transcript.touch()
    env = {
        "BOSUN_STATE_DIR": str(directory),
        "BOSUN_ORCHESTRATOR": "orchestrator",
        "BOSUN_APPROVALS_ENABLED": "1",
    }
    event = {"tool_name": "Bash", "tool_input": {"command": command}, "transcript_path": str(transcript)}
    result = guard.respond("--permission-request", event, env)
    ledger.configure(directory)
    return result is not None


def test_the_words_are_a_note_on_the_item_and_approve_nothing(state: Path, tmp_path: Path) -> None:
    before = items(state)[PR]["proposal"]
    outcome = note(state, ask_of(state, PR), record="answer-record-1")
    assert (outcome.exit, outcome.window, outcome.error) == (phone_answer.OK, "orchestrator", None)
    item = items(state)[PR]
    assert item["proposal"] == before  # untouched: no approval, not dropped
    entry = item["history"][-1]
    assert (entry["event"], entry["note"], entry["via"], entry["answer"]) == (
        "phone-note",
        WORDS,
        "phone",
        "answer-record-1",
    )
    assert entry["action"] == before["action"]
    assert not guard_allows(state, tmp_path, MERGE)  # "approve, but..." is no approval


def test_the_orchestrator_hears_the_words_marked_as_no_approval(state: Path) -> None:
    note(state, ask_of(state, PR))
    (event,) = events.read_queue(events.events_dir(state))
    assert (event.type, event.item, event.window, event.detail) == ("phone-answer", PR, "orchestrator", WORDS)
    text = event_summary.compose([event], event_summary.Render(inline_chars=600, max_lines=10))
    assert "you wrote on the phone about the proposal" in text and "(a note, not an approval)" in text, text
    assert WORDS in text
    assert "never an approval" in event_summary.PHONE_TAIL


def test_with_events_off_the_words_go_to_the_orchestrator_as_a_phone_message(state: Path) -> None:
    sent = Sent()
    outcome = note(state, ask_of(state, PR), env=OFF, sent=sent)
    assert outcome.exit == phone_answer.OK and outcome.confirmed
    ((window, text),) = sent.messages
    assert window == "orchestrator"
    assert text.startswith("From the phone, you wrote on the phone about the proposal")
    assert WORDS in text and f"(proposal on {PR})" in text
    assert len(text) <= phone_notes.ACTION_SHOWN + phone_notes.NOTE_MAX + 200
    assert not events.read_queue(events.events_dir(state))
    # send held it back (a busy window): still recorded, not confirmed
    busy = note(state, ask_of(state, PR), "and rebase it", record="r-2", env=OFF, sent=Sent(takes=False))
    assert busy.exit == phone_answer.OK and not busy.confirmed
    assert items(state)[PR]["history"][-1]["note"] == "and rebase it"


def test_a_proposal_answered_only_at_the_mac_takes_words_too(state: Path) -> None:
    run("upsert", SLACK_ITEM, "--kind", "task", "--title", "Tell the team")
    run("transition", SLACK_ITEM, "accepted", "--note", "taken", "--evidence", "user: yes")
    run("propose", SLACK_ITEM, "--send", "slack", "--channel", "C00000000", "--text", "the summary")
    facts = phone_proposals.facts_of(items(state)[SLACK_ITEM])
    assert facts is not None and not facts.answerable
    assert note(state, ask_of(state, SLACK_ITEM), "reject: not before Monday").exit == phone_answer.OK
    assert items(state)[SLACK_ITEM]["history"][-1]["event"] == "phone-note"
    assert items(state)[SLACK_ITEM]["proposal"] is not None


def test_a_retry_of_the_same_record_is_recorded_once(state: Path) -> None:
    ask = ask_of(state, PR)
    assert note(state, ask, record="answer-record-9").exit == phone_answer.OK
    before = items(state)
    assert note(state, ask, record="answer-record-9").exit == phone_answer.OK
    assert items(state) == before
    assert len(events.read_queue(events.events_dir(state))) == 1


def test_words_about_a_proposal_that_moved_on_record_nothing(state: Path) -> None:
    old = ask_of(state, PR)
    run("propose", PR, "--run", f"gh pr merge {PR_URL} --merge")  # re-proposed: another ask
    before = items(state)
    outcome = note(state, old, record="answer-record-3")
    assert (outcome.exit, outcome.reason) == (phone_answer.GONE, phone_answer.CHANGED)
    assert items(state) == before


@pytest.mark.parametrize(
    "text",
    ["", "   ", "/model opus", "!rm it", "# heading", "x" * (phone_notes.NOTE_MAX + 1)],
)
def test_words_a_phone_message_may_not_carry_are_refused(state: Path, text: str) -> None:
    before = items(state)
    outcome = note(state, ask_of(state, PR), text)
    assert (outcome.exit, outcome.reason) == (phone_answer.REFUSED, phone_answer.TEXT_REFUSED)
    assert items(state) == before


def test_secrets_in_the_words_are_redacted(state: Path) -> None:
    note(state, ask_of(state, PR), "use token ghp_" + "a" * 36 + " for it")
    assert "ghp_" + "a" * 36 not in json.dumps(items(state))


def test_a_write_the_update_refuses_is_tried_again(state: Path) -> None:
    @contextmanager
    def refusing(write: bool) -> Iterator[ledger.Ledger]:
        raise WriteRefused("an update is under way")
        yield {}

    with mock.patch.object(ledger, "locked_ledger", refusing):
        outcome = note(state, ask_of(state, PR))
    assert outcome.exit == phone_answer.NOT_LOCKED


def test_the_note_stays_on_this_mac() -> None:
    """It holds my words, as a prompt's excerpt does: local, never synced (docs/design/sync.md)."""
    assert phone_notes.NOTE_EVENT in ledger_changes.LOCAL_HISTORY_EVENTS
