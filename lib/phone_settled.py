"""What settled each proposal, decision and window prompt the phone was sent, once it left the report.

Pure (task:2026-12-14/6km46j, task:2026-12-14/pn02be). A request handled elsewhere left the phone's card
saying only that it was handled at the Mac; the status now says more: for each ask that left the report in the
last day, the answer (Approved, Rejected, Allowed, Denied, the option chosen or my own words), where it was
given (the Mac or the phone) and when.

An ask's id cannot be rebuilt once it is settled (a rejected proposal is dropped from its item; a failed
call made another ask of the same proposal), so the report remembers the asks it sent (`SentAsk`, in
`phone-sent.json`, which `phone_live` reads and writes): its item, when it was first sent and when it left.
What settled it is the first settling entry in the item's history since then (docs/design/phone-relay.md,
"What settled a request").

A window's prompt about a call (a permission, a question, or one only the Mac answers) is settled in the
agent's own record, not the ledger, which is read once, in the minutes after the ask left (`resolve`, through
the agent's `AskReader.ended`): the answer is kept in the cache, since the record moves on. Whether the phone
gave it is `phone-typed.json`, which `bosun phone answer` writes.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import approvals
import decisions
import phone_report
import redact
from agent_files import CallEnd
from phone_report import SettledFacts as Settled


KEEP = timedelta(days=1)  # how long a settled ask stays in the status after it left the report
SETTLED_MAX = 50  # the newest of the ledger's and, apart, of the windows' prompts: the Mac record stays small
SLACK = timedelta(seconds=1)  # both ends are cut to the second
RESOLVE_FOR = timedelta(minutes=30)  # a window's prompt is read for its answer this long after it left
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
class SentCall:
    """A window's prompt about a call: its agent, the record the agent keeps the session in, the ask's key."""

    harness: str
    transcript: str
    key: str


@dataclass(frozen=True)
class Asked:
    """What an ask the report sends is about: a ledger item, or a window's call."""

    item: str = ""
    call: SentCall | None = None


@dataclass(frozen=True)
class SentAsk:
    """An ask the report sent: its item (or call), when the report first sent it, when it left, and for a
    call how it was answered, once read."""

    item: str
    seen: datetime
    gone: datetime | None = None
    call: SentCall | None = None
    ended: CallEnd | None = None


def _moment(text: object) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(text))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def _call(data: object) -> SentCall | None:
    fields = [data.get(name) for name in ("harness", "transcript", "key")] if isinstance(data, dict) else []
    texts = [f for f in fields if isinstance(f, str) and f]
    return SentCall(*texts) if texts and len(texts) == len(fields) else None


def _ended(data: object) -> CallEnd | None:
    at = _moment(data.get("at")) if isinstance(data, dict) else None
    if at is None or not isinstance(data, dict) or not isinstance(data.get("answer"), str):
        return None
    return CallEnd(data["answer"], at, choice=data.get("choice") is True, hook=data.get("hook") is True)


def _sent_one(entry: Mapping[str, Any]) -> SentAsk | None:
    seen = _moment(entry.get("seen"))
    item, call = entry.get("item"), _call(entry.get("call"))
    if seen is None or not isinstance(item, str) or not (item or call):
        return None
    gone = _moment(entry["gone"]) if entry.get("gone") else None
    return SentAsk(item, seen, gone, call, _ended(entry.get("ended")) if call else None)


def read_sent(data: object) -> dict[str, SentAsk]:
    """`phone-sent.json`'s asks; a malformed file or entry is left out (the cache only adds detail)."""
    asks = data.get("asks") if isinstance(data, dict) else None
    out: dict[str, SentAsk] = {}
    for ask, entry in (asks or {}).items() if isinstance(asks, dict) else ():
        if isinstance(entry, dict) and (one := _sent_one(entry)):
            out[str(ask)] = one
    return out


def _sent_entry(s: SentAsk) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "item": s.item,
        "seen": _iso(s.seen),
        **({"gone": _iso(s.gone)} if s.gone else {}),
    }
    if s.call:
        entry["call"] = {"harness": s.call.harness, "transcript": s.call.transcript, "key": s.call.key}
    if s.ended:
        ended = s.ended
        entry["ended"] = {
            "answer": ended.answer,
            "at": _iso(ended.at),
            "choice": ended.choice,
            "hook": ended.hook,
        }
    return entry


def sent_json(sent: Mapping[str, SentAsk]) -> dict[str, Any]:
    return {"version": SENT_VERSION, "asks": {ask: _sent_entry(s) for ask, s in sorted(sent.items())}}


