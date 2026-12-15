"""What settled each proposal and decision the phone was sent, once it left the report.

Pure (task:2026-12-14/6km46j). A request handled elsewhere left the phone's card saying only that it was
handled at the Mac; the status now says more: for each proposal or decision ask that left the report in the
last day, the answer (Approved, Rejected, the option chosen or my own words), where it was given (the Mac or
the phone) and when.

An ask's id cannot be rebuilt once it is settled (a rejected proposal is dropped from its item; a failed
call made another ask of the same proposal), so the report remembers the asks it sent (`SentAsk`, in
`phone-sent.json`, which `phone_live` reads and writes): its item, when it was first sent and when it left.
What settled it is the first settling entry in the item's history since then (docs/design/phone-relay.md,
"What settled a request").
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import approvals
import decisions
import phone_report
import redact
from phone_report import SettledFacts as Settled


KEEP = timedelta(days=1)  # how long a settled ask stays in the status after it left the report
SETTLED_MAX = 50  # the newest, so that the Mac record stays small
SLACK = timedelta(seconds=1)  # both ends are cut to the second
ANSWER_MAX = 60  # as the card's answer line (phone/Shared/Codec/Card.swift, `answerLimit`)
MAC, PHONE = "mac", "phone"  # where it was settled
SENT_VERSION = 1

# A proposal's settling history entries, by event, and the word the phone shows.
_EVENTS = {
    approvals.APPROVED_EVENT: "Approved",
    "proposal-rejected": "Rejected",
    "proposal-done": "Done",
    "proposal-withdrawn": "Withdrawn",
    "proposal-replaced": "Replaced",
    approvals.PRE_APPROVED: "Pre-approved",
    approvals.PRE_APPROVAL_DECLINED: "Declined",
}
# A transition that settles what was asked: a task accepted or declined, a learning change applied or
# rejected, a decision dropped. A decision decided is my answer itself (`choice`).
_TRANSITIONS = {
    "accepted": "Accepted",
    "declined": "Declined",
    "applied": "Applied",
    "rejected": "Rejected",
    decisions.DROPPED: "Dropped",
}


@dataclass(frozen=True)
class SentAsk:
    """A proposal or decision ask the report sent: its item, when the report first sent it, when it left."""

    item: str
    seen: datetime
    gone: datetime | None = None


def _moment(text: object) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(text))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def read_sent(data: object) -> dict[str, SentAsk]:
    """`phone-sent.json`'s asks; a malformed file or entry is left out (the cache only adds detail)."""
    asks = data.get("asks") if isinstance(data, dict) else None
    out: dict[str, SentAsk] = {}
    for ask, entry in (asks or {}).items() if isinstance(asks, dict) else ():
        seen = _moment(entry.get("seen")) if isinstance(entry, dict) else None
        if seen is None or not isinstance(entry.get("item"), str):
            continue
        out[str(ask)] = SentAsk(entry["item"], seen, _moment(entry["gone"]) if entry.get("gone") else None)
    return out


def sent_json(sent: Mapping[str, SentAsk]) -> dict[str, Any]:
    asks = {
        ask: {"item": s.item, "seen": _iso(s.seen), **({"gone": _iso(s.gone)} if s.gone else {})}
        for ask, s in sorted(sent.items())
    }
    return {"version": SENT_VERSION, "asks": asks}


def sending(
    proposals: Iterable[phone_report.ProposalFacts], asked: Iterable[phone_report.DecisionFacts]
) -> tuple[tuple[str, str], ...]:
    """What a report sends of the proposals and decisions: (ask id, item) each."""
    return tuple((phone_report.proposal_ask_id(p), p.item_id) for p in proposals) + tuple(
        (phone_report.decision_ask_id(d), d.item_id) for d in asked
    )


def update_sent(
    sent: Mapping[str, SentAsk], current: Iterable[tuple[str, str]], now: datetime
) -> dict[str, SentAsk]:
    """<sent> after a report that sends <current> (ask id, item): a new ask is seen now, one no longer sent is
    gone now (and back again if it returns), and one gone for longer than KEEP is dropped."""
    sending = dict(current)
    now = now.replace(microsecond=0)  # as the ledger's times: one in the same second counts as after
    out: dict[str, SentAsk] = {}
    for ask, entry in sent.items():
        if ask in sending:
            out[ask] = SentAsk(entry.item, entry.seen)
        elif entry.gone is None:
            out[ask] = SentAsk(entry.item, entry.seen, now)
        elif now - entry.gone <= KEEP:
            out[ask] = entry
    for ask, item in sending.items():
        out.setdefault(ask, SentAsk(item, now))
    return out


def _settling(entry: Mapping[str, Any], item: Mapping[str, Any]) -> tuple[str, bool] | None:
    """(the answer, whether it is my choice) when <entry> settles what was asked on <item>, else None."""
    event = entry.get("event")
    if event in _EVENTS:
        return _EVENTS[str(event)], False
    if event != "transition":
        return None
    target = str(entry.get("to") or "")
    if target == decisions.DECIDED and decisions.is_decision(item):
        answer = str((item.get("fields") or {}).get("answer") or "").strip()
        return (redact.redact(answer)[:ANSWER_MAX], True) if answer else None
    return (_TRANSITIONS[target], False) if target in _TRANSITIONS else None


def _while_sent(at: datetime, sent: SentAsk) -> bool:
    """Whether <at> falls between the report first sending the ask and seeing it leave."""
    return at >= sent.seen and (sent.gone is None or at <= sent.gone + SLACK)


def settled_one(ask: str, sent: SentAsk, item: Mapping[str, Any]) -> Settled | None:
    """What settled <ask>: the first settling entry in its item's history while the report sent it.

    Never one after the report saw it leave: that settled another ask of the same item (an offer that ran out,
    then a new proposal approved), not this one.
    """
    for entry in item.get("history") or []:
        at = _moment(entry.get("at")) if isinstance(entry, dict) else None
        if at is None or not _while_sent(at, sent):
            continue
        if found := _settling(entry, item):
            where = PHONE if entry.get("via") == approvals.PHONE_VIA else MAC
            return Settled(ask, found[0], where, at, choice=found[1])
    return None


def settled(sent: Mapping[str, SentAsk], items: Mapping[str, Mapping[str, Any]]) -> tuple[Settled, ...]:
    """Each ask that left the report and was settled, the newest SETTLED_MAX, by ask id (a stable status)."""
    found = [
        one
        for ask, entry in sent.items()
        if entry.gone is not None and (one := settled_one(ask, entry, items.get(entry.item) or {}))
    ]
    newest = sorted(found, key=lambda one: one.at, reverse=True)[:SETTLED_MAX]
    return tuple(sorted(newest, key=lambda one: one.ask))
