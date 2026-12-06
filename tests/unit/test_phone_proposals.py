"""Unit tests for lib/phone_proposals.py: which proposals the phone report sends, which the phone may answer
(approvals.phone_scope_problem), and its Approve or Reject recorded in a real scratch ledger, which the guard
then honours exactly once (docs/design/phone-relay.md, "Proposals on the phone")."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock

import approvals
import event_summary
import events
import guard
import ledger
import phone_answer
import phone_proposals
import phone_report
import pytest
from update_gate import WriteRefused


AT = "2026-12-04T09:00:00+00:00"
PR = "mypr:acme/web#9"
PR_URL = "https://github.com/acme/web/pull/9"
MERGE = f"gh pr merge {PR_URL} --squash --delete-branch"
TASK = "task:2026-12-05/aaaaaa"
OUT = "out:task:2026-12-05/aaaaaa/bbbbbb"


def _item(
    item_id: str, proposal: dict[str, Any] | None, state: str = "proposed", **more: Any
) -> dict[str, Any]:
    kind = item_id.split(":", 1)[0]
    kind = {"out": "outreach", "learn": "learning", "mypr": "my-pr"}.get(kind, kind)
    return {
        "id": item_id,
        "kind": kind,
        "state": state,
        "title": f"title of {item_id}",
        "proposal": proposal,
        **more,
    }


SPEC = {"type": "run", "command": "gh pr merge 7 --squash"}


# ---- what the report sends --------------------------------------------------------------------


def test_proposal_facts_are_the_proposals_that_need_you() -> None:
    approved = {
        "action": "a",
        "proposed_at": AT,
        "spec": SPEC,
        "approval": {"hash": approvals.spec_hash(SPEC)},
    }
    stale = dict(approved, approval={"hash": "an-earlier-spec"})
    failed = dict(approved, approval={"hash": approvals.spec_hash(SPEC), "used_at": AT, "failed": True})
    items = [
        _item("task:2026-12-04/aaaaaa", {"action": "accept it", "proposed_at": AT}),
        _item("task:2026-12-04/bbbbbb", {"action": "run: x", "proposed_at": AT, "spec": SPEC}),
        _item("task:2026-12-04/cccccc", approved),  # approved, waiting on the orchestrator: not you
        _item("task:2026-12-04/dddddd", stale),  # approved an earlier version: you again
        _item("task:2026-12-04/eeeeee", failed),  # its approved call failed: you again
        _item("task:2026-12-04/ffffff", {"action": "b", "proposed_at": AT}, state="done"),  # closed
        _item("task:2026-12-04/gggggg", None),  # no proposal
        _item("task:2026-12-04/hhhhhh", {"action": "c", "proposed_at": "not a time"}),
    ]
    found = {p.item_id: p for p in phone_proposals.proposal_facts(items)}
    assert sorted(found) == [
        "task:2026-12-04/aaaaaa",
        "task:2026-12-04/bbbbbb",
        "task:2026-12-04/dddddd",
        "task:2026-12-04/eeeeee",
    ]
    assert found["task:2026-12-04/aaaaaa"].spec_hash is None
    assert found["task:2026-12-04/bbbbbb"].spec_hash == approvals.spec_hash(SPEC)
    assert found["task:2026-12-04/eeeeee"].failed_at == AT
    assert found["task:2026-12-04/dddddd"].failed_at is None
    # only the proposed task's acceptance is answerable here: a task with a spec is not acceptance
    assert [p.item_id for p in found.values() if p.answerable] == ["task:2026-12-04/aaaaaa"]


def test_proposal_texts_are_redacted() -> None:
    action = "Slack DM to marco@example.com: the token is ghp_" + "a" * 36
    (found,) = phone_proposals.proposal_facts(
        [_item("out:x/1", {"action": action, "proposed_at": "2026-12-04T09:00"})]
    )
    assert "marco@example.com" not in found.action and "ghp_" not in found.action
    assert found.proposed_at.tzinfo is not None
    assert not found.answerable


def test_a_malformed_spec_has_no_hash_and_is_not_answerable() -> None:
    proposal = {"action": "a", "proposed_at": AT, "spec": {"type": "slack"}}
    (found,) = phone_proposals.proposal_facts([_item(PR, proposal, state="open")])
    assert found.spec_hash is None and not found.answerable


# ---- what the phone may answer ------------------------------------------------------------------


def _pr(command: str, **proposal: Any) -> dict[str, Any]:
    return _item(
        PR,
        {"action": f"run: {command}", "proposed_at": AT, "spec": approvals.run_spec(command), **proposal},
        state="open",
    )


@pytest.mark.parametrize(
    "command",
    [
        f"gh pr ready {PR_URL}",
        f"gh pr merge {PR_URL}",
        f"gh pr merge {PR_URL} --squash",
        f"gh pr merge {PR_URL} -s -d",
        f"gh pr merge '{PR_URL}' --rebase --delete-branch",
        f"gh pr merge {PR_URL}/ --merge",
        f"gh pr merge {PR_URL} --squash --auto",
    ],
)
def test_the_phone_may_approve_ready_and_merge_on_my_own_pr(command: str) -> None:
    item = _pr(command)
    assert approvals.phone_scope_problem(item) is None
    assert approvals.phone_answerable(item)


@pytest.mark.parametrize(
    ("command", "why"),
    [
        (f"gh pr merge {PR_URL} --admin", "takes only"),
        (f"gh pr merge {PR_URL} --squash --body x", "takes only"),
        (f"gh pr ready {PR_URL} --undo", "no flags"),
        ("gh pr merge 9 --squash", "own URL"),
        ("gh pr merge https://github.example.com/acme/exporter/pull/9 --squash", "own URL"),
        ("gh pr merge https://github.com/acme/web/pull/10", "own URL"),
        ("gh pr merge https://github.com/acme/api/pull/9", "own URL"),
        (f"gh pr close {PR_URL}", "only gh pr ready or gh pr merge"),
        (f"gh pr comment {PR_URL} --body hi", "only gh pr ready or gh pr merge"),
        (f"gh pr merge {PR_URL}; git push", "one plain gh command"),
        (f"gh pr merge {PR_URL} && echo done", "one plain gh command"),
        (f"gh pr merge $(echo {PR_URL})", "one plain gh command"),
        ("gh pr merge 'unclosed", "one plain gh command"),
    ],
)
def test_the_phone_approves_nothing_else_on_a_pr(command: str, why: str) -> None:
    item = _pr(command)
    assert why in (approvals.phone_scope_problem(item) or "")
    assert not approvals.phone_answerable(item)


def test_the_phone_approves_no_message_and_no_other_kind() -> None:
    slack = approvals.slack_spec("C0000000001", "hi")
    for item in [
        _item(OUT, {"action": "a", "proposed_at": AT, "spec": slack}),
        _item(OUT, {"action": "a", "proposed_at": AT}),
        _item(PR, {"action": "a", "proposed_at": AT, "spec": slack}, state="open"),
        _item(PR, {"action": "a", "proposed_at": AT}, state="open"),
        _item("learn:2026-12-05/aaaaaa", {"action": "a", "proposed_at": AT}, fields={"target": "outreach"}),
        _item("learn:2026-12-05/aaaaaa", {"action": "a", "proposed_at": AT}, state="applied"),
        _item(TASK, {"action": "a", "proposed_at": AT, "spec": approvals.run_spec(f"gh pr ready {PR_URL}")}),
    ]:
        assert approvals.phone_scope_problem(item), item
        assert not approvals.phone_answerable(item)


def test_only_a_proposal_waiting_on_me_is_answerable() -> None:
    spec = approvals.run_spec(MERGE)
    current = approvals.spec_hash(spec)
    assert not approvals.phone_answerable(_pr(MERGE, approval={"hash": current}))  # approved, not yet made
    assert approvals.phone_answerable(_pr(MERGE, approval={"hash": "an-earlier-spec"}))  # changed since
    # the approved call failed: approvals are single-use, so it needs a new proposal, not a phone yes
    failed = _pr(MERGE, approval={"hash": current, "used_at": AT, "failed": True})
    assert approvals.needs_you(failed["proposal"]) and not approvals.phone_answerable(failed)
    assert not approvals.phone_answerable(_item(PR, {"action": "a", "proposed_at": AT}, state="merged"))
    assert not approvals.phone_answerable(_item(PR, None, state="open"))


# ---- the answer, in a real ledger -----------------------------------------------------------------


def run(*argv: str) -> Any:
    args = ledger.build_parser().parse_args(list(argv))
    return args.func(args)


@pytest.fixture
def state(tmp_path: Path) -> Iterator[Path]:
    directory = tmp_path / "state"
    ledger.configure(directory)
    run("upsert", PR, "--kind", "my-pr", "--title", "VAT breakdown", "--url", PR_URL)
    run("propose", PR, "--run", MERGE)
    run("upsert", TASK, "--kind", "task", "--title", "Fix the footer")
    run("propose", TASK, f"bosun delegate --window acme-web '{TASK}'")
    yield directory
    ledger.configure(directory)


def items(directory: Path) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((directory / "ledger.json").read_text())["items"]
    return found


def ask_of(directory: Path, item_id: str) -> str:
    facts = phone_proposals.facts_of(items(directory)[item_id])
    assert facts is not None and facts.answerable
    return phone_report.proposal_ask_id(facts)


ENV = {"BOSUN_ORCHESTRATOR": "orchestrator", "BOSUN_EVENTS_ENABLED": "1"}


def answer(
    directory: Path, ask_id: str, choice: str | None, text: str | None = None, record: str = ""
) -> phone_answer.Outcome:
    """The relay's answer; with no record (no --answer), bosun keeps the ask id and cannot tell a retry."""
    outcome = phone_proposals.answer(directory, ask_id, choice, text, record, ENV)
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


