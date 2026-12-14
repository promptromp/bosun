"""Unit tests for lib/phone_settled.py and the status's `settled`: what settled each proposal and decision
ask the phone was sent, once it left the report (the answer, where, when), in a real scratch ledger
(docs/design/phone-relay.md, "What settled a request")."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import ledger
import phone_answer
import phone_decisions
import phone_live
import phone_proposals
import phone_report
import phone_settled
import pytest
from phone_settled import Asked, SentAsk


TASK = "task:2026-12-06/aaaaaa"
PR = "mypr:acme/web#9"
MERGE = "gh pr merge https://github.com/acme/web/pull/9 --squash --delete-branch"
OPTIONS = ("6a: one fixture per state", "6b: one fixture, all states")
ENV = {"BOSUN_ORCHESTRATOR": "orchestrator", "BOSUN_EVENTS_ENABLED": "0"}
NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


def run(*argv: str) -> Any:
    args = ledger.build_parser().parse_args(list(argv))
    return args.func(args)


@pytest.fixture
def state(tmp_path: Path) -> Iterator[Path]:
    directory = tmp_path / "state"
    ledger.configure(directory)
    run("upsert", TASK, "--kind", "task", "--title", "Contract fixtures")
    run("transition", TASK, "accepted", "--note", "taken", "--evidence", "user: yes")
    run(
        "upsert",
        PR,
        "--kind",
        "my-pr",
        "--title",
        "VAT breakdown",
        "--url",
        "https://github.com/acme/web/pull/9",
    )
    yield directory
    ledger.configure(directory)


def items(directory: Path) -> list[dict[str, Any]]:
    found: dict[str, Any] = json.loads((directory / "ledger.json").read_text())["items"]
    return list(found.values())


def report_pass(directory: Path) -> tuple[phone_report.SettledFacts, ...]:
    """One report's settled list, as `phone_live.facts` makes it (at the real time: the ledger writes it)."""
    found = items(directory)
    sending = phone_settled.sending(
        phone_proposals.proposal_facts(found), phone_decisions.decision_facts(found)
    )
    return phone_live.settled_facts(directory, found, sending, datetime.now(UTC))


def decide() -> str:
    argv = ["decide", TASK, "--subject", "Which fixture layout?"]
    for option in OPTIONS:
        argv += ["--option", option]
    output: str = run(*argv)
    return output.splitlines()[0]


def test_a_decision_decided_at_the_mac_says_the_choice_there(state: Path) -> None:
    decision_id = decide()
    (ask,) = phone_settled.sending([], phone_decisions.decision_facts(items(state)))
    assert report_pass(state) == ()  # still open: nothing settled
    run("decided", decision_id, "--choice", OPTIONS[0], "--evidence", "user: 6a")
    (one,) = report_pass(state)
    assert (one.ask, one.answer, one.where, one.choice) == (ask[0], OPTIONS[0], "mac", True)
    assert report_pass(state) == (one,)  # the next pass says the same


def test_a_decision_answered_on_the_phone_says_the_phone(state: Path) -> None:
    decide()
    (ask,) = phone_settled.sending([], phone_decisions.decision_facts(items(state)))
    report_pass(state)
    given = phone_decisions.Answer(ask[0], None, "neither: one per kind", "answer-record-1")
    assert phone_decisions.answer(state, given, ENV, lambda window, text: True).exit == phone_answer.OK
    ledger.configure(state)
    (one,) = report_pass(state)
    assert (one.answer, one.where, one.choice) == ("neither: one per kind", "phone", True)


def test_a_dropped_decision_says_dropped(state: Path) -> None:
    decision_id = decide()
    report_pass(state)
    run("transition", decision_id, "dropped", "--note", "no longer needed")
    (one,) = report_pass(state)
    assert (one.answer, one.where, one.choice) == ("Dropped", "mac", False)


