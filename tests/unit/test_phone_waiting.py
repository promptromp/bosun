"""Unit tests for lib/phone_waiting.py (`bosun phone waiting`): the phone's own list of what waits on me
from the ledger, one line each, and what the ledger holds that the phone leaves out, with why
(docs/design/phone-relay.md, "One list of what waits on me"), in a real scratch ledger. Fictional data:
acme's invoice exporter."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import approvals
import ledger
import phone_waiting
import pytest
from phone_report import UnlockFacts


TASK = "task:2026-12-06/aaaaaa"
PR = "mypr:acme/exporter#102"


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
        "https://github.com/acme/exporter/pull/102",
    )
    yield directory
    ledger.configure(directory)


def lines(directory: Path) -> list[str]:
    items = json.loads((directory / "ledger.json").read_text())["items"]
    return phone_waiting.lines(list(items.values()))


def decide(*extra: str) -> str:
    output: str = run(
        "decide", TASK, "--subject", "Which fixture layout?", "--option", "6a", "--option", "6b", *extra
    )
    return output.splitlines()[0]


def test_nothing_waits(state: Path) -> None:
    assert lines(state) == ["On my phone now: nothing"]


def test_an_open_decision_and_a_proposal_are_what_the_phone_shows(state: Path) -> None:
    decision = decide("--recommend", "6b")
    run("propose", PR, "--run", "gh pr ready https://github.com/acme/exporter/pull/102")
    assert lines(state) == [
        "On my phone now (2):",
        f"- {PR}: Mark PR ready: VAT breakdown (Approve on the phone)",
        f"- {decision} on {TASK}: Which fixture layout? (options: 6a | 6b (recommended))",
    ]


def test_a_proposal_the_phone_may_not_answer_is_at_the_mac(state: Path) -> None:
    run("propose", PR, "--run", "gh pr comment https://github.com/acme/exporter/pull/102 --body thanks")
    assert lines(state)[1].endswith("(at the Mac)")


def test_a_step_that_waits_for_the_mac_to_be_unlocked_is_listed(state: Path) -> None:
    said = "approved, waits for the Mac to be unlocked since Mon 28 Dec 18:13"
    unlock = UnlockFacts(TASK, "Contract fixtures", said, datetime(2026, 12, 28, 16, 13, tzinfo=UTC))
    items = json.loads((state / "ledger.json").read_text())["items"]
    assert phone_waiting.lines(list(items.values()), [unlock]) == [
        "On my phone now (1):",
        f"- {TASK}: Unlock the Mac: Contract fixtures ({said})",
    ]


def test_what_the_phone_leaves_out_is_listed_with_why(state: Path) -> None:
    decision = decide()
    run("decided", decision, "--choice", "6a", "--evidence", "user: 6a")
    run("propose", PR, "--run", "gh pr ready https://github.com/acme/exporter/pull/102")
    items = json.loads((state / "ledger.json").read_text())["items"]
    proposal = items[PR]["proposal"]
    proposal["approval"] = {"hash": approvals.spec_hash(proposal["spec"]), "quote": "yes, mark it ready"}
    found = phone_waiting.lines(list(items.values()))
    assert found == [
        "On my phone now: nothing",
        "In the ledger, not on my phone (on purpose) (2):",
        f"- {decision}: decided (6a), not yet applied",
        f"- {PR}: approved, not yet made",
    ]


def test_a_closed_item_is_in_neither_list(state: Path) -> None:
    run("propose", PR, "--run", "gh pr ready https://github.com/acme/exporter/pull/102")
    run("transition", PR, "merged", "--note", "merged")
    assert lines(state) == ["On my phone now: nothing"]