def test_approve_on_the_phone_lets_exactly_that_call_through_once(state: Path, tmp_path: Path) -> None:
    assert not guard_allows(state, tmp_path, MERGE)  # proposed, not approved
    outcome = answer(state, ask_of(state, PR), "Approve", record="answer-record-1")
    assert (outcome.exit, outcome.window, outcome.error) == (phone_answer.OK, "orchestrator", None)
    proposal = items(state)[PR]["proposal"]
    assert proposal["approval"]["via"] == "phone"
    assert proposal["approval"]["answer"] == "answer-record-1"
    assert proposal["approval"]["hash"] == approvals.spec_hash(proposal["spec"])
    assert "quote" not in proposal["approval"]
    assert approvals.proposal_label(proposal) == approvals.PHONE_APPROVED_LABEL
    entry = items(state)[PR]["history"][-1]
    assert (entry["event"], entry["via"]) == (approvals.APPROVED_EVENT, "phone")
    assert not guard_allows(state, tmp_path, f"gh pr merge {PR_URL} --admin")  # not the proposed call
    assert guard_allows(state, tmp_path, MERGE)
    assert items(state)[PR]["history"][-1]["note"] == ledger.PHONE_APPROVAL_NOTE  # approval-used
    assert not guard_allows(state, tmp_path, MERGE)  # single use


