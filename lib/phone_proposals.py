"""The orchestrator's proposals on the phone (design: docs/design/phone-relay.md, "Proposals on the phone"):
which pending proposals the report sends as asks, and the phone's Approve or Reject of one.

Step 1 sends every proposal that needs me; step 2 lets the phone answer those `approvals.phone_answerable`
says it may (a task's acceptance, a plan on a task already accepted, a learning change, `gh pr ready|merge`
on my own PR), behind Face ID on
the phone; each card says what Approve does (describe). The
answer is written here, in process, under the ledger's write lock: no ledger command records an approval
from the phone, and the guard keeps `bosun phone answer` to the relay."""

from __future__ import annotations

import dataclasses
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
from phone_report import (
    CALL_EFFECT,
    LEARNING_EFFECT,
    PLAN_EFFECT,
    PROPOSAL_NO,
    PROPOSAL_TEXT_MAX,
    PROPOSAL_YES,
    TASK_EFFECT,
    ProposalFacts,
    proposal_ask_id,
)
from update_gate import WriteRefused


EVENT = "phone-answer"
ACCEPTED, DECLINED = "accepted", "declined"
REJECT_NOTE = "Reject, on the phone (Face ID)"
CHANGED = "the proposal changed or was settled meanwhile; nothing was recorded"
TAKES_CHOICE = f"a proposal takes --choice {PROPOSAL_YES} or {PROPOSAL_NO}"
LEARN_REJECT_NOTE = "rejected from the phone"
# What a learning change does, for the card's title (learn.TARGET_TEXT, in short), and the targets
# `bosun learn apply` makes itself (learn.APPLIERS); the others the orchestrator makes, then marks done.
# A learning change by its target (learn.TARGET_TEXT): the card's title, which leads with the change, and
# the subtitle's word for it.
LEARNING_LABELS = {
    "repo-change": ("Change bosun", "bosun change"),
    "policy": ("Add to your policy", "policy rule"),
    "task-rule": ("Add a rule for every task", "task rule"),
    "memory": ("Add a memory note", "memory note"),
    "setup": ("Change your setup", "setup change"),
    "ledger": ("Correct the ledger", "ledger correction"),
    "outreach": ("Message someone", "message"),
}
# gh commands on a PR by their first words: the title's action and the subtitle's
GH_LABELS: dict[tuple[str, ...], tuple[str, str, str]] = {
    ("gh", "pr", "merge"): ("merge", "Merge PR", "merge"),
    ("gh", "pr", "ready"): ("ready", "Mark PR ready", "mark ready"),
    ("gh", "pr", "comment"): ("other", "Comment on PR", "comment"),
    ("gh", "pr", "edit"): ("other", "Edit PR", "edit"),
}
LEARNING_APPLIED = frozenset({"memory", "policy", "task-rule"})
GRANT_EFFECT = (
    "Approve gives this pre-approval: bosun makes each call once its PR is ready, with no new yes, until it "
    "ends; Reject declines it."
)
GRANT_VERBS = {"merge": "merge", "ready": "mark ready"}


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


@dataclass(frozen=True)
class Card:
    """What the phone's card says of a proposal: its kind, the action its title leads with, a subtitle
    naming what it is about (`GitHub PR · merge · acme/web#9`), a body that says what Approve does and on
    which item, the full change shown on tap, and each answer's effect."""

    subject: str
    label: str
    subtitle: str
    body: str
    change: str
    effect: str = ""


def _ref(item: Mapping[str, Any]) -> str:
    """The item as the subtitle names it: owner/repo#N for a PR, else its ledger id."""
    item_id = str(item.get("id") or "")
    return item_id.removeprefix("mypr:")


def _learning_card(item: Mapping[str, Any], action: str) -> Card:
    fields = item.get("fields") or {}
    target = str(fields.get("target") or "")
    how = (
        "bosun applies it" if target in LEARNING_APPLIED else "the orchestrator makes it, then marks it done"
    )
    text = str(fields.get("text") or action)
    body = f"On {item.get('id')}. Approve says yes to this change; {how}:\n{text}"
    title, word = LEARNING_LABELS.get(target, ("Change", "change"))
    return Card("learning", title, f"Learning · {word} · {_ref(item)}", body, action, LEARNING_EFFECT)


