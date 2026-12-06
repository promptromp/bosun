"""A decision on the phone (design: docs/design/phone-relay.md, "Decisions on the phone"): each open decision
(lib/decisions.py) as the report's choice, and `bosun phone answer <decision id>`, my answer recorded.

The report sends an open decision as a `question` ask with its options as buttons and my own words
(decision_facts, read by lib/phone_live.py; the entry is lib/phone_report.py's). My answer comes here: under
the ledger's write lock the ask id is rebuilt from the live ledger, and the decision moves to `decided` with
my choice (the option as the ledger holds it) or my words as its answer, `phone: <the phone's record>` as its
evidence, and the history entry marked `via: phone` with that record. It approves nothing. Then the
orchestrator hears of it: with events on, a `phone-answer` event; with events off, a phone message to
its window (`bosun send`, run by the caller's `deliver`), the answer staying in the ledger either way.

Exits: 0 recorded (also a retry of the same Answer record); 1 the ledger takes no writes now (try again); 3
the decision was answered, dropped or changed meanwhile, nothing recorded; 4 the answer refused (a label that
is none of its options, or words the phone may not send)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import approvals
import decisions
import ledger
import phone_answer
import redact
from activity import phone_message_problem
from phone_proposals import CHANGED, EVENT
from phone_report import DecisionFacts, decision_ask_id
from update_gate import WriteRefused


# Runs `bosun send --no-item <window> -` with the text; whether send took it.
Deliver = Callable[[str, str], bool]
WORDS_MAX = 1500  # as a note's (lib/phone_notes.py): the message with events off stays under 2,000


def _moment(text: object) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(text))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def opened_at(item: Mapping[str, Any]) -> datetime:
    """When the decision was last put to me: its creation, or its last move back to open."""
    reopened = [
        entry.get("at")
        for entry in item.get("history") or []
        if entry.get("event") == "transition" and entry.get("to") == decisions.OPEN
    ]
    return _moment(reopened[-1] if reopened else item.get("created_at")) or datetime.now(UTC)


def facts_of(item: Mapping[str, Any], items: Mapping[str, Any]) -> DecisionFacts | None:
    """<item> as the report sends it, when it is an open decision with options the phone can show (or none,
    for my words); its texts redacted."""
    if not decisions.is_decision(item) or item.get("state") != decisions.OPEN:
        return None
    fields = item.get("fields") or {}
    options = tuple(redact.redact(str(option)) for option in fields.get("options") or [])
    if decisions.option_problem(options):  # never put to the phone as a choice it would cut
        return None
    parent = _text(fields, "parent")
    return DecisionFacts(
        item_id=_text(item, "id"),
        subject=redact.redact(_text(fields, "subject") or _text(item, "title")),
        options=options,
        details=redact.redact(_text(fields, "details")),
        parent=parent,
        parent_title=redact.redact(_text(items.get(parent) or {}, "title")),
        opened_at=opened_at(item),
        recommended=decisions.recommended_index(fields),
    )


def _text(mapping: Mapping[str, Any], key: str) -> str:
    return str(mapping.get(key) or "")


def decision_facts(items: Sequence[Mapping[str, Any]]) -> tuple[DecisionFacts, ...]:
    """Every open decision, oldest first, as the report sends it."""
    book = {str(item.get("id")): item for item in items if item.get("id")}
    found = (facts_of(item, book) for item in items)
    return tuple(sorted((facts for facts in found if facts is not None), key=lambda facts: facts.opened_at))


def find(items: Mapping[str, Any], ask_id: str) -> tuple[dict[str, Any], DecisionFacts] | None:
    """The open decision the report would send as <ask_id> now, and its facts; none when it was answered,
    dropped or changed since the phone saw it."""
    for item in items.values():
        if isinstance(item, dict) and (facts := facts_of(item, items)) and decision_ask_id(facts) == ask_id:
            return item, facts
    return None


def _recorded(items: Mapping[str, Any], record: str, ask_id: str) -> bool:
    """Whether this very Answer record is already a decision's answer: the relay retrying."""
    if record == ask_id:
        return False
    return any(
        entry.get("answer") == record and entry.get("via") == approvals.PHONE_VIA
        for item in items.values()
        if isinstance(item, dict) and decisions.is_decision(item)
        for entry in item.get("history") or []
    )


class _Settled(Exception):
    def __init__(self, outcome: phone_answer.Outcome) -> None:
        super().__init__(outcome.error)
        self.outcome = outcome