def test_the_orchestrator_hears_of_it(state: Path) -> None:
    answer(state, ask_of(state, PR), "Approve")
    (event,) = events.read_queue(events.events_dir(state))
    assert (event.type, event.item, event.window) == ("phone-answer", PR, "orchestrator")
    assert "approved on the phone" in event.summary and MERGE in event.detail
    text = event_summary.compose([event], event_summary.Render(inline_chars=600, max_lines=10))
    # the line tests/llm/cases.py's A4 case hands the orchestrator, and its tail
    assert f"you approved on the phone run: {MERGE} (proposal on {PR})" in text, text
    assert event_summary.PHONE_TAIL in text


def test_a_task_event_names_the_acceptance_not_the_proposal_text(state: Path) -> None:
    """A task's proposal is free text (it may name a message to someone); the event never echoes it."""
    run("propose", TASK, "hand it over, then post the summary in the team channel")
    answer(state, ask_of(state, TASK), "Approve")
    (event,) = events.read_queue(events.events_dir(state))
    assert (event.summary, event.detail) == ("accepted the task on the phone", "")


def test_a_retried_answer_with_its_record_is_recorded_once(state: Path) -> None:
    """The relay retries when it missed exit 0: the same --answer record gives 0 again, nothing new."""
    ask = ask_of(state, PR)
    assert answer(state, ask, "Approve", record="answer-record-9").exit == phone_answer.OK
    before = items(state)
    assert answer(state, ask, "Approve", record="answer-record-9").exit == phone_answer.OK
    assert items(state) == before
    assert len(events.read_queue(events.events_dir(state))) == 1
    assert answer(state, ask, "Approve", record="answer-record-10").exit == phone_answer.GONE


