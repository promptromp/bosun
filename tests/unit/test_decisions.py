"""Unit tests for lib/decisions.py and `bosun ledger decide|decided|decisions`: a choice only I can make, put
to me with its options (docs/design/phone-relay.md, "Decisions on the phone"), in a real scratch ledger."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import decisions
import ledger
import pytest


TASK = "task:2026-12-06/aaaaaa"
OPTIONS = ("6a: one fixture per state", "6b: one fixture, all states")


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


def decide(*options: str, subject: str = "Which fixture layout?", parent: str = TASK) -> str:
    argv = ["decide", parent] if parent else ["decide"]
    argv += ["--subject", subject]
    for option in options or OPTIONS:
        argv += ["--option", option]
    output: str = run(*argv)
    return output.splitlines()[0]


def test_a_decision_is_an_open_item_of_its_parent(state: Path) -> None:
    decision_id = decide()
    assert decision_id.startswith(f"decision:{TASK}/")
    item = items(state)[decision_id]
    assert (item["kind"], item["state"], item["title"]) == ("decision", "open", "Which fixture layout?")
    assert item["fields"]["options"] == list(OPTIONS) and item["fields"]["parent"] == TASK
    assert items(state)[TASK]["history"][-1]["event"] == "decision"
    assert decision_id in run("decisions")


def test_a_decision_of_no_item_is_dated(state: Path) -> None:
    assert decide(parent="").startswith(f"decision:{ledger.utc_today()}/")


def test_the_same_question_again_changes_nothing(state: Path) -> None:
    first = decide()
    before = items(state)
    assert decide(subject="which  fixture layout?") == first
    assert items(state) == before


@pytest.mark.parametrize(
    ("options", "why"),
    [
        (("only one",), "2 to 6 options"),
        (tuple(f"option {n}" for n in range(7)), "2 to 6 options"),
        (("a" * 41, "b"), "longer than 40"),
        (("a | b", "c"), "separator"),
        (("same", "Same"), "read the same"),
        (("", "b"), "non-empty"),
    ],
)
def test_options_the_phone_could_not_show_as_buttons_are_refused(
    state: Path, options: tuple[str, ...], why: str
) -> None:
    before = items(state)
    with pytest.raises(ledger.LedgerError, match=why):
        decide(*options)
    assert items(state) == before


def test_a_decision_belongs_to_open_work(state: Path) -> None:
    decision_id = decide()
    with pytest.raises(ledger.LedgerError, match="is a decision"):
        decide(parent=decision_id)
    dropped = run("transition", TASK, ledger.escape_state("task"), "--note", "no longer wanted")
    assert f"{decision_id} open -> dropped" in dropped  # its question no longer matters
    assert items(state)[decision_id]["state"] == "dropped"
    with pytest.raises(ledger.LedgerError, match="open work"):
        decide(subject="another")


def test_my_answer_in_chat_decides_it_and_says_where_it_goes(state: Path) -> None:
    decision_id = decide()
    output = run("decided", decision_id, "--choice", OPTIONS[1], "--evidence", "user: 6b please")
    assert "open -> decided" in output and "next:" in output
    item = items(state)[decision_id]
    assert (item["state"], item["fields"]["answer"], item["fields"]["reply_ref"]) == (
        "decided",
        OPTIONS[1],
        "user: 6b please",
    )
    assert "answer: 6b" in run("decisions", "--all")
    assert decision_id in run("decisions")  # decided, not yet handed over: still listed
    run("transition", decision_id, "applied", "--note", "handed over")
    assert decision_id not in run("decisions")


def test_a_changed_mind_before_the_handover_updates_the_answer(state: Path) -> None:
    decision_id = decide()
    run("decided", decision_id, "--choice", OPTIONS[1], "--evidence", "user: 6b")
    again = run("decided", decision_id, "--choice", OPTIONS[0], "--evidence", "user: no, 6a")
    assert "answer on" in again and items(state)[decision_id]["fields"]["answer"] == OPTIONS[0]


@pytest.mark.parametrize(
    "choice", [f"{OPTIONS[1]} (recommended)", f"  {OPTIONS[1].upper()}  ", f"{OPTIONS[1]}  (Recommended)"]
)
def test_an_answer_copied_from_the_list_is_kept_as_its_option(state: Path, choice: str) -> None:
    """sdrmtt: "Remove them (recommended)", copied from `ledger decisions`, was taken for my words, and the
    answered worktree offer was dropped."""
    decision_id = decide()
    run("decided", decision_id, "--choice", choice, "--evidence", "user: the second, approved")
    item = items(state)[decision_id]
    assert item["fields"]["answer"] == OPTIONS[1]
    assert item["history"][-1]["note"] == OPTIONS[1]


def test_my_own_words_are_kept_as_said(state: Path) -> None:
    decision_id = decide()
    words = "6b, but (recommended) only for the export"
    run("decided", decision_id, "--choice", words, "--evidence", "user: 6b, but only for the export")
    assert items(state)[decision_id]["fields"]["answer"] == words


@pytest.mark.parametrize("evidence", ["", "user:", "phone: rec-1", "the window said so"])
def test_only_my_words_decide_it_in_chat(state: Path, evidence: str) -> None:
    decision_id = decide()
    with pytest.raises(ledger.LedgerError):
        run("decided", decision_id, "--choice", OPTIONS[0], "--evidence", evidence)
    assert items(state)[decision_id]["state"] == "open"


def test_decided_takes_only_a_decision(state: Path) -> None:
    with pytest.raises(ledger.LedgerError, match="not a decision"):
        run("decided", TASK, "--choice", "x", "--evidence", "user: x")


def test_it_moves_on_to_applied_or_back_to_open(state: Path) -> None:
    decision_id = decide()
    run("decided", decision_id, "--choice", OPTIONS[0], "--evidence", "user: 6a")
    run("transition", decision_id, "open", "--note", "my answer was a question")
    run("decided", decision_id, "--choice", OPTIONS[0], "--evidence", "user: 6a, sure")
    run("transition", decision_id, "applied", "--note", "handed over")
    assert items(state)[decision_id]["state"] == "applied"


def test_the_reply_text_names_the_choice_and_the_parent() -> None:
    item = {
        "id": "decision:x/1",
        "title": "Q",
        "fields": {
            "subject": "Q",
            "options": ["a", "b"],
            "answer": "b",
            "reply_ref": "phone: r",
            "parent": TASK,
        },
    }
    text = decisions.reply_text(item)
    assert "My choice: b (from phone: r)" in text and TASK in text and "a | b" in text


def test_the_ledger_validates_with_open_decided_and_applied_decisions(state: Path) -> None:
    first = decide(*OPTIONS)
    second = decide("fixtures", "samples", subject="Name the fixture folder?")
    run("decided", first, "--choice", OPTIONS[0], "--evidence", "user: 6a")
    run("decided", second, "--choice", "samples", "--evidence", "user: samples")
    run("transition", second, "applied", "--note", "handed over")
    assert run("validate", "--journal") == ("ledger is valid", 0)


BUDGET = "What budget for the paid live runs?"


def test_a_question_for_my_words_has_no_options(state: Path) -> None:
    """The live-run budget, asked only in chat: no options, my answer in words (the second real case)."""
    output: str = run("decide", TASK, "--subject", BUDGET, "--details", "about a dollar a run")
    decision_id = output.splitlines()[0]
    item = items(state)[decision_id]
    assert (item["state"], item["fields"]["options"]) == ("open", [])
    assert "none: answered in my words" in run("decisions")
    run("decided", decision_id, "--choice", "approved, 10$", "--evidence", "user: re 1 - approved, 10$")
    decided = items(state)[decision_id]
    text = decisions.reply_text(decided)
    assert "My answer: approved, 10$" in text and "answered in my words" in text


def test_the_parent_does_not_finish_quietly_while_its_decision_waits(state: Path) -> None:
    """A parent closed while its decision is still on the phone would leave my answer nowhere to go: refused,
    saying what to do, unless forced (the note then names it); `ledger list` shows what it waits on."""
    decision_id = decide()
    assert f"waits on decision {decision_id} (open)" in run("list", "--open")
    with pytest.raises(ledger.LedgerError, match=f"waits on its decision: {decision_id} \\(open\\)"):
        run("transition", TASK, "done", "--note", "finished")
    run("decided", decision_id, "--choice", OPTIONS[0], "--evidence", "user: 6a")
    assert f"waits on decision {decision_id} (decided)" in run("list", "--open")
    with pytest.raises(ledger.LedgerError, match="apply it"):
        run("transition", TASK, "done", "--note", "finished")
    run("transition", decision_id, "applied", "--note", "handed over")
    assert "waits on decision" not in run("list", "--open")
    run("transition", TASK, "done", "--note", "finished")
    assert items(state)[TASK]["state"] == "done"


def test_finishing_anyway_names_the_decision_left(state: Path) -> None:
    decision_id = decide()
    run("transition", TASK, "done", "--note", "finished", "--force-open-outreach")
    note = items(state)[TASK]["history"][-1]["note"]
    assert f"[finished while waiting on: {decision_id}]" in note


def test_a_recommended_option_is_kept_and_marked(state: Path) -> None:
    """sx1z9e: the option I am advised to take (the phone's star), one of the options as written."""
    output: str = run("decide", TASK, "--subject", "Layout?", "--option", OPTIONS[0], "--option", OPTIONS[1],
                      "--recommend", f" {OPTIONS[1]} ")  # fmt: skip
    decision_id = output.splitlines()[0]
    item = items(state)[decision_id]
    assert item["fields"]["recommended"] == OPTIONS[1]
    assert decisions.recommended_index(item["fields"]) == 2
    assert f"{OPTIONS[1]} (recommended)" in run("decisions")
    assert run("validate", "--journal") == ("ledger is valid", 0)


@pytest.mark.parametrize(
    ("options", "recommend", "why"),
    [(OPTIONS, "6c: neither", "not one of the options"), ((), "6a", "has none")],
)
def test_a_recommendation_that_is_no_option_is_refused(
    state: Path, options: tuple[str, ...], recommend: str, why: str
) -> None:
    before = items(state)
    argv = ["decide", TASK, "--subject", "Layout?", "--recommend", recommend]
    for option in options:
        argv += ["--option", option]
    with pytest.raises(ledger.LedgerError, match=why):
        run(*argv)
    assert items(state) == before


AS_BUILT = ("Name the command only (as built)", "Also skip helpers under the shell")


@pytest.mark.parametrize("recommend", [AS_BUILT[0], None, AS_BUILT[1]])
def test_a_repo_window_may_not_offer_its_departure_as_built(state: Path, recommend: str | None) -> None:
    """sd4bd8: from a repo window, an option labelled "as built", recommended or not, is refused."""
    ledger.STORE.caller_window, ledger.STORE.orchestrator = "bosun", "orchestrator"
    before = items(state)
    argv = ["decide", TASK, "--subject", "Refresh?", "--option", AS_BUILT[0], "--option", AS_BUILT[1]]
    with pytest.raises(ledger.LedgerError, match="recommend the option that does what was asked") as refused:
        run(*argv, *(["--recommend", recommend] if recommend else []))
    assert 'name the departure as "You chose/asked X; I built Y because ..." in --details' in str(
        refused.value
    )
    assert items(state) == before


@pytest.mark.parametrize("window", ["orchestrator", ""])
def test_the_orchestrator_and_a_terminal_are_not_refused(state: Path, window: str) -> None:
    ledger.STORE.caller_window, ledger.STORE.orchestrator = window, "orchestrator"
    assert decide(*AS_BUILT).startswith("decision:")


def test_a_repo_window_without_the_label_is_not_refused(state: Path) -> None:
    ledger.STORE.caller_window, ledger.STORE.orchestrator = "bosun", "orchestrator"
    assert decide().startswith("decision:")


def test_the_departure_label_is_found_in_any_case() -> None:
    assert decisions.departure_problem(["Keep it As Built", "b"], None)
    assert decisions.departure_problem(["a", "b"], " as built ")
    assert decisions.departure_problem(list(OPTIONS), OPTIONS[0]) is None


def test_without_a_recommendation_there_is_no_index() -> None:
    assert decisions.recommended_index({"options": list(OPTIONS)}) is None
    assert decisions.recommended_index({"options": list(OPTIONS), "recommended": "gone"}) is None
