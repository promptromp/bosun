"""Unit tests for lib/phone_decisions.py and the report's decision asks: an open decision sent to the phone as
a choice, and my answer there recorded on it (docs/design/phone-relay.md, "Decisions on the phone"), in a real
scratch ledger."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock

import event_summary
import events
import ledger
import phone_answer
import phone_decisions
import phone_ids
import phone_report
import pytest
from update_gate import WriteRefused


TASK = "task:2026-12-06/aaaaaa"
OPTIONS = ("6a: one fixture per state", "6b: one fixture, all states")
ON = {"BOSUN_ORCHESTRATOR": "orchestrator", "BOSUN_EVENTS_ENABLED": "1"}
OFF = {"BOSUN_ORCHESTRATOR": "orchestrator", "BOSUN_EVENTS_ENABLED": "0"}


def run(*argv: str) -> Any:
    args = ledger.build_parser().parse_args(list(argv))
    return args.func(args)


@pytest.fixture
def state(tmp_path: Path) -> Iterator[Path]:
    directory = tmp_path / "state"
    ledger.configure(directory)
    run("upsert", TASK, "--kind", "task", "--title", "Contract fixtures")
    run("transition", TASK, "accepted", "--note", "taken", "--evidence", "user: yes")
    yield directory
    ledger.configure(directory)


def items(directory: Path) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((directory / "ledger.json").read_text())["items"]
    return found


def decide(subject: str = "Which fixture layout?", options: tuple[str, ...] = OPTIONS) -> str:
    argv = ["decide", TASK, "--subject", subject, "--details", "6a keeps each state small; 6b is one file"]
    for option in options:
        argv += ["--option", option]
    output: str = run(*argv)
    return output.splitlines()[0]


def only_facts(directory: Path) -> phone_report.DecisionFacts:
    (facts,) = phone_decisions.decision_facts(list(items(directory).values()))
    return facts


def ask_of(directory: Path) -> str:
    return phone_report.decision_ask_id(only_facts(directory))


class Sent:
    def __init__(self, takes: bool = True) -> None:
        self.messages: list[tuple[str, str]] = []
        self.takes = takes

    def __call__(self, window: str, text: str) -> bool:
        self.messages.append((window, text))
        return self.takes


def answer(  # noqa: PLR0913, PLR0917 (a test helper: each answer's parts, defaulted)
    directory: Path,
    ask_id: str,
    choice: str | None = None,
    text: str | None = None,
    record: str = "",
    env: dict[str, str] | None = None,
    sent: Sent | None = None,
) -> phone_answer.Outcome:
    given = phone_decisions.Answer(ask_id, choice, text, record or ask_id)
    outcome = phone_decisions.answer(directory, given, env or ON, sent or Sent())
    ledger.configure(directory)
    return outcome


def report(directory: Path) -> dict[str, Any]:
    facts = phone_report.PhoneFacts(
        deployment=None,
        mac_name=None,
        bosun_version="1",
        running=True,
        since=None,
        schedule=None,
        wake_locked=False,
        update_available=None,
        idle_seconds=None,
        now=datetime.now(UTC),
        windows=(),
        watch=(),
        window="orchestrator",
        decisions=phone_decisions.decision_facts(list(items(directory).values())),
    )
    return phone_report.report(facts)


def test_an_open_decision_is_a_choice_on_the_phone(state: Path) -> None:
    decision_id = decide()
    (ask,) = report(state)["asks"]
    assert phone_ids.is_decision_id(ask["id"]) and not phone_ids.is_proposal_id(ask["id"])
    assert (ask["kind"], ask["category"], ask["options"], ask["recommended"], ask["takesText"]) == (
        "question",
        "ASK_CHOICE_NOREC",
        list(OPTIONS),
        None,
        True,
    )
    assert (ask["window"], ask["item"]) == ("orchestrator", decision_id)
    assert ask["title"] == "Which fixture layout?"
    assert "6b is one file" in ask["body"] and "approves nothing" in ask["effect"]
    assert ask["subtitle"] == "Decision · Contract fixtures"


def test_a_recommended_option_is_the_phone_s_star(state: Path) -> None:
    """sx1z9e: the ask's recommended option, 1-based, and the category whose notification offers it."""
    run("decide", TASK, "--subject", "Which?", "--option", OPTIONS[0], "--option", OPTIONS[1],
        "--recommend", OPTIONS[1])  # fmt: skip
    (ask,) = report(state)["asks"]
    assert (ask["recommended"], ask["category"]) == (2, phone_report.DECISION_RECOMMENDED_CATEGORY)
    assert phone_report.DECISION_RECOMMENDED_CATEGORY == "ASK_CHOICE"  # the phone's AskCategory.choice


def test_an_answered_or_dropped_decision_leaves_the_phone(state: Path) -> None:
    decision_id = decide()
    run("decided", decision_id, "--choice", OPTIONS[0], "--evidence", "user: 6a")
    assert not report(state)["asks"]
    other = decide("Name the fixture folder?", ("fixtures", "samples"))
    run("transition", other, "dropped", "--note", "no longer needed")
    assert not report(state)["asks"]


def test_a_decision_put_to_me_again_is_another_ask(state: Path) -> None:
    decision_id = decide()
    first = ask_of(state)
    run("decided", decision_id, "--choice", OPTIONS[0], "--evidence", "user: 6a?")
    with mock.patch.object(ledger, "now", return_value="2099-01-01T00:00:00+00:00"):
        run("transition", decision_id, "open", "--note", "my answer was a question")
    assert ask_of(state) != first