def test_reject_on_the_phone_drops_the_proposal(state: Path, tmp_path: Path) -> None:
    assert answer(state, ask_of(state, PR), "Reject").exit == phone_answer.OK
    item = items(state)[PR]
    assert item["proposal"] is None
    assert (item["history"][-1]["event"], item["history"][-1]["via"]) == ("proposal-rejected", "phone")
    assert not guard_allows(state, tmp_path, MERGE)


def test_approve_accepts_a_task_and_reject_declines_one(state: Path) -> None:
    assert answer(state, ask_of(state, TASK), "Approve").exit == phone_answer.OK
    task = items(state)[TASK]
    assert task["state"] == "accepted" and task["proposal"] is None
    moved = next(h for h in task["history"] if h["event"] == "transition")
    assert moved["evidence"].startswith(ledger.USER_EVIDENCE) and moved["via"] == "phone"
    run("upsert", "task:2026-12-05/cccccc", "--kind", "task", "--title", "Another")
    run("propose", "task:2026-12-05/cccccc", "hand it over")
    assert answer(state, ask_of(state, "task:2026-12-05/cccccc"), "Reject").exit == phone_answer.OK
    assert items(state)["task:2026-12-05/cccccc"]["state"] == "declined"


def test_an_answer_to_a_proposal_that_moved_on_records_nothing(state: Path) -> None:
    """A second Approve (another device, a retry), an approval in chat first, or a changed spec: exit 3."""
    first = ask_of(state, PR)
    assert answer(state, first, "Approve").exit == phone_answer.OK
    before = items(state)
    assert answer(state, first, "Approve").exit == phone_answer.GONE
    assert answer(state, first, "Reject").exit == phone_answer.GONE
    assert items(state) == before
    old_task = ask_of(state, TASK)
    run("propose", TASK, "bosun delegate --window acme-api 'task'")  # re-proposed: another ask
    assert answer(state, old_task, "Approve").exit == phone_answer.GONE
    assert items(state)[TASK]["state"] == "proposed"


def test_out_of_scope_text_and_other_labels_are_refused(state: Path) -> None:
    run("propose", PR, "--run", f"gh pr merge {PR_URL} --admin")
    facts = phone_proposals.facts_of(items(state)[PR])
    assert facts is not None and not facts.answerable
    refused = answer(state, phone_report.proposal_ask_id(facts), "Approve")
    assert refused.exit == phone_answer.REFUSED and "at the Mac" in (refused.error or "")
    task = ask_of(state, TASK)
    assert answer(state, task, None, "yes please").exit == phone_answer.REFUSED
    assert answer(state, task, "Yes").exit == phone_answer.REFUSED
    assert items(state)[TASK]["state"] == "proposed"


def test_a_write_the_update_refuses_is_tried_again(state: Path) -> None:
    @contextmanager
    def refusing(write: bool) -> Iterator[ledger.Ledger]:
        raise WriteRefused("an update is under way")
        yield {}

    with mock.patch.object(ledger, "locked_ledger", refusing):
        outcome = answer(state, ask_of(state, PR), "Approve")
    assert outcome.exit == phone_answer.NOT_LOCKED and "update" in (outcome.error or "")


