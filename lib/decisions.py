"""A choice only I can make, put to me with its options, or a question only I can answer, in my words
(design: docs/design/phone-relay.md, "Decisions on the phone"). Pure: the checks `bosun ledger decide` and
`decided` make, a new decision item, and the texts.

A decision is its own ledger item (`decision:<parent>/<id>`), not a proposal: a proposal asks my yes to an
action the orchestrator then makes, one per item; a decision asks which of its options I choose (or, with
none, what I say: a budget, a name), and my answer approves nothing. A repo session or the orchestrator
records it; it reaches the phone at once (the relay's report sends each open one), and my answer, in chat or
on the phone, goes back to the work that waits on it (`bosun delegate --update <decision id>`)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any


KIND = "decision"
PREFIX = "decision:"
OPEN, DECIDED, APPLIED, DROPPED = "open", "decided", "applied", "dropped"
# The phone's own limits on a choice (phone/Shared/Codec/Choice.swift): 2-6 options of at most 40 characters,
# `|` read as a separator. An option the phone would cut, or a count it would not show as a choice, is
# refused here, so that every decision the ledger holds is one the phone shows with its buttons. No options at
# all is a question I answer in my words (the phone's voice or typed answer); one option is no choice.
MIN_OPTIONS = 2
MAX_OPTIONS = 6
OPTION_MAX = 40
SEPARATOR = "|"
USER_EVIDENCE = "user:"
PHONE_EVIDENCE = "phone:"
EVIDENCE = "where my answer came from: 'user: <my words>' (in chat), or the phone's own record"
LONGER = "say the rest of each option in --details"


def option_problem(options: Sequence[str]) -> str | None:
    """Why these options cannot be put to me (on the phone, as buttons), or None."""
    if options and not MIN_OPTIONS <= len(options) <= MAX_OPTIONS:
        count = len(options)
        return (
            f"a decision takes {MIN_OPTIONS} to {MAX_OPTIONS} options (--option, once each), not {count}; "
            "or none, for a question I answer in my words"
        )
    for option in options:
        shown = option.strip()
        if not shown or "\n" in option:
            return "each --option is one non-empty line"
        if len(shown) > OPTION_MAX:
            return f"--option {shown!r} is longer than {OPTION_MAX} characters, the phone's button; {LONGER}"
        if SEPARATOR in shown:
            return f"--option {shown!r} has a {SEPARATOR!r}, which the phone reads as a separator"
    if len({option.strip().casefold() for option in options}) != len(options):
        return "two options read the same; each --option must differ"
    return None


def evidence_problem(evidence: str) -> str | None:
    """Why <evidence> is no record of my answer in chat, or None (the phone's answers are recorded by bosun
    itself, never through this command)."""
    if not evidence.startswith(USER_EVIDENCE) or not evidence[len(USER_EVIDENCE) :].strip():
        return (
            f"--evidence is my answer: '{USER_EVIDENCE} <what I said>' (only I decide; "
            "the phone's answers are recorded by bosun itself)"
        )
    return None


def new_item(
    decision_id: str, subject: str, options: Sequence[str], details: str, parent: str | None, at: str
) -> dict[str, Any]:
    """The decision item, open, before its `created` history entry."""
    fields: dict[str, Any] = {"subject": subject, "options": [option.strip() for option in options]}
    if details:
        fields["details"] = details
    if parent:
        fields["parent"] = parent
    return {
        "id": decision_id,
        "kind": KIND,
        "state": OPEN,
        "title": subject,
        "url": "",
        "fields": fields,
        "proposal": None,
        "created_at": at,
        "history": [],
    }


def is_decision(item: Mapping[str, Any]) -> bool:
    return item.get("kind") == KIND


def same_open(
    items: Iterable[Mapping[str, Any]], parent: str | None, subject: str
) -> Mapping[str, Any] | None:
    """An open decision of <parent> with the same subject: asking it again changes nothing."""
    wanted = " ".join(subject.split()).casefold()
    return next(
        (
            item
            for item in items
            if is_decision(item)
            and item.get("state") == OPEN
            and (item.get("fields") or {}).get("parent") == parent
            and " ".join(str(item.get("title") or "").split()).casefold() == wanted
        ),
        None,
    )


WORDS_ONLY = "none: answered in my words"


def options_text(options: Sequence[str]) -> str:
    return f" {SEPARATOR} ".join(options) if options else WORDS_ONLY


def line(item: Mapping[str, Any]) -> str:
    """One line of `bosun ledger decisions`."""
    fields = item.get("fields") or {}
    parts = [
        f"{item['id']} [{item['state']}] {item.get('title') or ''}",
        f"options: {options_text(fields.get('options') or [])}",
    ]
    if fields.get("answer"):
        parts.append(f"answer: {fields['answer']}")
    if fields.get("parent"):
        parts.append(f"for {fields['parent']}")
    return "  ".join(parts)


def asked(decision_id: str) -> str:
    """What `ledger decide` says after recording one: where it shows and how my answer is recorded."""
    return (
        f"created: {decision_id} [decision] state=open. It is put to me now: on the phone (with the relay "
        "on, as a choice with its options, or for my words) and in the orchestrator's Needs your decision. "
        f"My answer in chat: bosun ledger decided '{decision_id}' --choice '<the option, or my words>' "
        "--evidence 'user: <what I said>'; an answer on the phone is recorded by bosun itself."
    )


def reply_text(item: Mapping[str, Any]) -> str:
    """The answer, from the ledger, for the window working on the parent (`delegate --update`)."""
    fields = item.get("fields") or {}
    return (
        f"Decision {item['id']} ({fields.get('subject') or item.get('title')})\n"
        f"Options were: {options_text(fields.get('options') or [])}\n"
        f"My {'choice' if fields.get('options') else 'answer'}: {fields.get('answer')} "
        f"(from {fields.get('reply_ref')})\n"
        f"Continue the work on {fields.get('parent')} that waited on it."
    )