def _run_card(item: Mapping[str, Any], command: str) -> Card:
    words = approvals.plain_words(command) or []
    subject, title, verb = GH_LABELS.get(tuple(words[:3]), ("other", "Run a command", "run"))
    source = (
        "GitHub PR" if item.get("kind") == approvals.MY_PR_KIND or words[:2] == ["gh", "pr"] else "Command"
    )
    body = f"On {item.get('id')}. Approve runs this, once: {command}"
    return Card(subject, title, f"{source} · {verb} · {_ref(item)}", body, command, CALL_EFFECT)


def _spec_card(item: Mapping[str, Any], spec: Mapping[str, Any], action: str) -> Card:
    if spec.get("type") == approvals.RUN:
        return _run_card(item, str(spec.get("command") or ""))
    body = f"On {item.get('id')}. Approve lets bosun make this call, once: {action}"
    if spec.get("type") == approvals.SLACK:
        title, verb = ("Reply in Slack", "reply") if spec.get("thread") else ("Post in Slack", "post")
        return Card("other", title, f"Slack · {verb} · {spec.get('channel')}", body, action)
    tool = str(spec.get("tool") or "a tool")
    return Card("other", f"Call {tool}", f"Tool · {tool} · {_ref(item)}", body, action)


def _task_card(item: Mapping[str, Any], action: str) -> Card:
    """A proposed task's acceptance, or a plan on a task already accepted (approvals.is_task_plan)."""
    if approvals.is_task_plan(item):
        body = (
            f"On {item.get('id')}. Approve says yes to this plan; the orchestrator carries it out: {action}"
        )
        return Card("plan", "Approve plan", f"Task · plan · {_ref(item)}", body, action, PLAN_EFFECT)
    body = f"On {item.get('id')}. Approve accepts the task: {action}"
    return Card("task", "Accept task", f"Task · accept · {_ref(item)}", body, action, TASK_EFFECT)


def describe(item: Mapping[str, Any]) -> Card:
    """The card for <item>'s pending proposal (unredacted: facts_of redacts it): its recap first, when the
    proposal has one (ledger propose --recap), then what Approve does, so the card's first line says what it
    is and why it came up. The recap gets only the room the rest leaves within the ask's body, so the report's
    cut never takes the end of the exact call; the whole recap stays in `ledger list`."""
    card = _describe(item)
    recap = str((item.get("proposal") or {}).get("recap") or "").strip()
    room = PROPOSAL_TEXT_MAX - len(card.body) - 2
    if not recap or room < 1:
        return card
    shown = recap if len(recap) <= room else recap[: room - 1].rstrip() + "\u2026"
    return dataclasses.replace(card, body=f"{shown}\n\n{card.body}")


def _describe(item: Mapping[str, Any]) -> Card:
    proposal = item.get("proposal") or {}
    action = str(proposal.get("action") or "")
    spec = proposal.get("spec")
    kind = str(item.get("kind") or "")
    if kind == approvals.LEARNING_KIND:
        return _learning_card(item, action)
    if isinstance(spec, dict) and spec:
        return _spec_card(item, spec, action)
    if kind == approvals.TASK_KIND:
        return _task_card(item, action)
    if kind == "outreach":
        body = f"On {item.get('id')}: {action}"
        return Card("other", "Send a message", f"Outreach · send · {_ref(item)}", body, action)
    return Card(
        "other",
        "Proposal",
        f"{kind.capitalize() or 'Item'} · proposal · {_ref(item)}",
        f"On {item.get('id')}: {action}",
        action,
    )