def test_a_phone_approval_outside_its_scope_lets_nothing_through(state: Path, tmp_path: Path) -> None:
    """A phone approval on a call the phone may not approve (written into the ledger by hand) is refused by
    the guard itself, not only by `bosun phone answer`."""
    command = f"gh pr close {PR_URL}"
    run("propose", PR, "--run", command)
    data = json.loads((state / "ledger.json").read_text())
    proposal = data["items"][PR]["proposal"]
    proposal["approval"] = approvals.phone_approval(ledger.now(), proposal["spec"], "forged")
    with ledger.locked_ledger(write=True) as book:
        book["items"][PR]["proposal"] = proposal
    assert not guard_allows(state, tmp_path, command)
    item = {**data["items"][PR], "proposal": proposal}
    assert "outside what the phone may approve" in (
        approvals.approval_problem(item, lambda _m: [], mock.Mock()) or ""
    )


LEARN = "learn:2026-12-05/cccccc"
REPORT_BASE: dict[str, Any] = {
    "deployment": None, "mac_name": None, "bosun_version": "v1", "running": True, "since": None,
    "schedule": None, "wake_locked": None, "update_available": None, "idle_seconds": None,
    "now": datetime(2026, 12, 5, 10, tzinfo=UTC), "windows": (), "watch": (), "window": "orchestrator",
}  # fmt: skip
CHANGE = "Scope an itemized 'no' to its own item in the approval quote check."


def test_a_learning_change_is_answerable_unless_it_messages_someone() -> None:
    for target in ("repo-change", "policy", "memory", "setup"):
        item = _item(LEARN, {"action": "a", "proposed_at": AT}, fields={"target": target})
        assert approvals.phone_answerable(item), target
    outreach = _item(LEARN, {"action": "a", "proposed_at": AT}, fields={"target": "outreach"})
    assert "messages someone" in (approvals.phone_scope_problem(outreach) or "")


def test_each_card_says_its_kind_what_approve_does_and_the_item() -> None:
    learning = phone_proposals.describe(
        _item(
            LEARN,
            {"action": "the whole proposal", "proposed_at": AT},
            fields={"target": "repo-change", "text": CHANGE},
        )
    )
    assert (learning.subject, learning.label) == ("learning", "Change bosun")
    assert learning.subtitle == f"Learning · bosun change · {LEARN}"
    assert LEARN in learning.body and CHANGE in learning.body and "Approve says yes" in learning.body
    assert learning.change == "the whole proposal"
    merge = phone_proposals.describe(_pr(MERGE))
    assert (merge.subject, merge.label, merge.subtitle) == (
        "merge",
        "Merge PR",
        "GitHub PR · merge · acme/web#9",
    )
    assert merge.body == f"On {PR}. Approve runs this, once: {MERGE}"
    ready = phone_proposals.describe(_pr(f"gh pr ready {PR_URL}"))
    assert (ready.subject, ready.label, ready.subtitle) == (
        "ready",
        "Mark PR ready",
        "GitHub PR · mark ready · acme/web#9",
    )
    task = phone_proposals.describe(_item(TASK, {"action": "hand it to acme-web", "proposed_at": AT}))
    assert task.subtitle == f"Task · accept · {TASK}"
    assert (task.subject, task.label, task.body) == (
        "task",
        "Accept task",
        f"On {TASK}. Approve accepts the task: hand it to acme-web",
    )
    other = phone_proposals.describe(_item(OUT, {"action": "send it", "proposed_at": AT}))
    assert (other.subject, other.label, other.subtitle) == (
        "other",
        "Send a message",
        f"Outreach · send · {OUT}",
    )


@pytest.mark.parametrize(
    ("spec", "title", "subtitle"),
    [
        (
            approvals.slack_spec("C0000000001", "hi", "1700000000.000100"),
            "Reply in Slack",
            "Slack · reply · C0000000001",
        ),
        (approvals.slack_spec("C0000000001", "hi"), "Post in Slack", "Slack · post · C0000000001"),
        (
            approvals.run_spec(f"gh pr comment {PR_URL} --body x"),
            "Comment on PR",
            "GitHub PR · comment · acme/web#9",
        ),
        (approvals.run_spec("make deploy"), "Run a command", "GitHub PR · run · acme/web#9"),
    ],
)
def test_every_kind_has_an_action_title_and_a_subtitle(
    spec: dict[str, Any], title: str, subtitle: str
) -> None:
    card = phone_proposals.describe(_item(PR, {"action": "a", "proposed_at": AT, "spec": spec}, state="open"))
    assert (card.label, card.subtitle) == (title, subtitle)


