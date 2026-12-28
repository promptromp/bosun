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
from dataclasses import dataclass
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


def recommended_problem(options: Sequence[str], recommended: str | None) -> str | None:
    """Why <recommended> cannot be the recommended option (the phone's star): it is one of the options,
    as written (spaces around it aside); a question for my words has none to recommend."""
    if recommended is None:
        return None
    if not options:
        return "--recommend names one of the options; a question for my words (no --option) has none"
    if recommended.strip() not in [option.strip() for option in options]:
        return f"--recommend {recommended!r} is not one of the options: name one as written (--option)"
    return None


# What a repo window may not call an option: its own departure from what was asked, put to me as the default.
DEPARTURE_WORDS = "as built"
DEPARTURE_RULE = (
    "recommend the option that does what was asked; name the departure as "
    '"You chose/asked X; I built Y because ..." in --details'
)


def departure_problem(options: Sequence[str], recommended: str | None) -> str | None:
    """Why a repo window may not put these options to me: one, or the recommended one, is labelled "as built"
    (the build's departure from my choice or request, offered as the default); None otherwise."""
    for label in [*options, recommended or ""]:
        if DEPARTURE_WORDS in label.lower():
            return f"{label.strip()!r} is labelled {DEPARTURE_WORDS!r}: {DEPARTURE_RULE}"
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


@dataclass(frozen=True)
class Question:
    """What a decision asks me: its subject, options (none: my words), the option I am advised to take
    (recommended_problem has checked it) and the details."""

    subject: str
    options: Sequence[str]
    details: str = ""
    recommended: str | None = None


def new_item(
    decision_id: str, asked: Question, parent: str | None, at: str, window: str = ""
) -> dict[str, Any]:
    """The decision item, open, before its `created` history entry; <window>: the bosun window that records it
    ("" from a terminal)."""
    subject = asked.subject
    fields: dict[str, Any] = {"subject": subject, "options": [option.strip() for option in asked.options]}
    if asked.recommended:
        fields["recommended"] = asked.recommended.strip()
    if asked.details:
        fields["details"] = asked.details
    if parent:
        fields["parent"] = parent
    if window:
        fields["window"] = window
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


ANOTHER = "--another"


def open_from_others(items: Iterable[Mapping[str, Any]], parent: str, window: str) -> list[Mapping[str, Any]]:
    """The open decisions of <parent> that another window than <window> recorded, however old, oldest first.
    The orchestrator and the window holding the work both record the question a report or a last reply leaves
    (learn:2026-12-27/v8rwrf), while a window's own next decision is a separate one. One with no window on
    record (from a terminal, or recorded before bosun kept it) counts for none."""
    found = [
        item
        for item in items
        if is_decision(item)
        and item.get("state") == OPEN
        and (item.get("fields") or {}).get("parent") == parent
        and (item.get("fields") or {}).get("window") not in (None, "", window)
    ]
    return sorted(found, key=lambda item: str(item["created_at"]))


def duplicate_text(parent: str, others: Sequence[Mapping[str, Any]]) -> str:
    """Why `decide` records no second decision on <parent>: the open ones it is likely to repeat."""
    return "\n".join(
        [
            f"{parent} already has an open decision that another window recorded; nothing was recorded:",
            *(f"  {line(item)}  (recorded by {item['fields']['window']})" for item in others),
            f"If it asks the same, use its id. For a separate question, run this again with {ANOTHER}.",
        ]
    )


def busy_text(parent: str, window: str) -> str:
    """Why the orchestrator records no decision on <parent> while <window>, which holds it, is busy."""
    return (
        f"{window}, the window holding {parent}, is busy, and it records its own decisions in its report; "
        "nothing was recorded. Wait for that report. For a question its report does not cover, run this "
        f"again with {ANOTHER}."
    )


WORDS_ONLY = "none: answered in my words"
RECOMMENDED_MARK = " (recommended)"


def options_text(options: Sequence[str], recommended: str | None = None) -> str:
    """The options in one line, the recommended one marked."""
    marked = [f"{option}{RECOMMENDED_MARK}" if option == recommended else option for option in options]
    return f" {SEPARATOR} ".join(marked) if options else WORDS_ONLY


def as_option(answer: str, options: Sequence[str]) -> str:
    """<answer> as the option it names, written as the option is: an answer copied from options_text keeps
    the recommended mark, or differs in case or spaces. Any other answer as given (my words)."""
    wanted = " ".join(answer.split())
    if wanted.casefold().endswith(RECOMMENDED_MARK.casefold()):
        wanted = wanted[: -len(RECOMMENDED_MARK)].rstrip()
    return next((option for option in options if option.casefold() == wanted.casefold()), answer)


def recommended_index(fields: Mapping[str, Any]) -> int | None:
    """The recommended option's place among the options, 1-based, as the phone takes it; None for none."""
    options = [str(option) for option in fields.get("options") or []]
    recommended = fields.get("recommended")
    return options.index(recommended) + 1 if recommended in options else None


def line(item: Mapping[str, Any]) -> str:
    """One line of `bosun ledger decisions`."""
    fields = item.get("fields") or {}
    parts = [
        f"{item['id']} [{item['state']}] {item.get('title') or ''}",
        f"options: {options_text(fields.get('options') or [], fields.get('recommended'))}",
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