def test_a_proposal_rejected_on_the_phone_and_one_re_proposed(state: Path) -> None:
    run("propose", PR, "--run", MERGE)
    (first,) = phone_settled.sending(phone_proposals.proposal_facts(items(state)), [])
    report_pass(state)
    outcome = phone_proposals.answer(state, first[0], "Reject", None, "answer-record-2", ENV)
    ledger.configure(state)
    assert outcome.exit == phone_answer.OK
    (one,) = report_pass(state)
    assert (one.ask, one.answer, one.where) == (first[0], "Rejected", "phone")
    # proposed again: another ask, still open; the first keeps what settled it, never the new one's
    run("propose", PR, "--run", MERGE + " --admin")
    assert report_pass(state) == (one,)


def test_an_ask_that_left_with_nothing_settling_it_is_left_out() -> None:
    sent = {"proposal:x:1": SentAsk(PR, NOW, NOW + timedelta(minutes=1))}
    item = {"id": PR, "history": [{"event": "updated", "at": "2026-12-14T09:00:30+00:00"}]}
    assert phone_settled.settled(sent, {PR: item}) == ()


def test_only_what_came_after_the_ask_was_first_sent_settles_it() -> None:
    sent = {"proposal:x:2": SentAsk(PR, NOW, NOW + timedelta(minutes=5))}
    history = [
        {"event": "approved", "at": "2026-12-14T08:59:59+00:00"},  # the earlier ask's
        {"event": "proposal-rejected", "at": "2026-12-14T09:00:00+00:00", "via": "phone"},  # the same second
    ]
    (one,) = phone_settled.settled(sent, {PR: {"id": PR, "history": history}})
    assert (one.answer, one.where, one.at) == ("Rejected", "phone", NOW)


def test_what_settled_a_later_ask_of_the_same_item_is_not_the_earlier_ones() -> None:
    sent = {
        "proposal:x:3": SentAsk(PR, NOW, NOW + timedelta(minutes=1)),  # left with nothing settling it
        "proposal:x:4": SentAsk(PR, NOW + timedelta(minutes=2), NOW + timedelta(minutes=6)),
    }
    history = [{"event": "approved", "at": "2026-12-14T09:05:00+00:00"}]
    (one,) = phone_settled.settled(sent, {PR: {"id": PR, "history": history}})
    assert (one.ask, one.answer) == ("proposal:x:4", "Approved")


def test_a_settlement_in_the_second_the_report_saw_the_ask_leave_counts() -> None:
    sent = {"proposal:x:5": SentAsk(PR, NOW, NOW + timedelta(minutes=1))}
    history = [{"event": "approved", "at": "2026-12-14T09:01:00.900000+00:00"}]
    (one,) = phone_settled.settled(sent, {PR: {"id": PR, "history": history}})
    assert one.answer == "Approved"


def test_a_task_accepted_on_the_phone_is_accepted_there_not_done_at_the_mac() -> None:
    """The transition comes first; `settle_proposal` records proposal-done after it, without `via`."""
    sent = {"proposal:t:1": SentAsk(TASK, NOW, NOW + timedelta(minutes=1))}
    history = [
        {"event": "transition", "to": "accepted", "at": "2026-12-14T09:00:10+00:00", "via": "phone"},
        {"event": "proposal-done", "at": "2026-12-14T09:00:10+00:00"},
    ]
    (one,) = phone_settled.settled(sent, {TASK: {"id": TASK, "kind": "task", "history": history}})
    assert (one.answer, one.where) == ("Accepted", "phone")


def test_my_words_are_redacted_and_cut() -> None:
    sent = {"decision:d:1": SentAsk("decision:x", NOW, NOW + timedelta(minutes=1))}
    words = "use the token ghp_" + "a" * 36 + " and then " + "more " * 20
    item = {
        "id": "decision:x",
        "kind": "decision",
        "fields": {"answer": words},
        "history": [{"event": "transition", "to": "decided", "at": "2026-12-14T09:00:10+00:00"}],
    }
    (one,) = phone_settled.settled(sent, {"decision:x": item})
    assert "ghp_" not in one.answer and len(one.answer) <= phone_settled.ANSWER_MAX


