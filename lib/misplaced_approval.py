"""An approval I typed in a repo window that waits for nothing (design: docs/design/phone-relay.md, "An
approval in the wrong window"): "Approved all", meant for the orchestrator's list, approved nothing where it
went, and the items waited on. My phone then says so once.

The prompt hook asks `consider` for each prompt I typed (lib/hook.py, once it is recorded as `user-said`),
which keeps a notice in `phone-notices.json` when all three hold:

1. the whole prompt is a short approval (`is_short_approval`);
2. the window waits for no word of mine: it holds no ledger item, and it has no question, held command or open
   decision of its own (`own_wait`);
3. a proposal or a decision waits on my phone (`waiting`).

`bosun phone report` sends each notice as an ask only the Mac answers (`current`) until one of the items it
counted waits no more, at most KEEP long.

It is information for me and nothing else. It approves nothing, answers no decision and hands my words to
nobody: that words typed in a repo window approve nothing is the guard's rule (lib/approvals.py) and stays. So
the word list below decides only whether my phone tells me something, never whether I said yes, which is the
orchestrator's judgment (lib/approval_words.py has no word list, on purpose). Whatever cannot be read counts
as the window waiting for me: no notice is what happened before, a wrong one would tell me something false.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import activity
import approval_words
import claude_state
import decisions
import events
import phone_decisions
import phone_proposals
import prompt_bridge
import signals
from phone_report import NoticeFacts


NOTICES_FILE = "phone-notices.json"
KEEP = timedelta(days=1)  # a notice older than this is dropped, whatever still waits
# The words a short approval is made of. "proved" is dictation's "approved". A number names an item of the
# orchestrator's list ("re 1, 2 approved").
YES = frozenset({"approve", "approved", "approves", "proved", "yes"})
SCOPE = frozenset({"all", "both"})
AROUND = frozenset({"to", "re", "for", "and", "of", "them", "these", "the", "item", "items"})
COUNTS = frozenset({"one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"})
WORD = re.compile(r"[^\W_]+")
MAX_WORDS = 40  # "re 1 - approved" a line, for a list of ten
# What is not the window speaking to me: code, and an address with a "?" in it.
NOT_SAID = re.compile(r"```.*?(?:```|\Z)|`[^`\n]*`|https?://\S+", re.DOTALL)
# A reply that asks me something, with or without a question mark ("ready to merge on your approval").
ASKS_ME = re.compile(r"\?|approv|\byour (?:go|yes|ok|okay|word)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Typed:
    """A prompt I typed in a repo window, recorded as `user-said`."""

    window: str
    text: str
    session: str
    prompt: str  # Claude Code's id of the prompt; "": none given
    transcript: str  # the session's; "": none given
    at: datetime


def is_short_approval(text: str) -> bool:
    """Whether all of <text> is a short approval: only the words above and numbers, with an "approved", or a
    "yes" that says to what ("yes to all", "yes 1 and 3"). A plain "yes" more likely answers the window."""
    words = WORD.findall(approval_words.comparable(text))
    if not words or len(words) > MAX_WORDS:
        return False
    numbers = {word for word in words if word.isdecimal() or word in COUNTS}
    said = set(words) - numbers
    if not said <= YES | SCOPE | AROUND:
        return False
    return bool(said & (YES - {"yes"})) or ("yes" in said and bool(said & SCOPE or numbers))


def asks_me(reply: str) -> bool:
    """Whether a window's reply asks me for something, code and addresses left out."""
    return ASKS_ME.search(NOT_SAID.sub(" ", reply)) is not None


def last_reply(typed: Typed) -> str | None:
    """What the window last said before the prompt: "" when it said nothing yet, None when not known."""
    if not typed.transcript:
        return None
    try:
        for entry in claude_state.replies_last_first(Path(typed.transcript)):
            at, text = claude_state.entry_time(entry), claude_state.reply_text(entry)
            if text.strip() and at is not None and at <= typed.at:
                return text
    except FileNotFoundError:
        return ""  # a new session's first prompt
    except OSError:
        return None
    return ""