def test_choosing_on_the_phone_decides_it_and_tells_the_orchestrator(state: Path) -> None:
    decision_id = decide()
    outcome = answer(state, ask_of(state), choice=OPTIONS[1], record="answer-record-1")
    assert (outcome.exit, outcome.window, outcome.error) == (phone_answer.OK, "orchestrator", None)
    item = items(state)[decision_id]
    assert (item["state"], item["fields"]["answer"], item["fields"]["reply_ref"]) == (
        "decided",
        OPTIONS[1],
        "phone: answer-record-1",
    )
    entry = item["history"][-1]
    assert (entry["via"], entry["answer"], entry["to"]) == ("phone", "answer-record-1", "decided")
    (event,) = events.read_queue(events.events_dir(state))
    assert (event.type, event.item, event.detail) == ("phone-answer", decision_id, OPTIONS[1])
    text = event_summary.compose([event], event_summary.Render(inline_chars=600, max_lines=10))
    assert "you chose on the phone for the decision" in text, text
    assert f"{OPTIONS[1]} ({decision_id})" in text and "(decision decision:" not in text, text
    assert "delegate --update <decision id>" in event_summary.PHONE_TAIL


def test_the_label_matches_whatever_its_case(state: Path) -> None:
    decision_id = decide()
    assert answer(state, ask_of(state), choice=OPTIONS[0].upper()).exit == phone_answer.OK
    assert items(state)[decision_id]["fields"]["answer"] == OPTIONS[0]


def test_my_own_words_answer_it_too(state: Path) -> None:
    decision_id = decide()
    words = "6b, but keep the old fixture for one release"
    assert answer(state, ask_of(state), text=words, record="r-2").exit == phone_answer.OK
    assert items(state)[decision_id]["fields"]["answer"] == words
    (event,) = events.read_queue(events.events_dir(state))
    assert event.summary.startswith("wrote on the phone")


def test_with_events_off_the_answer_goes_to_the_orchestrator_as_a_phone_message(state: Path) -> None:
    decision_id = decide()
    sent = Sent()
    outcome = answer(state, ask_of(state), choice=OPTIONS[0], env=OFF, sent=sent)
    assert outcome.exit == phone_answer.OK and outcome.confirmed
    ((window, text),) = sent.messages
    assert window == "orchestrator" and OPTIONS[0] in text and f"--update '{decision_id}'" in text
    assert "not an approval" in text
    assert not events.read_queue(events.events_dir(state))


def test_a_label_that_is_none_of_its_options_is_refused(state: Path) -> None:
    decide()
    before = items(state)
    outcome = answer(state, ask_of(state), choice="6c")
    assert (outcome.exit, outcome.reason) == (phone_answer.REFUSED, phone_answer.LABEL_UNKNOWN)
    assert items(state) == before


@pytest.mark.parametrize("text", ["", "   ", "/model opus", "x" * (phone_decisions.WORDS_MAX + 1)])
def test_words_a_phone_message_may_not_carry_are_refused(state: Path, text: str) -> None:
    decide()
    before = items(state)
    outcome = answer(state, ask_of(state), text=text)
    assert (outcome.exit, outcome.reason) == (phone_answer.REFUSED, phone_answer.TEXT_REFUSED)
    assert items(state) == before


def test_a_retry_of_the_same_record_is_recorded_once(state: Path) -> None:
    decide()
    ask = ask_of(state)
    assert answer(state, ask, choice=OPTIONS[0], record="answer-record-9").exit == phone_answer.OK
    before = items(state)
    assert answer(state, ask, choice=OPTIONS[0], record="answer-record-9").exit == phone_answer.OK
    assert items(state) == before
    assert len(events.read_queue(events.events_dir(state))) == 1


def test_a_decision_answered_meanwhile_records_nothing(state: Path) -> None:
    decision_id = decide()
    ask = ask_of(state)
    run("decided", decision_id, "--choice", OPTIONS[0], "--evidence", "user: 6a")
    before = items(state)
    outcome = answer(state, ask, choice=OPTIONS[1], record="answer-record-3")
    assert (outcome.exit, outcome.reason) == (phone_answer.GONE, phone_answer.CHANGED)
    assert items(state) == before


def test_secrets_are_redacted_on_the_way_out_and_in(state: Path) -> None:
    token = "ghp_" + "a" * 36  # a made-up token, for the redaction
    decide(f"Rotate {token}?", ("yes", "no"))
    assert token not in json.dumps(report(state))
    answer(state, ask_of(state), text=f"yes, and drop {token}")
    (decision,) = [item for item in items(state).values() if item["kind"] == "decision"]
    assert token not in decision["fields"]["answer"]


def test_a_write_the_update_refuses_is_tried_again(state: Path) -> None:
    decide()
    ask = ask_of(state)

    @contextmanager
    def refusing(write: bool) -> Iterator[ledger.Ledger]:
        raise WriteRefused("an update is under way")
        yield {}

    with mock.patch.object(ledger, "locked_ledger", refusing):
        outcome = answer(state, ask, choice=OPTIONS[0])
    assert outcome.exit == phone_answer.NOT_LOCKED


def test_a_question_for_my_words_reaches_the_phone_and_takes_them(state: Path) -> None:
    """No options: an ask with no buttons that takes my words, and my words decide it."""
    output: str = run("decide", TASK, "--subject", "What budget for the paid live runs?")
    decision_id = output.splitlines()[0]
    (ask,) = report(state)["asks"]
    assert (ask["kind"], ask["options"], ask["takesText"], ask["item"]) == ("question", [], True, decision_id)
    refused = answer(state, ask["id"], choice="Approve")
    assert (refused.exit, refused.reason) == (phone_answer.REFUSED, phone_answer.LABEL_UNKNOWN)
    assert answer(state, ask["id"], text="approved, 10$", record="r-budget").exit == phone_answer.OK
    item = items(state)[decision_id]
    assert (item["state"], item["fields"]["answer"]) == ("decided", "approved, 10$")
