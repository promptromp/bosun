"""The orchestrator's proposals on the phone (design: docs/design/phone-relay.md, "Proposals on the phone"):
which pending proposals the report sends as asks, and the phone's Approve or Reject of one.

Step 1 sends every proposal that needs me; step 2 lets the phone answer those `approvals.phone_answerable`
says it may (a task's acceptance, `gh pr ready|merge` on my own PR), behind Face ID on the phone. The
answer is written here, in process, under the ledger's write lock: no ledger command records an approval
from the phone, and the guard keeps `bosun phone answer` to the relay."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import approvals
import console_ledger
import ledger
import phone_answer
import redact
from phone_report import PROPOSAL_NO, PROPOSAL_YES, ProposalFacts, proposal_ask_id
from update_gate import WriteRefused


EVENT = "phone-answer"
ACCEPTED, DECLINED = "accepted", "declined"
REJECT_NOTE = "Reject, on the phone (Face ID)"
CHANGED = "the proposal changed or was settled meanwhile; nothing was recorded"
TAKES_CHOICE = f"a proposal takes --choice {PROPOSAL_YES} or {PROPOSAL_NO}"


# ---- the proposals the report sends -----------------------------------------------------------


def _moment(text: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(text))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _spec_hash(spec: Any) -> str | None:
    """The spec's hash, which an approval is tied to; None for no spec, or one too malformed to hash."""
    if not isinstance(spec, dict):
        return None
    try:
        return approvals.spec_hash(spec)
    except (KeyError, TypeError, AttributeError):
        return None


def facts_of(item: Mapping[str, Any]) -> ProposalFacts | None:
    """<item>'s pending proposal as the report sends it, when it needs me (approvals.needs_you) on an open
    item; its texts redacted."""
    proposal = item.get("proposal")
    if not isinstance(proposal, dict) or not console_ledger.item_open(dict(item)):
        return None
    proposed = _moment(proposal.get("proposed_at"))
    if proposed is None or not approvals.needs_you(proposal):
        return None
    grant = approvals.used_grant(proposal) or {}
    return ProposalFacts(
        item_id=str(item.get("id") or ""),
        title=redact.redact(str(item.get("title") or "")),
        action=redact.redact(str(proposal.get("action") or "")),
        spec_hash=_spec_hash(proposal.get("spec")),
        proposed_at=proposed,
        failed_at=approvals.grant_time(grant) if grant.get("failed") else None,
        answerable=_answerable(item),
    )


def _answerable(item: Mapping[str, Any]) -> bool:
    try:
        return approvals.phone_answerable(dict(item))
    except (KeyError, TypeError, AttributeError):  # a malformed spec is never answerable
        return False


def proposal_facts(items: Sequence[Mapping[str, Any]]) -> tuple[ProposalFacts, ...]:
    """Each open item's pending proposal that needs me (facts_of)."""
    found = (facts_of(item) for item in items if item.get("id"))
    return tuple(proposal for proposal in found if proposal is not None)


def find(items: Mapping[str, Any], ask_id: str) -> dict[str, Any] | None:
    """The item whose pending proposal the report would send as <ask_id> now, rebuilt from the live ledger:
    none when it changed, was answered or was settled since the phone saw it."""
    for item in items.values():
        if not isinstance(item, dict) or not item.get("id"):
            continue
        found: dict[str, Any] = item
        facts = facts_of(found)
        if facts is not None and proposal_ask_id(facts) == ask_id:
            return found
    return None


# ---- the phone's answer -------------------------------------------------------------------------


@dataclass(frozen=True)
class Answer:
    """The phone's answer to a proposal ask: Approve or Reject, and the phone's record of it."""

    ask_id: str
    choice: str
    record: str  # the phone's Answer record (--answer), else the ask's id

    @property
    def approves(self) -> bool:
        return self.choice == PROPOSAL_YES

    @property
    def via(self) -> dict[str, str]:
        return {"via": approvals.PHONE_VIA, "answer": self.record}


class _Unchanged(Exception):
    def __init__(self, outcome: phone_answer.Outcome) -> None:
        super().__init__(outcome.error)
        self.outcome = outcome


def _task(book: ledger.Ledger, item: dict[str, Any], answer: Answer) -> str:
    """Accept or decline the proposed task, as I would in chat (chores step 7)."""
    if answer.approves:
        evidence = f"{ledger.USER_EVIDENCE} {ledger.PHONE_APPROVAL_NOTE}"
        return ledger.transition_item(item, ACCEPTED, ledger.PHONE_APPROVAL_NOTE, evidence, {}, **answer.via)
    note = ledger.check_open_outreach(book, item, DECLINED, REJECT_NOTE, False)
    return ledger.transition_item(item, DECLINED, note, None, {}, **answer.via)