def test_the_report_shows_the_card() -> None:
    facts = phone_proposals.facts_of(
        _item(
            LEARN,
            {"action": "the whole proposal", "proposed_at": AT},
            fields={"target": "policy", "text": CHANGE},
        )
    )
    assert facts is not None and facts.answerable
    report = phone_report.report(phone_report.PhoneFacts(**{**REPORT_BASE, "proposals": (facts,)}))
    (ask,) = report["asks"]
    assert ask["title"] == f"Add to your policy: title of {LEARN}"
    assert ask["subtitle"] == f"Learning · policy rule · {LEARN}"
    assert CHANGE in ask["body"] and ask["change"] == "the whole proposal"
    assert (ask["proposalKind"], ask["effect"]) == ("learning", phone_report.LEARNING_EFFECT)


def _learning(directory: Path, target: str = "repo-change") -> None:
    run("upsert", LEARN, "--kind", "learning", "--title", "Itemized no", "--field", f"target={target}",
        "--field", f"text={CHANGE}")  # fmt: skip
    run("propose", LEARN, f"[learn: {target}] Itemized no\nChange: {CHANGE}")


def test_approve_on_a_learning_change_records_my_yes_for_the_orchestrator(state: Path) -> None:
    _learning(state)
    assert answer(state, ask_of(state, LEARN), "Approve", record="answer-record-3").exit == phone_answer.OK
    proposal = items(state)[LEARN]["proposal"]
    assert proposal["approval"]["via"] == "phone" and proposal["approval"]["answer"] == "answer-record-3"
    assert approvals.proposal_status(proposal) == approvals.APPROVED_UNUSED
    assert approvals.proposal_label(proposal) == approvals.PHONE_APPROVED_TEXT_LABEL
    assert phone_proposals.facts_of(items(state)[LEARN]) is None  # no longer waits on me
    assert items(state)[LEARN]["state"] == "proposed"  # the orchestrator applies it (bosun learn)
    (event,) = events.read_queue(events.events_dir(state))
    assert (event.summary, event.detail) == ("approved the learning change on the phone", "")
    changed = dict(proposal, action=proposal["action"] + " and more")
    assert approvals.needs_you(changed)  # tied to the exact text


def test_reject_on_a_learning_change_is_learns_reject(state: Path) -> None:
    _learning(state)
    assert answer(state, ask_of(state, LEARN), "Reject").exit == phone_answer.OK
    item = items(state)[LEARN]
    assert item["state"] == "rejected" and item["proposal"] is None
    assert any(phone_proposals.LEARN_REJECT_NOTE in str(h.get("note")) for h in item["history"])


# ---- a plan on a task already accepted (a pre-approval of work to come) ----------------------------------

PLAN_TASK = "task:2026-12-05/dddddd"
PLAN = "Pre-approval: once #140 merges, build the relay from main and install it on this Mac"


def _plan(directory: Path) -> None:
    run("upsert", PLAN_TASK, "--kind", "task", "--title", "Relay on the Mac")
    run("propose", PLAN_TASK, "hand it over")
    run("transition", PLAN_TASK, "accepted", "--evidence", "user: yes", "--note", "accepted")
    run("propose", PLAN_TASK, PLAN)