def facts_of(item: Mapping[str, Any], book: Mapping[str, Any] | None = None) -> ProposalFacts | None:
    """<item>'s pending proposal as the report sends it, when it needs me on an open item
    (approvals.needs_you_now: not one a pre-approval covers, which bosun makes once the PR is ready, nor,
    given the ledger's items <book>, a learning change being made in a task spawned from it); its texts
    redacted."""
    proposal = item.get("proposal")
    if not isinstance(proposal, dict) or not console_ledger.item_open(dict(item)):
        return None
    proposed = _moment(proposal.get("proposed_at"))
    if proposed is None or not approvals.needs_you_now(dict(item), items=book):
        return None
    grant = approvals.used_grant(proposal) or {}
    card = describe(item)
    return ProposalFacts(
        item_id=str(item.get("id") or ""),
        title=redact.redact(str(item.get("title") or "")),
        action=redact.redact(str(proposal.get("action") or "")),
        spec_hash=_spec_hash(proposal.get("spec")),
        proposed_at=proposed,
        failed_at=approvals.grant_time(grant) if grant.get("failed") else None,
        answerable=_answerable(item),
        subject=card.subject,
        label=card.label,
        subtitle=redact.redact(card.subtitle),
        body=redact.redact(card.body),
        change=redact.redact(card.change),
        effect=card.effect,
    )


def _answerable(item: Mapping[str, Any]) -> bool:
    try:
        return approvals.phone_answerable(dict(item))
    except (KeyError, TypeError, AttributeError):  # a malformed spec is never answerable
        return False


def offer_card(offer: approvals.Offer) -> Card:
    """The card of a pre-approval offered on the phone, written by bosun from the offer's fields alone: every
    PR it covers, the calls, until when and the runs (approvals.MAX_OFFER_ITEMS keeps the list whole)."""
    verbs = " and ".join(GRANT_VERBS.get(a, a) for a in offer.action.split(","))
    count = f"{len(offer.items)} PR{'s' if len(offer.items) > 1 else ''}"
    prs = "\n".join(f"- {item_id.removeprefix('mypr:')}" for item_id in offer.items)
    body = (
        f"Until {offer.until}, bosun may {verbs} each PR, up to {offer.runs} time(s), once it is ready "
        f"(CI green, or no CI in its repository, and nothing open), with no new yes:\n{prs}"
    )
    subtitle = f"GitHub PRs · pre-approve {verbs} · {count} · until {offer.until}"
    return Card("other", f"Pre-approve: {verbs}", subtitle, body, prs, GRANT_EFFECT)


def offer_facts(item: Mapping[str, Any], offer: approvals.Offer) -> ProposalFacts:
    """An open offer as the report sends it: a proposal ask on its first PR, answerable behind Face ID."""
    card = offer_card(offer)
    return ProposalFacts(
        item_id=str(item.get("id") or ""),
        title=redact.redact(", ".join(item_id.removeprefix("mypr:") for item_id in offer.items)),
        action=redact.redact(card.subtitle),
        spec_hash=offer.digest(),
        proposed_at=_moment(offer.at) or datetime.now(UTC),
        answerable=True,
        subject=card.subject,
        label=card.label,
        subtitle=redact.redact(card.subtitle),
        body=redact.redact(card.body),
        change=redact.redact(card.change),
        effect=card.effect,
    )


def proposal_facts(items: Sequence[Mapping[str, Any]]) -> tuple[ProposalFacts, ...]:
    """Each open item's pending proposal that needs me (facts_of), and each pre-approval offered for my
    yes."""
    book = {str(item["id"]): dict(item) for item in items if item.get("id")}
    found = (facts_of(item, book) for item in items if item.get("id"))
    offers = (offer_facts(item, offer) for item, offer in approvals.open_offers(book, approvals.clock()))
    return tuple(proposal for proposal in found if proposal is not None) + tuple(offers)


def find(items: Mapping[str, Any], ask_id: str) -> dict[str, Any] | None:
    """The item whose pending proposal the report would send as <ask_id> now, rebuilt from the live ledger:
    none when it changed, was answered or was settled since the phone saw it."""
    for item in items.values():
        if not isinstance(item, dict) or not item.get("id"):
            continue
        found: dict[str, Any] = item
        facts = facts_of(found, items)
        if facts is not None and proposal_ask_id(facts) == ask_id:
            return found
    return None