def test_the_sent_list_marks_what_left_and_forgets_it_after_a_day() -> None:
    sent = phone_settled.update_sent({}, [("a", Asked(PR)), ("b", Asked(TASK))], NOW)
    assert sent == {"a": SentAsk(PR, NOW), "b": SentAsk(TASK, NOW)}
    later = NOW + timedelta(minutes=5)
    sent = phone_settled.update_sent(sent, [("a", Asked(PR))], later)
    assert sent["b"] == SentAsk(TASK, NOW, later) and sent["a"] == SentAsk(PR, NOW)
    assert phone_settled.update_sent(sent, [("a", Asked(PR))], later + timedelta(hours=1)) == sent
    assert "b" not in phone_settled.update_sent(
        sent, [("a", Asked(PR))], later + phone_settled.KEEP + timedelta(seconds=1)
    )
    # back in the report: open again
    both = [("a", Asked(PR)), ("b", Asked(TASK))]
    assert phone_settled.update_sent(sent, both, later)["b"] == SentAsk(TASK, NOW)


def test_the_sent_file_round_trips_and_a_bad_one_reads_as_empty() -> None:
    sent = {"a": SentAsk(PR, NOW), "b": SentAsk(TASK, NOW, NOW + timedelta(minutes=1))}
    assert phone_settled.read_sent(json.loads(json.dumps(phone_settled.sent_json(sent)))) == sent
    assert phone_settled.read_sent("nope") == {}
    assert phone_settled.read_sent({"asks": {"a": {"item": PR, "seen": "yesterday"}, "b": 3}}) == {}


def test_the_cache_is_written_only_when_it_changes(tmp_path: Path) -> None:
    phone_live.settled_facts(tmp_path, [], (("a", Asked(PR)),), NOW)
    written = (tmp_path / phone_live.SENT_FILE).stat().st_mtime_ns
    (tmp_path / phone_live.SENT_FILE).touch()
    touched = (tmp_path / phone_live.SENT_FILE).stat().st_mtime_ns
    phone_live.settled_facts(tmp_path, [], (("a", Asked(PR)),), NOW + timedelta(minutes=1))
    assert (tmp_path / phone_live.SENT_FILE).stat().st_mtime_ns == touched >= written
    assert sorted(p.name for p in tmp_path.iterdir()) == [phone_live.SENT_FILE]


def test_a_cache_that_cannot_be_written_leaves_the_detail_out_not_the_report(tmp_path: Path) -> None:
    blocked = tmp_path / "file"
    blocked.write_text("")
    assert phone_live.settled_facts(blocked / "state", [], (("a", Asked(PR)),), NOW) == ()


def test_the_newest_are_kept_in_a_stable_order() -> None:
    sent = {
        f"proposal:x:{n:03}": SentAsk(f"task:2026-12-14/{n:06}", NOW, NOW + timedelta(hours=1))
        for n in range(phone_settled.SETTLED_MAX + 5)
    }
    book = {
        entry.item: {
            "id": entry.item,
            "history": [{"event": "approved", "at": (NOW + timedelta(seconds=n)).isoformat()}],
        }
        for n, entry in enumerate(sent.values())
    }
    found = phone_settled.settled(sent, book)
    assert len(found) == phone_settled.SETTLED_MAX
    assert [one.ask for one in found] == sorted(one.ask for one in found)
    assert "proposal:x:000" not in {one.ask for one in found}  # the oldest went


def test_the_status_carries_settled_only_when_it_was_read() -> None:
    base = phone_report.PhoneFacts(
        deployment=None,
        mac_name=None,
        bosun_version="1",
        running=True,
        since=None,
        schedule=None,
        wake_locked=None,
        update_available=None,
        idle_seconds=None,
        now=NOW,
        windows=(),
        watch=(),
    )
    assert "settled" not in phone_report.report(base)["mac"]["status"]
    one = phone_report.SettledFacts("decision:x:1", "6a", "mac", NOW, choice=True)
    other = phone_report.SettledFacts("proposal:y:1", "Approved", "phone", NOW)
    status = phone_report.report(phone_report.PhoneFacts(**{**base.__dict__, "settled": (one, other)}))
    assert status["mac"]["status"]["settled"] == [
        {"ask": "decision:x:1", "answer": "6a", "where": "mac", "at": "2026-12-14T09:00:00Z", "choice": True},
        {"ask": "proposal:y:1", "answer": "Approved", "where": "phone", "at": "2026-12-14T09:00:00Z"},
    ]
