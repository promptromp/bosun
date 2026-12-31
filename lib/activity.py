"""What repo windows are doing with their items: what I typed in a window (user-said), which item a
window is on (its active item), and whether it is working on it now. Design:
docs/design/events.md.

Pure functions over the ledger's items and its `said` list; lib/ledger.py stores and prints, and
passes in a window's live Claude status.

- A window holds the open items delegated to it (`delegation.window`).
- Its active item is the held item with the latest activity: a hand-over or update, a move to it,
  something I said there, a `ledger working` mark or a report. `ledger idle` takes an item out.
- An item is working while it is its window's active item and the window's Claude is mid-turn
  (busy, a background shell, or a prompt waiting for me), or while its latest activity is a
  `ledger working` mark. A turn that ended leaves the window free.
- What I type in a window is recorded on the item(s) it is about: the held items it names by id,
  else the active item (the other held items are listed as also held, so a reader of any of them
  still finds it).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable
from typing import Any, Literal

from similar import words


Item = dict[str, Any]
StatusOf = Callable[[str], "str | None"]

# The history events that make an item its window's active item, and the one that ends that.
ACTIVITY_EVENTS = ("delegated", "update", "moved", "user-said", "working", "report", "idle")
WORKING_MARK = "working"
REPORT = "report"
IDLE_MARK = "idle"
# Claude statuses of a window that is mid-turn (Claude Code's session record).
MID_TURN = ("busy", "shell", "waiting")
# What I said, as kept: verbatim up to this many characters; history notes and listings show less.
MAX_SAID_LENGTH = 2000
EXCERPT_LENGTH = 200
# The longest message the phone sends a window through the relay, in code points (docs/design/phone-relay.md).
PHONE_MESSAGE_MAX = 2000
# Prompts bosun itself types into a window (delegate, send, check-in, refresh), and messages
# Claude Code injects that are not mine (peer sessions, background tasks). Never "user-said".
BOSUN_PREFIXES = (
    "Ledger id",
    "Ledger item",
    "Update to ledger item",
    "Run this task in a subagent",
    "[bosun",
)
# What Claude Code injects as a prompt rather than me typing it (UserPromptSubmit fires for these
# too): every injected message opens with a tag (<agent-message> for a subagent's hand-back,
# <cross-session-message>, <task-notification>, <system-reminder>, <local-command-stdout>,
# <command-name>, <bash-input> ...), so any opening "<" counts (as approvals always took it), not a
# list of tag names that each Claude Code release grows. A prompt of mine that opens with "<" (pasted
# HTML) is not recorded as said: the safe side, since said words carry my authority. The bracketed notices are
# listed by name (verified on Claude Code 2.1.336's transcripts); "[Image #1]" stays mine.
INJECTED_OPENING = "<"
NOT_TYPED_PREFIXES = (
    "[Cross-session",
    "[SYSTEM NOTIFICATION",
    "[Request interrupted",
    "[Subagent hand-back]",
    "Another Claude session sent a message",
)
SUBAGENT_PREFIXES = ("<agent-message", "[Subagent hand-back]")  # of those, a subagent's
SLASH = "/"
BOSUN_COMMANDS = "/bosun:"  # the orchestrator's own (its chores), which bosun types
# What a message from the phone never starts with, after white space: / (a slash command), ! (Claude Code's
# shell mode) and # (its memory). Refused for every agent, whatever its own prefixes do.
PHONE_REFUSED_STARTS = ("/", "!", "#")
PASTED = re.compile(r"</?pasted_content[^>]*>")


def excerpt(text: str, limit: int = EXCERPT_LENGTH) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def unwrap(text: str) -> str:
    """A prompt as typed: Claude Code wraps a long paste in <pasted_content> tags."""
    return PASTED.sub("", text).strip()


def prompt_hash(text: str) -> str:
    """How a prompt bosun pasted is recognised when the window's hook sees it."""
    return hashlib.sha256(" ".join(unwrap(text).split()).encode()).hexdigest()[:16]


def is_injected(text: str) -> bool:
    """Whether a prompt is a message Claude Code injected (a subagent's hand-back, a peer session's
    message, a task notification, a notice), not words I typed."""
    stripped = unwrap(text)
    return stripped.startswith((INJECTED_OPENING, *NOT_TYPED_PREFIXES))


# Who said a prompt that is mine: "you", typed in the window (also by Claude Code's Remote Control, whose
# prompts are ordinary user turns), or "phone", a message the relay delivered (`bosun send` noted it on
# events' phone list). Only "you" is ever a quote of my words (approvals.is_genuine).
Who = Literal["you", "phone"]
# Who sent any prompt: me, bosun, a subagent handing back, or "other": a command typed with / or !, its
# output, a notice or another session's message.
Sender = Literal["you", "phone", "bosun", "subagent", "other"]