def holds_command(state_dir: Path, window: str, now: float) -> bool:
    """Whether a prompt of <window> waits in the phone bridge (lib/prompt_bridge.py): a request its hook
    touched within FRESH_SECONDS."""
    try:
        requests = list(prompt_bridge.window_dir(state_dir, window).glob("*.json"))
        return any(now - file.stat().st_mtime < prompt_bridge.FRESH_SECONDS for file in requests)
    except FileNotFoundError:
        return False


def decides_here(items: Sequence[Mapping[str, Any]], window: str) -> bool:
    """Whether <window> has an open decision of its own."""
    return any(
        decisions.is_decision(item)
        and item.get("state") == decisions.OPEN
        and (item.get("fields") or {}).get("window") == window
        for item in items
    )


def own_wait(state_dir: Path, typed: Typed, items: Sequence[Mapping[str, Any]], now: float) -> str:
    """What <typed>'s window itself may wait for me with; "": nothing."""
    if decides_here(items, typed.window):
        return "the window has a decision open"
    asked = signals.Signals.load(state_dir, typed.window, typed.session).asking()
    if asked or holds_command(state_dir, typed.window, now):
        return "the window waits at a prompt"
    reply = last_reply(typed)
    if reply is None:
        return "the window's last reply is not known"
    return "the window's last reply asks for something" if asks_me(reply) else ""


def waiting(items: Sequence[Mapping[str, Any]]) -> tuple[str, ...]:
    """The item of each proposal and decision that waits on my phone, as its cards are made."""
    proposals, asked = phone_proposals.proposal_facts(items), phone_decisions.decision_facts(items)
    return (*(proposal.item_id for proposal in proposals), *(decision.item_id for decision in asked))


def notice_of(typed: Typed, waits: Sequence[str]) -> dict[str, Any]:
    return {
        # one per prompt, also when its hook runs twice
        "key": f"{typed.session}:{typed.prompt or typed.at.isoformat()}",
        "at": typed.at.isoformat(timespec="seconds"),
        "window": typed.window,
        # is_short_approval's words and numbers only, so there is nothing to redact
        "words": approval_words.normalize(activity.unwrap(typed.text)),
        "waits": list(waits),
    }


def saved(state_dir: Path, now: datetime) -> list[dict[str, Any]]:
    """The notices kept, those older than KEEP left out; none when the file cannot be read."""
    try:
        rows = json.loads((state_dir / NOTICES_FILE).read_text())
        return [row for row in rows if now - datetime.fromisoformat(row["at"]) < KEEP]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def keep(state_dir: Path, notice: Mapping[str, Any], now: datetime) -> bool:
    """Keep <notice> beside the others; False when its prompt has one."""
    with events.locked(state_dir):
        kept = saved(state_dir, now)
        if any(row["key"] == notice["key"] for row in kept):
            return False
        events.replace_text(state_dir / NOTICES_FILE, json.dumps([*kept, dict(notice)]) + "\n")
    return True


def consider(state_dir: Path, typed: Typed, items: Sequence[Mapping[str, Any]], holds: bool) -> str:
    """Keep a notice for <typed> when it is an approval that landed in the wrong window; <holds>: whether the
    window holds a ledger item. What it did, for the hook's log; "" for a prompt that is no short approval."""
    if not is_short_approval(typed.text):
        return ""
    why = "the window holds an item" if holds else own_wait(state_dir, typed, items, time.time())
    waits = waiting(items)
    if why or not waits:
        return f"no notice of an approval in the wrong window: {why or 'nothing waits'}"
    if not keep(state_dir, notice_of(typed, waits), typed.at):
        return "its notice was kept before"
    return f"it approved nothing: a notice for the phone, {len(waits)} waiting"


def current(state_dir: Path, waits: Sequence[str], now: datetime) -> tuple[NoticeFacts, ...]:
    """The notices my phone shows: each until one of the items it counted is not in <waits> any more, since I
    have then been where they are answered."""
    still = set(waits)
    return tuple(
        NoticeFacts(
            key=str(row["key"]),
            window=str(row["window"]),
            words=str(row["words"]),
            count=len(row["waits"]),
            at=datetime.fromisoformat(row["at"]),
        )
        for row in saved(state_dir, now)
        if still.issuperset(row["waits"])
    )