def chosen(facts: DecisionFacts, item: Mapping[str, Any], choice: str | None, text: str | None) -> str | None:
    """The answer the ledger records: the option as it holds it (the phone's label matched by position, as
    the report sent it redacted), or my own words; None for a label that is none of its options."""
    if text is not None:
        return text.strip()
    options = list((item.get("fields") or {}).get("options") or [])
    shown = [option.strip().casefold() for option in facts.options]
    wanted = (choice or "").strip().casefold()
    return str(options[shown.index(wanted)]) if wanted in shown and len(options) == len(shown) else None


def _record(book: ledger.Ledger, given: Answer) -> dict[str, str]:
    """The decision moved to decided with my answer; what the orchestrator is told."""
    ask_id, choice, text, record = given.ask_id, given.choice, given.text, given.record
    if _recorded(book["items"], record, ask_id):
        raise _Settled(phone_answer.Outcome(phone_answer.OK, confirmed=True))
    found = find(book["items"], ask_id)
    if found is None:
        raise _Settled(phone_answer.Outcome(phone_answer.GONE, CHANGED, reason=phone_answer.CHANGED))
    item, facts = found
    answer = chosen(facts, item, choice, text)
    if not answer:
        why = f"{choice!r} is none of the decision's options"
        raise _Settled(phone_answer.refused(phone_answer.Refusal(phone_answer.LABEL_UNKNOWN, why), None))
    evidence = f"{decisions.PHONE_EVIDENCE} {record}"
    fields = {"answer": redact.redact(answer), "reply_ref": evidence, "replied_at": ledger.now()}
    ledger.transition_item(
        item,
        decisions.DECIDED,
        "answered on the phone",
        evidence,
        fields,
        via=approvals.PHONE_VIA,
        answer=record,
    )
    how = "wrote" if text is not None else "chose"
    return {
        "id": str(item["id"]),
        "summary": f'{how} on the phone for the decision "{facts.subject}":',
        "detail": fields["answer"],
    }


def problem(choice: str | None, text: str | None) -> phone_answer.Refusal | None:
    if text is None and not choice:
        return phone_answer.Refusal(
            phone_answer.LABEL_UNKNOWN, "a decision takes --choice <option> or --text -"
        )
    if text is not None:
        why = phone_message_problem(text) or (
            f"at most {WORDS_MAX:,} characters" if len(text) > WORDS_MAX else None
        )
        if why or not text.strip():
            return phone_answer.Refusal(phone_answer.TEXT_REFUSED, why or "no words")
    return None


def message(done: Mapping[str, str]) -> str:
    """The phone message the orchestrator gets with events off: the event's line, in words."""
    return (
        f"From the phone, you {done['summary']} {done['detail']} ({done['id']}; my answer, not an approval: "
        f"hand it over with bosun delegate --update '{done['id']}')"
    )


@dataclass(frozen=True)
class Answer:
    """The phone's answer to the decision it showed as <ask_id>: an option's label, or my own words."""

    ask_id: str
    choice: str | None
    text: str | None
    record: str  # the phone's Answer record (--answer), else the ask's id


def answer(state_dir: Path, given: Answer, env: Mapping[str, str], deliver: Deliver) -> phone_answer.Outcome:
    """`bosun phone answer <decision id>`: one of its options (--choice), or my own words (--text -)."""
    if refusal := problem(given.choice, given.text):
        return phone_answer.refused(refusal, None)
    events_on = env.get("BOSUN_EVENTS_ENABLED") == "1"
    ledger.configure(state_dir, events_enabled=events_on)
    ledger.configure_command("phone answer")
    window = env.get("BOSUN_ORCHESTRATOR") or None
    try:
        with ledger.locked_ledger(write=True) as book:
            done = _record(book, given)
    except _Settled as settled:
        return settled.outcome
    except WriteRefused as refused:
        return phone_answer.Outcome(phone_answer.NOT_LOCKED, f"the ledger takes no writes now ({refused})")
    except ledger.LedgerError as error:  # the write raised, so nothing was saved
        why = f"{error}; answer it at the Mac"
        return phone_answer.refused(phone_answer.Refusal(phone_answer.KIND_NOT_ANSWERED, why), window)
    if events_on:
        ledger.emit(EVENT, done["id"], window=window or "", summary=done["summary"], detail=done["detail"])
        return phone_answer.Outcome(phone_answer.OK, window=window, confirmed=True)
    delivered = bool(window) and deliver(str(window), message(done))
    return phone_answer.Outcome(phone_answer.OK, window=window, confirmed=delivered)