def sender(
    text: str, pasted: Iterable[str] = (), phone: Iterable[str] = (), drain_prompt: str = ""
) -> Sender:
    """Who sent a prompt, by its opening, bosun's drain prompt and the hashes of what bosun <pasted> and of
    what I sent from the <phone>. The one check: who_said (the prompt hook, a quote of my words) and the
    learning digest's labels both come from it. The paste list wins over the phone list: what bosun types
    (an answer from the phone included) is never mine."""
    stripped = unwrap(text)
    if stripped.startswith(SUBAGENT_PREFIXES):
        return "subagent"
    if is_bosuns(stripped, pasted, drain_prompt):
        return "bosun"
    if not stripped or is_injected(stripped) or stripped.startswith(SLASH):
        return "other"
    return "phone" if prompt_hash(stripped) in set(phone) else "you"


def is_bosuns(stripped: str, pasted: Iterable[str], drain_prompt: str) -> bool:
    """Whether bosun sent the prompt <stripped> (unwrapped): a known opening, its drain prompt, or a hash on
    the paste list."""
    if stripped.startswith((BOSUN_COMMANDS, *BOSUN_PREFIXES)):
        return True
    if drain_prompt and " ".join(stripped.split()) == " ".join(drain_prompt.split()):
        return True
    return prompt_hash(stripped) in set(pasted)


def who_said(
    text: str, pasted: Iterable[str] = (), phone: Iterable[str] = (), drain_prompt: str = ""
) -> Who | None:
    """Who said a prompt (sender): None when it is not mine (a prompt bosun pasted, by hash or by its known
    openings, a slash command, something Claude Code injected); "phone" when its hash is on the phone
    list; else "you"."""
    who = sender(text, pasted=pasted, phone=phone, drain_prompt=drain_prompt)
    return who if who in ("you", "phone") else None


def is_mine(text: str, pasted: Iterable[str] = (), drain_prompt: str = "", phone: Iterable[str] = ()) -> bool:
    """Whether a prompt is mine (who_said): typed in the window, by Remote Control or from the phone
    through the relay; not pasted by bosun, not a slash command, not injected by Claude Code."""
    return who_said(text, pasted=pasted, phone=phone, drain_prompt=drain_prompt) is not None


def phone_message_problem(text: str) -> str | None:
    """Why `bosun send` refuses <text> from the phone through the relay, or None: an empty message, one
    over PHONE_MESSAGE_MAX code points, or one that starts with one of PHONE_REFUSED_STARTS after white
    space (a slash command can change settings for every session; ! runs a shell, # writes memory)."""
    if not text.strip():
        return "the message from the phone is empty"
    if len(text) > PHONE_MESSAGE_MAX:
        return f"the message from the phone is longer than {PHONE_MESSAGE_MAX:,} characters ({len(text):,})"
    if text.lstrip().startswith(PHONE_REFUSED_STARTS):
        return "a message from the phone never starts with /, ! or # (a command, the shell or memory)"
    return None


def held(items: Iterable[Item], window: str, is_open: Callable[[Item], bool]) -> list[Item]:
    """The open items delegated to <window>."""
    return [i for i in items if (i.get("delegation") or {}).get("window") == window and is_open(i)]


def last_activity(item: Item) -> dict[str, Any] | None:
    return next((h for h in reversed(item.get("history") or []) if h.get("event") in ACTIVITY_EVENTS), None)


def active_item(held_items: list[Item]) -> Item | None:
    """The held item with the latest activity, unless that was `ledger idle`."""
    latest: tuple[str, Item] | None = None
    for item in held_items:
        entry = last_activity(item)
        if entry and entry["event"] != IDLE_MARK and (latest is None or entry["at"] >= latest[0]):
            latest = (entry["at"], item)
    return latest[1] if latest else None


def attribute(text: str, held_items: list[Item]) -> tuple[list[str], list[str]]:
    """(items the prompt is about, other items the window holds): the held items it names by id,
    else the one whose title shares the most words with it (if one does more than the others),
    else the window's active item, else all of them."""
    ids = [i["id"] for i in held_items]
    named = [item_id for item_id in ids if re.search(rf"(?<![\w:/]){re.escape(item_id)}(?![\w/#])", text)]
    if not named:
        best = by_title(text, held_items) or active_item(held_items)
        named = [best["id"]] if best else ids
    return named, [item_id for item_id in ids if item_id not in named]


def by_title(text: str, held_items: list[Item]) -> Item | None:
    """The held item whose title shares the most content words with <text>, if exactly one does."""
    said = words(text)
    scored = sorted(((len(said & words(i.get("title") or "")), i) for i in held_items), key=lambda p: -p[0])
    if not scored or scored[0][0] == 0 or (len(scored) > 1 and scored[1][0] == scored[0][0]):
        return None
    return scored[0][1]


def said_items(entry: dict[str, Any]) -> list[str]:
    """Every item a user-said entry concerns: the ones it is recorded on, then the also-held."""
    return [*entry.get("items", []), *entry.get("also_held", [])]


def is_working(item: Item, held_items: list[Item], status_of: StatusOf) -> bool:
    """Whether <item>'s window is working on it now (see the module docstring)."""
    window = (item.get("delegation") or {}).get("window")
    active = active_item(held_items)
    if not window or active is None or active["id"] != item["id"]:
        return False
    entry = last_activity(item)
    return bool(entry and entry["event"] == WORKING_MARK) or status_of(window) in MID_TURN
