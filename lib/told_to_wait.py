"""Whether the last thing handed to a window tells it to wait (pure).

Such an item is silent because it was told to be, so its silence is no sign of a window that stopped: the
watchdog's `ledger-stuck` check and `bosun context`'s Stuck section (lib/watchdog.py's `stuck_finding`,
lib/stuck_items.py) both ask here. Only the last hand-over counts, so a later one without the wait ends it.

The wait must open a sentence ("report once CI is green" is an order to act), wherever that sentence stands.
It counts also in an update that asks for work or a report after the wait ("Wait for the checks, mark it
ready once they pass, and report"): my choice of 2026-12-27, so its silence raises no alert either.
"""

from __future__ import annotations

import re
from typing import Any

import ledger


WAITS = re.compile(
    r"(?:please )?(?:wait|hold) (?:for|until)\b"
    r"|(?:there is )?nothing to do (?:here )?(?:until|before)\b"
    r"|no (?:need to report|report (?:is )?needed) (?:until|before)\b",
    re.IGNORECASE,
)
# The options a decision's update lists are not read: one I did not choose may start with "Wait".
OPTIONS_LINE = "Options were: "
SENTENCE_END = re.compile(r"\n|[.:;!?]\s+")


def last_update(item: dict[str, Any]) -> str:
    """The text last handed to <item>'s window, "" when it never got one."""
    entries = reversed(item.get("history") or [])
    return next((str(e.get("note", "")) for e in entries if e.get("event") in ledger.HANDOVER_EVENTS), "")


def says_to_wait(text: str) -> bool:
    lines = [line for line in text.splitlines() if not line.startswith(OPTIONS_LINE)]
    return any(WAITS.match(sentence.strip()) for sentence in SENTENCE_END.split("\n".join(lines)))


def told_to_wait(item: dict[str, Any]) -> bool:
    """Whether the last hand-over of <item> tells its window to wait."""
    return says_to_wait(last_update(item))