def find_offer(items: dict[str, Any], ask_id: str) -> approvals.Offer | None:
    """The open offer the report would send as <ask_id> now (approvals.open_offers), else None."""
    for item, offer in approvals.open_offers(items, approvals.clock()):
        if proposal_ask_id(offer_facts(item, offer)) == ask_id:
            return offer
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


class _LearnReject(Exception):
    """Reject on a learning change: learn closes it itself (its own locks), after the ledger's is let go."""

    def __init__(self, item_id: str) -> None:
        super().__init__(item_id)
        self.item_id = item_id


class _Unchanged(Exception):
    def __init__(self, outcome: phone_answer.Outcome) -> None:
        super().__init__(outcome.error)
        self.outcome = outcome


def _plan(item: dict[str, Any], answer: Answer) -> dict[str, Any]:
    """My yes to a plan on a task (approvals.is_task_plan), tied to its exact text, which the orchestrator
    carries out and then resolves; or the proposal dropped. The task's own state never changes."""
    proposal = item["proposal"]
    action = str(proposal.get("action") or "")
    if answer.approves:
        proposal["approval"] = approvals.phone_text_approval(ledger.now(), action, answer.record)
        ledger.record(item, approvals.APPROVED_EVENT, ledger.PHONE_APPROVAL_NOTE, action=action, **answer.via)
        # As for a task or a learning change, never the proposal's text in the event: the orchestrator reads
        # the plan from the item, where the approval is tied to it.
        return {"id": item["id"], "summary": "approved the plan on the phone", "detail": ""}
    item["proposal"] = None
    ledger.record(item, "proposal-rejected", REJECT_NOTE, action=action, **answer.via)
    return {"id": item["id"], "summary": "rejected the plan on the phone", "detail": ""}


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
        history = item.get("history") or []  # a grant from an offer carries the record too
        if approval.get("answer") == answer.record or any(h.get("answer") == answer.record for h in history):
            return True
    return False


def refusal(
    why: str, window: str | None = None, reason: str = phone_answer.KIND_NOT_ANSWERED
) -> phone_answer.Outcome:
    """Exit 4, with its reason (phone_answer.REASONS): by default, a proposal the phone may not answer."""
    return phone_answer.refused(phone_answer.Refusal(reason, why), window)


def _found(book: ledger.Ledger, answer: Answer, window: str | None) -> dict[str, Any]:
    """The item whose proposal the phone answers, in the phone's scope; else _Unchanged with the exit."""
    item = find(book["items"], answer.ask_id)
    if item is None and _recorded(book["items"], answer):
        raise _Unchanged(phone_answer.Outcome(phone_answer.OK, window=window, confirmed=True))
    if item is None:
        raise _Unchanged(phone_answer.Outcome(phone_answer.GONE, CHANGED, reason=phone_answer.CHANGED))
    scope = approvals.phone_scope_problem(item)
    if scope or not approvals.phone_answerable(item):
        raise _Unchanged(refusal(f"{scope or 'not answerable from the phone'}; answer it at the Mac"))
    return item


def _learning(item: dict[str, Any], answer: Answer) -> dict[str, Any]:
    """My yes to a learning change, tied to its exact text; the orchestrator then runs bosun learn as the
    item says. A no is learn's to close (_LearnReject)."""
    if not answer.approves:
        raise _LearnReject(str(item["id"]))
    proposal = item["proposal"]
    proposal["approval"] = approvals.phone_text_approval(ledger.now(), str(proposal["action"]), answer.record)
    ledger.record(item, approvals.APPROVED_EVENT, ledger.PHONE_APPROVAL_NOTE, **answer.via)
    return {"id": item["id"], "summary": "approved the learning change on the phone", "detail": ""}