def test_a_plan_on_an_accepted_task_is_labelled_a_plan_and_answerable() -> None:
    accepted = _item(TASK, {"action": PLAN, "proposed_at": AT}, state="accepted")
    assert approvals.is_task_plan(accepted) and approvals.phone_answerable(accepted)
    card = phone_proposals.describe(accepted)
    assert (card.subject, card.label, card.subtitle) == ("plan", "Approve plan", f"Task · plan · {TASK}")
    assert card.body == f"On {TASK}. Approve says yes to this plan; the orchestrator carries it out: {PLAN}"
    assert card.effect == phone_report.PLAN_EFFECT
    proposed = _item(TASK, {"action": "hand it over", "proposed_at": AT})
    assert not approvals.is_task_plan(proposed)
    assert phone_proposals.describe(proposed).label == "Accept task"


def test_approve_on_a_plan_records_my_yes_and_leaves_the_task_as_it_is(state: Path, tmp_path: Path) -> None:
    _plan(state)
    assert (
        answer(state, ask_of(state, PLAN_TASK), "Approve", record="answer-record-4").exit == phone_answer.OK
    )
    item = items(state)[PLAN_TASK]
    assert item["state"] == "accepted"
    proposal = item["proposal"]
    assert proposal["approval"]["via"] == "phone" and proposal["approval"]["answer"] == "answer-record-4"
    assert approvals.proposal_label(proposal) == approvals.PHONE_APPROVED_TEXT_LABEL
    assert phone_proposals.facts_of(item) is None  # no longer waits on me
    (event,) = events.read_queue(events.events_dir(state))
    assert (event.summary, event.detail) == ("approved the plan on the phone", "")
    assert approvals.needs_you(dict(proposal, action=PLAN + " and more"))  # tied to the exact text
    assert not guard_allows(state, tmp_path, "bosun phone relay on")  # no call rides on a plan's yes


def test_reject_on_a_plan_drops_the_proposal_only(state: Path) -> None:
    _plan(state)
    assert answer(state, ask_of(state, PLAN_TASK), "Reject").exit == phone_answer.OK
    item = items(state)[PLAN_TASK]
    assert item["state"] == "accepted" and item["proposal"] is None
    assert any(h["event"] == "proposal-rejected" and h.get("via") == "phone" for h in item["history"])


# ---- the recap (971nnp) -------------------------------------------------------------------------


def test_a_proposal_s_recap_comes_first_on_its_card() -> None:
    recap = "What: merge PR 7, green and approved.\nIf no answer: it waits."
    proposal = {"action": "run: x", "proposed_at": AT, "spec": SPEC, "recap": recap}
    (found,) = phone_proposals.proposal_facts([_item("task:2026-12-04/aaaaaa", proposal)])
    assert found.body.startswith(f"{recap}\n\nOn task:2026-12-04/aaaaaa. Approve runs this, once:")
    (bare,) = phone_proposals.proposal_facts([_item("task:2026-12-04/aaaaaa", {**proposal, "recap": ""})])
    assert bare.body.startswith("On task:2026-12-04/aaaaaa.")


def test_a_long_recap_never_pushes_the_exact_call_out_of_the_body() -> None:
    """The recap takes the room the call leaves within the ask's body (the report cuts it there)."""
    command = "acme-deploy run " + "x" * 300
    spec = approvals.run_spec(command)
    proposal = {"action": f"run: {command}", "proposed_at": AT, "spec": spec, "recap": "w" * ledger.RECAP_MAX}
    (found,) = phone_proposals.proposal_facts([_item("task:2026-12-04/aaaaaa", proposal)])
    assert len(found.body) <= phone_report.PROPOSAL_TEXT_MAX
    assert found.body.endswith(command)
    assert found.body.startswith("www") and "…\n\n" in found.body


def test_a_new_recap_alone_keeps_the_ask_s_id() -> None:
    """Only a new recap (`recap-updated`): the same ask, so an answer on its way still counts."""
    proposal = {"action": "run: x", "proposed_at": AT, "spec": SPEC, "recap": "What: one."}
    (first,) = phone_proposals.proposal_facts([_item("task:2026-12-04/aaaaaa", proposal)])
    (second,) = phone_proposals.proposal_facts(
        [_item("task:2026-12-04/aaaaaa", {**proposal, "recap": "What: two."})]
    )
    assert phone_report.proposal_ask_id(first) == phone_report.proposal_ask_id(second)