def sending(
    proposals: Iterable[phone_report.ProposalFacts], asked: Iterable[phone_report.DecisionFacts]
) -> tuple[tuple[str, Asked], ...]:
    """What a report sends of the proposals and decisions: (ask id, its item) each."""
    return tuple((phone_report.proposal_ask_id(p), Asked(p.item_id)) for p in proposals) + tuple(
        (phone_report.decision_ask_id(d), Asked(d.item_id)) for d in asked
    )


def update_sent(
    sent: Mapping[str, SentAsk], current: Iterable[tuple[str, Asked]], now: datetime
) -> dict[str, SentAsk]:
    """<sent> after a report that sends <current> (ask id, what it is about): a new ask is seen now, one no
    longer sent is gone now (and back again if it returns), and one gone for longer than KEEP is dropped."""
    sending = dict(current)
    now = now.replace(microsecond=0)  # as the ledger's times: one in the same second counts as after
    out: dict[str, SentAsk] = {}
    for ask, entry in sent.items():
        if ask in sending:
            out[ask] = replace(entry, gone=None, ended=None)
        elif entry.gone is None:
            out[ask] = replace(entry, gone=now)
        elif now - entry.gone <= KEEP:
            out[ask] = entry
    for ask, asked in sending.items():
        out.setdefault(ask, SentAsk(asked.item, now, call=asked.call))
    return out


def resolve(
    sent: Mapping[str, SentAsk], ended: Callable[[SentCall], CallEnd | None], now: datetime
) -> dict[str, SentAsk]:
    """<sent> with how each window prompt that left in the last RESOLVE_FOR was answered, read through
    <ended> once and kept: the agent's record moves on, and an answer read later could be another's."""
    out = dict(sent)
    for ask, entry in sent.items():
        call, gone = entry.call, entry.gone
        if call is None or gone is None or entry.ended is not None or now - gone > RESOLVE_FOR:
            continue
        if found := ended(call):
            out[ask] = replace(entry, ended=found)
    return out


def read_typed(data: object) -> dict[str, datetime]:
    """`phone-typed.json`: the window prompts the phone answered (ask id -> when); malformed is empty."""
    asks = data.get("asks") if isinstance(data, dict) else None
    found = ((str(ask), _moment(at)) for ask, at in (asks.items() if isinstance(asks, dict) else ()))
    return {ask: at for ask, at in found if at is not None}


def typed_json(typed: Mapping[str, datetime], ask: str, now: datetime) -> dict[str, Any]:
    """`phone-typed.json` with <ask> answered from the phone <now>, and what is older than KEEP dropped."""
    kept = {one: at for one, at in typed.items() if now - at <= KEEP} | {ask: now}
    return {"version": SENT_VERSION, "asks": {one: _iso(at) for one, at in sorted(kept.items())}}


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


def call_settled(ask: str, sent: SentAsk, phone_calls: Collection[SentCall]) -> Settled | None:
    """How a window's prompt was answered, once read: on the phone when the phone answered its call
    (<phone_calls>), and when: the earlier of the agent's record and the report seeing it leave (an allowed
    call's result lands when the call ends). A hook's answer counts only when it was the phone's: another hook
    is no one's answer."""
    if sent.ended is None or sent.gone is None:
        return None
    phone = sent.call in phone_calls
    if sent.ended.hook and not phone:
        return None
    at = min(sent.ended.at, sent.gone)
    where = PHONE if phone else MAC
    return Settled(ask, sent.ended.answer, where, at, choice=sent.ended.choice)


def settled(
    sent: Mapping[str, SentAsk], items: Mapping[str, Mapping[str, Any]], typed: Collection[str] = ()
) -> tuple[Settled, ...]:
    """Each ask that left the report and was settled, by ask id (a stable status): the newest SETTLED_MAX of
    the proposals and decisions, and apart the newest SETTLED_MAX of the windows' prompts, so that a busy
    window never pushes a proposal out. <typed> are the asks the phone answered; a call's other id
    (`<key>-whole`, lib/phone_ids.py) counts too."""
    phone_calls = {call for ask in typed if ask in sent and (call := sent[ask].call)}
    found = [
        (entry.call is not None, one)
        for ask, entry in sent.items()
        if (one := _one(ask, entry, items, phone_calls))
    ]
    newest = [
        *_newest([one for call, one in found if not call]),
        *_newest([one for call, one in found if call]),
    ]
    return tuple(sorted(newest, key=lambda one: one.ask))


def _one(
    ask: str, entry: SentAsk, items: Mapping[str, Mapping[str, Any]], phone_calls: Collection[SentCall]
) -> Settled | None:
    if entry.gone is None:
        return None
    if entry.call:
        return call_settled(ask, entry, phone_calls)
    return settled_one(ask, entry, items.get(entry.item) or {})


def _newest(found: list[Settled]) -> list[Settled]:
    return sorted(found, key=lambda one: one.at, reverse=True)[:SETTLED_MAX]
