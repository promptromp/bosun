#!/usr/bin/env python3
"""A repo window whose last turn ended on an API error while it holds unfinished work (design:
docs/design/events.md): "The response stopped arriving", a lost connection, a login or a usage limit.
The agent runs and is idle, so nothing else looks at it, and nobody learns that the work stopped.

Reported once the window has been idle for IDLE_SECONDS (its turn over: idle, or shell, a background
command of it still running), with no turn begun since. The unfinished work is the item the window was
at last whose latest activity in the ledger is neither a report nor `ledger idle`. The ledger's own
`working` is not enough: it goes when the window's turn ends, unless the window marked the item itself,
which most tasks handed over never are.

The orchestrator is told and decides. Nothing here sends the task again: a paid call may already have
been made.

Usage: failed_turns.py    (the facts JSON of `bosun events` on stdin)

Queues one `waiting` event per failed turn; `bosun events` runs it before the dispatcher. The Stuck
section of `bosun context` (lib/stuck_items.py) shows the same line, with events off too. Settings:
BOSUN_STATE_DIR, BOSUN_ORCHESTRATOR; BOSUN_EVENTS_NOW sets the time for tests.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
import activity
import agent_state
import events
import ledger
from agent_files import FailedTurn
from event_model import EventsError, new_event


IDLE_SECONDS = 120
ERROR_EXCERPT = 200
NEXT_STEP = "Your last turn ended on an API error. Check what is already done, then carry on from there."


@dataclass(frozen=True)
class Stopped:
    """A window that stopped on an API error with <item> unfinished."""

    window: str
    item: str
    key: str  # the failed turn: its session and when it ended
    turn: FailedTurn

    def summary(self) -> str:
        """What follows "<window> is" in the event's line and in Stuck."""
        error = activity.excerpt(self.turn.text, ERROR_EXCERPT) or "no text"
        return (
            f"idle since its last turn ended on an API error at {self.turn.at.astimezone():%H:%M} "
            f'("{error}"), '
            f"with {self.item} unfinished | next: bosun delegate --update {shlex.quote(self.item)} "
            f"--details '{NEXT_STEP}'"
        )


def unfinished(held: Iterable[activity.Item]) -> activity.Item | None:
    """Of the items a window holds, the one it was at last that it neither reported nor put aside since."""
    ended = (activity.REPORT, activity.IDLE_MARK)
    return activity.active_item(
        [item for item in held if (activity.last_activity(item) or {}).get("event") not in ended]
    )


def failed_windows(windows: Iterable[tuple[str, int]], now: datetime) -> list[tuple[str, str, FailedTurn]]:
    """The windows idle for IDLE_SECONDS whose last turn failed: (window, the failed turn's key, the turn)."""
    found = []
    for name, pid in windows:
        entry = agent_state.record(pid)
        if not entry or entry.get("status") not in events.TURN_OVER:
            continue
        if events.seconds_in_status(entry, now) < IDLE_SECONDS:
            continue
        if turn := agent_state.failed_turn(entry):
            found.append((name, f"{entry.get('sessionId')}:{turn.at.isoformat()}", turn))
    return found


def stopped(
    windows: Iterable[tuple[str, int]], now: datetime, items: Callable[[], Iterable[activity.Item]]
) -> list[Stopped]:
    """The repo <windows> (name, agent pid) that stopped on an API error with work unfinished; <items>: the
    ledger's, read only once a turn failed."""
    failed = failed_windows(windows, now)
    known = list(items()) if failed else []
    found = []
    for window, key, turn in failed:
        item = unfinished(activity.held(known, window, ledger.is_open))
        if item:
            found.append(Stopped(window, str(item["id"]), key, turn))
    return found


def note(state_dir: Path, found: Iterable[Stopped], now: datetime) -> None:
    """Queue an event for each of <found> whose failed turn has none yet."""
    for one in found:
        event = new_event(
            "waiting", window=one.window, origin=one.window, item=one.item, summary=one.summary(), now=now
        )
        events.append_failed_turn(state_dir, one.key, event)


def ledger_items() -> Iterable[activity.Item]:
    items: dict[str, activity.Item] = ledger.load()["items"]
    return items.values()


def main(env: Mapping[str, str] = os.environ) -> int:
    try:
        state_dir = Path(env["BOSUN_STATE_DIR"])
        ledger.configure(state_dir)
        facts = events.Facts.from_json(json.load(sys.stdin))
        windows = [w for w in facts.windows if w[0] != env.get("BOSUN_ORCHESTRATOR")]
        now = events.current_time(env)
        note(state_dir, stopped(windows, now, ledger_items), now)
    except (EventsError, ledger.LedgerError, KeyError, OSError, json.JSONDecodeError) as exc:
        print(f"failed turns: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