def _call(item: dict[str, Any], answer: Answer) -> str:
    """Approve the exact call (the guard lets it through once, while its spec is unchanged), or drop it."""
    proposal = item["proposal"]
    if answer.approves:
        proposal["approval"] = approvals.phone_approval(ledger.now(), proposal["spec"], answer.record)
        ledger.record(
            item,
            approvals.APPROVED_EVENT,
            ledger.PHONE_APPROVAL_NOTE,
            action=proposal["action"],
            **answer.via,
        )
        return f"ok: {item['id']} approved on the phone; the orchestrator makes exactly the proposed call"
    item["proposal"] = None
    ledger.record(item, "proposal-rejected", REJECT_NOTE, action=proposal["action"], **answer.via)
    return f"ok: proposal on {item['id']} rejected on the phone"


def _recorded(items: Mapping[str, Any], answer: Answer) -> bool:
    """Whether this very Answer record (--answer) is already in the ledger: the relay retrying an answer
    bosun recorded before the relay saw exit 0. Without --answer there is nothing to tell it by."""
    if answer.record == answer.ask_id:
        return False
    for item in items.values():
        if not isinstance(item, dict):
            continue
        approval = (item.get("proposal") or {}).get("approval") or {}
        history = item.get("history") or []
        if approval.get("answer") == answer.record or any(h.get("answer") == answer.record for h in history):
            return True
    return False


def _found(book: ledger.Ledger, answer: Answer, window: str | None) -> dict[str, Any]:
    """The item whose proposal the phone answers, in the phone's scope; else _Unchanged with the exit."""
    item = find(book["items"], answer.ask_id)
    if item is None and _recorded(book["items"], answer):
        raise _Unchanged(phone_answer.Outcome(phone_answer.OK, window=window, confirmed=True))
    if item is None:
        raise _Unchanged(phone_answer.Outcome(phone_answer.GONE, CHANGED))
    scope = approvals.phone_scope_problem(item)
    if scope or not approvals.phone_answerable(item):
        raise _Unchanged(
            phone_answer.refused(f"{scope or 'not answerable from the phone'}; answer it at the Mac")
        )
    return item


def _apply(book: ledger.Ledger, answer: Answer, window: str | None) -> dict[str, Any]:
    item = _found(book, answer, window)
    if item.get("kind") == approvals.TASK_KIND:
        _task(book, item, answer)
        # Never the proposal's own text: a task's acceptance approves no call or message it may name.
        verb = ACCEPTED if answer.approves else DECLINED
        return {"id": item["id"], "summary": f"{verb} the task on the phone", "detail": ""}
    action = str(item["proposal"].get("action") or "")
    _call(item, answer)
    verb = "approved" if answer.approves else "rejected"
    return {"id": item["id"], "summary": f"{verb} on the phone", "detail": action}


def write(state_dir: Path, answer: Answer, env: Mapping[str, str]) -> phone_answer.Outcome:
    """The answer recorded in the ledger at <state_dir>, the proposal found again under its write lock;
    then an event for the orchestrator (with events on). Exit 0: recorded (also when this --answer record
    already was: the relay's retry); 1: the update's gate refused the
    write, try again; 3: changed or settled meanwhile; 4: not answerable from the phone."""
    ledger.configure(state_dir, events_enabled=env.get("BOSUN_EVENTS_ENABLED") == "1")
    ledger.configure_command("phone answer")
    window = env.get("BOSUN_ORCHESTRATOR") or None
    try:
        with ledger.locked_ledger(write=True) as book:
            done = _apply(book, answer, window)
    except _Unchanged as unchanged:
        return unchanged.outcome
    except WriteRefused as refused:
        return phone_answer.Outcome(phone_answer.NOT_LOCKED, f"the ledger takes no writes now ({refused})")
    except ledger.LedgerError as error:  # the write raised, so nothing was saved
        return phone_answer.refused(f"{error}; answer it at the Mac", window)
    ledger.emit(EVENT, done["id"], window=window or "", summary=done["summary"], detail=done["detail"])
    return phone_answer.Outcome(phone_answer.OK, window=window, confirmed=True)


def answer(
    state_dir: Path, ask_id: str, choice: str | None, text: str | None, record: str, env: Mapping[str, str]
) -> phone_answer.Outcome:
    """`bosun phone answer <proposal id>`: --choice Approve or Reject only (exit 4 otherwise)."""
    if text is not None or choice not in (PROPOSAL_YES, PROPOSAL_NO):
        return phone_answer.refused(TAKES_CHOICE)
    return write(state_dir, Answer(ask_id, choice, record or ask_id), env)