def _grant(book: ledger.Ledger, offer: approvals.Offer, answer: Answer) -> dict[str, Any]:
    """My answer to a pre-approval offered on the phone: Approve records the grant on each PR it covers
    (`via: phone`, the Answer record beside it), Reject declines it on each. The offer was found open under
    this lock (find_offer: every PR open, its time ahead, nothing granted or offered since)."""
    covered = [book["items"][item_id] for item_id in offer.items]
    if not answer.approves:
        for item in covered:
            ledger.record(item, approvals.PRE_APPROVAL_DECLINED, REJECT_NOTE, **answer.via)
        return {"id": offer.items[0], "summary": "declined the pre-approval on the phone", "detail": ""}
    at = ledger.now()
    grant = approvals.Grant(
        at,
        ledger.PHONE_APPROVAL_NOTE,
        offer.action,
        offer.until,
        offer.runs,
        at,
        "",
        False,
        approvals.PHONE_VIA,
        answer.record,
    )
    for item in covered:
        ledger.record(item, approvals.PRE_APPROVED, grant.quote, **approvals.grant_entry(grant))
    detail = f"{offer.action} on {', '.join(offer.items)} until {offer.until}, {offer.runs} run(s) each"
    return {"id": offer.items[0], "summary": "gave the pre-approval on the phone", "detail": detail}


def _apply(book: ledger.Ledger, answer: Answer, window: str | None) -> dict[str, Any]:
    offer = find_offer(book["items"], answer.ask_id)
    if offer is not None:
        return _grant(book, offer, answer)
    item = _found(book, answer, window)
    if item.get("kind") == approvals.LEARNING_KIND:
        return _learning(item, answer)
    if approvals.is_task_plan(item):
        return _plan(item, answer)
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
    except _LearnReject as reject:
        return _reject_learning(state_dir, reject.item_id, answer, env, window)
    except WriteRefused as refused:
        return phone_answer.Outcome(phone_answer.NOT_LOCKED, f"the ledger takes no writes now ({refused})")
    except ledger.LedgerError as error:  # the write raised, so nothing was saved
        return refusal(f"{error}; answer it at the Mac", window)
    ledger.emit(EVENT, done["id"], window=window or "", summary=done["summary"], detail=done["detail"])
    return phone_answer.Outcome(phone_answer.OK, window=window, confirmed=True)


def _reject_learning(
    state_dir: Path, item_id: str, answer: Answer, env: Mapping[str, str], window: str | None
) -> phone_answer.Outcome:
    """`bosun learn reject <id> --note 'rejected from the phone'`, in process, under learn's lock; the
    proposal checked again first, since the ledger's lock was let go for learn's own writes."""
    import learn  # noqa: PLC0415  (only for this answer: learn imports much the report never needs)

    config = learn.Config.from_env({**env, "BOSUN_STATE_DIR": str(state_dir)})
    try:
        with learn.state_lock(config.learn_dir):
            if find(ledger.load()["items"], answer.ask_id) is None:
                return phone_answer.Outcome(phone_answer.GONE, CHANGED, reason=phone_answer.CHANGED)
            learn.close_item(config, item_id, "rejected", LEARN_REJECT_NOTE)
    except WriteRefused as refused:
        return phone_answer.Outcome(phone_answer.NOT_LOCKED, f"the ledger takes no writes now ({refused})")
    except (learn.LearnError, ledger.LedgerError) as error:
        return refusal(f"{error}; answer it at the Mac", window)
    summary = "rejected the learning change on the phone"
    ledger.emit(EVENT, item_id, window=window or "", summary=summary, detail="")
    return phone_answer.Outcome(phone_answer.OK, window=window, confirmed=True)


def answer(
    state_dir: Path, ask_id: str, choice: str | None, text: str | None, record: str, env: Mapping[str, str]
) -> phone_answer.Outcome:
    """`bosun phone answer <proposal id>`: --choice Approve or Reject only (exit 4 otherwise)."""
    if text is not None:
        return refusal(TAKES_CHOICE, reason=phone_answer.TEXT_REFUSED)
    if choice not in (PROPOSAL_YES, PROPOSAL_NO):
        return refusal(TAKES_CHOICE, reason=phone_answer.LABEL_UNKNOWN)
    return write(state_dir, Answer(ask_id, choice, record or ask_id), env)
