"""Other… on a proposal from the phone: my own words about it, sent to the orchestrator, never an approval
(design: docs/design/phone-relay.md, "Other…: your own words about a proposal").

`bosun phone answer <proposal id> --text -` comes here from lib/phone_live.py. Under the ledger's write
lock the proposal's ask id is rebuilt from the live ledger (any proposal the report sends, one answerable only
at the Mac too: words approve nothing), and the item's history gets a `phone-note` entry with the words,
redacted, `via: phone` and the phone's Answer record. The proposal itself is left as it is. Then the
orchestrator hears of it: with events on, a `phone-answer` event whose line carries the words; with events
off, the same line as a phone message to its window (`bosun send`, run by the caller's `deliver`), which send
may hold back while the window is busy, the note staying in the ledger either way.

Exits: 0 recorded (also a retry of the same Answer record); 1 the ledger takes no writes now (try again); 3
the proposal changed or was settled meanwhile, nothing recorded; 4 the words refused (empty, over NOTE_MAX
characters, starting with /, ! or #)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import approvals
import ledger
import phone_answer
import redact
from activity import phone_message_problem
from phone_proposals import CHANGED, EVENT, find, find_offer
from update_gate import WriteRefused


NOTE_EVENT = "phone-note"
# The words' limit: under a phone message's 2,000 characters with the line around them (ACTION_SHOWN of the
# proposal's action and the words that say what it is), so that the message sent with events off fits too.
NOTE_MAX = 1500
ACTION_SHOWN = 300
NOT_APPROVAL = "a note, not an approval"

# Runs `bosun send --no-item <window> -` with the text; whether send took it.
Deliver = Callable[[str, str], bool]


@dataclass(frozen=True)
class Note:
    """My words about the proposal the phone showed as <ask_id>, and the phone's Answer record of them."""

    ask_id: str
    text: str
    record: str  # the phone's Answer record (--answer), else the ask's id


def problem(text: str) -> str | None:
    """Why the phone may not send these words about a proposal, or None."""
    if len(text) > NOTE_MAX:
        return f"words about a proposal are at most {NOTE_MAX:,} characters ({len(text):,})"
    return phone_message_problem(text)


def summary(action: str) -> str:
    """The event's summary: what the words are about, and that they are no approval."""
    shown = " ".join(action.split())[:ACTION_SHOWN]
    return f'wrote on the phone about the proposal "{shown}" ({NOT_APPROVAL}):'


def message(item_id: str, action: str, text: str) -> str:
    """The phone message the orchestrator gets with events off: the event's line, in words."""
    return f"From the phone, you {summary(action)} {text} (proposal on {item_id})"


def _recorded(items: Mapping[str, Any], note: Note) -> bool:
    """Whether this very Answer record is already a note in the ledger: the relay retrying."""
    if note.record == note.ask_id:
        return False
    return any(
        entry.get("event") == NOTE_EVENT and entry.get("answer") == note.record
        for item in items.values()
        if isinstance(item, dict)
        for entry in item.get("history") or []
    )


class _Settled(Exception):
    def __init__(self, outcome: phone_answer.Outcome) -> None:
        super().__init__(outcome.error)
        self.outcome = outcome


def _target(items: dict[str, Any], note: Note) -> tuple[dict[str, Any], str]:
    """The item the note goes on and the proposal's action: a proposal's own item, or an offered
    pre-approval's first item; else _Settled with the exit. A retry of a recorded note is settled first: its
    proposal is still pending, words leaving it as it was."""
    if _recorded(items, note):
        raise _Settled(phone_answer.Outcome(phone_answer.OK, confirmed=True))
    item = find(items, note.ask_id)
    if item is not None:
        return item, str((item.get("proposal") or {}).get("action") or "")
    offer = find_offer(items, note.ask_id)
    if offer is not None:
        return items[offer.items[0]], offer.action
    raise _Settled(phone_answer.Outcome(phone_answer.GONE, CHANGED, reason=phone_answer.CHANGED))


def _record(book: ledger.Ledger, note: Note) -> tuple[str, str]:
    """The note in the item's history; the item's id and the proposal's action."""
    item, action = _target(book["items"], note)
    ledger.record(
        item,
        NOTE_EVENT,
        redact.redact(note.text),
        action=action,
        via=approvals.PHONE_VIA,
        answer=note.record,
    )
    return str(item["id"]), action


def write(state_dir: Path, note: Note, env: Mapping[str, str], deliver: Deliver) -> phone_answer.Outcome:
    """The note recorded in the ledger at <state_dir>, then the orchestrator told (an event, or with events
    off a phone message to its window through <deliver>)."""
    if why := problem(note.text):
        return phone_answer.refused(phone_answer.Refusal(phone_answer.TEXT_REFUSED, why), None)
    events_on = env.get("BOSUN_EVENTS_ENABLED") == "1"
    ledger.configure(state_dir, events_enabled=events_on)
    ledger.configure_command("phone answer")
    window = env.get("BOSUN_ORCHESTRATOR") or None
    try:
        with ledger.locked_ledger(write=True) as book:
            item_id, action = _record(book, note)
    except _Settled as settled:
        return settled.outcome
    except WriteRefused as refused:
        return phone_answer.Outcome(phone_answer.NOT_LOCKED, f"the ledger takes no writes now ({refused})")
    text = redact.redact(note.text)
    if events_on:
        ledger.emit(EVENT, item_id, window=window or "", summary=summary(action), detail=text)
        return phone_answer.Outcome(phone_answer.OK, window=window, confirmed=True)
    delivered = bool(window) and deliver(str(window), message(item_id, action, text))
    # Recorded either way; `confirmed` says whether the orchestrator's window took the message too.
    return phone_answer.Outcome(phone_answer.OK, window=window, confirmed=delivered)
