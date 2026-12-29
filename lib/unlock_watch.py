#!/usr/bin/env python3
"""An approved step that needs the Mac unlocked (`bosun ledger propose --needs-unlocked-mac`: a TestFlight
upload, any signing with the login keychain), reported the moment the Mac is (design: docs/design/events.md,
"The Mac is unlocked").

While an open item has such a proposal, approved and not carried out, `bosun events --once` runs this before
the dispatcher. It reads the lock state (`ioreg`, read-only) and keeps, in the events' state:
- one `mac-unlocked` event per unlock and item, which the dispatcher sends at once (event_model.AT_ONCE).
  An approval given while the Mac is unlocked is reported too, unless the step was handed over by then;
- which steps were handed over: a `bosun delegate` or `delegate --update` on the item since its approval,
  made while the Mac was unlocked (one made while it was locked counts for nothing). Such a step still waits
  until it is recorded as carried out, so the next unlock reports it too, but says to check first: doing it
  twice is worse (a second upload). The unlock it was handed over in reports it no more;
- until when the phone says that the Mac has to be unlocked: from the first locked reading after the approval
  to the next unlock, once per approval (`phone_waits`, which `bosun phone report` sends).
An event that no longer holds (the Mac locked again, the step handed over since or closed) is taken out of
the queue, so the orchestrator never gets a stale one.

A lock state that cannot be read counts as locked.

Usage: unlock_watch.py tick     (as `bosun events --once` runs it)
       unlock_watch.py lines    the lines for `bosun context`, from the lock state now
Settings: BOSUN_STATE_DIR; BOSUN_EVENTS_NOW sets the time for tests.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import approvals
import events
import ledger
from event_model import MAC_UNLOCKED, Event, EventsError, new_event, short


IOREG = ("ioreg", "-n", "Root", "-d1")
IOREG_SECONDS = 5
LOCKED = re.compile(r'"IOConsoleLocked"\s*=\s*(\w+)')
# The history entries that hand an item's work to a window (a move to another window does not say to do it).
HANDED = ("delegated", "update")
VIA_MOOT = "moot"  # how an event leaves the queue when its step no longer waits
HAND_OVER = "approved, and the Mac is unlocked now: hand it over"
CHECK_FIRST = "not recorded as carried out: check whether it was, and hand it over again only if not"
NONE = "(none)"

Item = Mapping[str, Any]


# ---- the lock state ------------------------------------------------------------------------------


def says_locked(text: str) -> bool:
    """Whether `ioreg -n Root -d1` says the console is locked: anything but one plain No counts as locked."""
    return LOCKED.findall(text) != ["No"]


def mac_locked() -> bool:
    try:
        done = subprocess.run(
            IOREG,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=IOREG_SECONDS,
            stdin=subprocess.DEVNULL,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return True
    return says_locked(done.stdout)


# ---- what waits, and what was seen of it ---------------------------------------------------------


@dataclass(frozen=True)
class Waiting:
    """An open item whose approved step needs the Mac unlocked."""

    item: str
    title: str
    action: str
    approved: datetime
    handed: datetime | None  # its last hand-over since the approval


@dataclass(frozen=True)
class Seen:
    """What the watch saw of one approval."""

    approved: str
    locked: bool = False  # the Mac was locked at some reading since the approval
    freed: bool = False  # it was unlocked after that: the phone has said its piece
    told: bool = False  # reported in this unlock
    handed: bool = False  # handed over while the Mac was unlocked, for this approval


@dataclass(frozen=True)
class Watch:
    """The last reading (none: ""), and each waiting item's Seen."""

    at: str = ""
    locked: bool = False
    items: dict[str, Seen] = field(default_factory=dict)

    @classmethod
    def of(cls, data: Mapping[str, Any]) -> Watch:
        if not data:
            return cls()
        items = {str(item): Seen(**seen) for item, seen in data["items"].items()}
        return cls(str(data["at"]), bool(data["locked"]), items)


def iso(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="seconds")


def waits_for_unlock(item: Item) -> bool:
    """Whether <item> is open with an approved proposal that needs the Mac unlocked, not carried out yet."""
    proposal = item.get("proposal") or {}
    if not proposal.get(approvals.NEEDS_UNLOCKED_MAC) or not ledger.is_open(dict(item)):
        return False
    return approvals.proposal_status(proposal) == approvals.APPROVED_UNUSED


def last_hand_over(item: Item, approved: datetime) -> datetime | None:
    entries = (entry for entry in item.get("history") or [] if entry.get("event") in HANDED)
    times = (datetime.fromisoformat(entry["at"]) for entry in entries)
    return max((at for at in times if at >= approved), default=None)


def waiting_step(item: Item) -> Waiting:
    """<item>, for which waits_for_unlock holds."""
    proposal = item["proposal"]
    approved = datetime.fromisoformat(proposal["approval"]["at"])
    title, action = str(item.get("title") or ""), str(proposal.get("action") or "").strip()
    return Waiting(str(item["id"]), title, action, approved, last_hand_over(item, approved))


def waiting(items: Iterable[Item]) -> list[Waiting]:
    """The approved steps that need the Mac unlocked and are not recorded as carried out, oldest yes first."""
    found = (waiting_step(item) for item in items if waits_for_unlock(item))
    return sorted(found, key=lambda one: (one.approved, one.item))


def handed_over(one: Waiting, seen: Seen, watch: Watch, locked: bool) -> bool:
    """Whether <one> was handed over with the Mac unlocked: one of the two readings around the hand-over says
    so (the Mac <locked> now, or at the <watch>'s last reading). An older one was judged at that reading.
    """
    if seen.handed:
        return True
    if one.handed is None or (watch.at and one.handed < datetime.fromisoformat(watch.at)):
        return False
    return not locked or bool(watch.at and not watch.locked)


def look(one: Waiting, watch: Watch, locked: bool) -> Seen:
    """What is known of <one> with the Mac <locked> now (before anything is reported)."""
    seen = watch.items.get(one.item)
    if seen is None or seen.approved != iso(one.approved):
        seen = Seen(iso(one.approved))
    handed = handed_over(one, seen, watch, locked)
    if locked:
        return replace(seen, handed=handed, locked=True, told=False)
    told = seen.told or (handed and not seen.handed)  # handed over in this unlock: nothing to report in it
    return replace(seen, handed=handed, freed=seen.freed or seen.locked, told=told)


def step(
    watch: Watch, waits: Sequence[Waiting], locked: bool, now: datetime
) -> tuple[Watch, list[tuple[Waiting, Seen]]]:
    """One reading: the watch after it, and the steps to report now with what is known of each."""
    looked = {one.item: look(one, watch, locked) for one in waits}
    report = [(one, looked[one.item]) for one in waits if not locked and not looked[one.item].told]
    after = {item: replace(seen, told=not locked) for item, seen in looked.items()}
    return Watch(iso(now), locked, after), report


# ---- what is said of a step -------------------------------------------------------------------------


def since_text(approved: datetime) -> str:
    """What `bosun context` and the phone say of a step while the Mac is locked."""
    return f"approved, waits for the Mac to be unlocked since {approved.astimezone():%a %d %b %H:%M}"


def handed_text(one: Waiting) -> str:
    when = f" {one.handed.astimezone():%a %d %b %H:%M}" if one.handed else ""
    return f"approved, handed over{when}, {CHECK_FIRST}"


def now_text(one: Waiting, seen: Seen) -> str:
    """What is said of a step with the Mac unlocked."""
    return f"the Mac is unlocked now; {handed_text(one)}" if seen.handed else HAND_OVER


# ---- one run -------------------------------------------------------------------------------------


def queue(directory: Path, report: Sequence[tuple[Waiting, Seen]], now: datetime) -> None:
    """One event for each step of <report>, for a caller that holds the events' lock."""
    for number, (one, seen) in enumerate(report):
        at = now + timedelta(microseconds=number)  # an event's id is its time
        detail = f"| {short(one.action)}" if one.action else ""
        event = new_event(MAC_UNLOCKED, item=one.item, summary=now_text(one, seen), detail=detail, now=at)
        events.write(directory, event)


def stale(event: Event, waits: Mapping[str, Waiting], locked: bool) -> bool:
    """Whether a queued <event> no longer holds: the Mac is locked again, or its step waits no more or was
    handed over since."""
    one = waits.get(event.item)
    if locked or one is None:
        return True
    return one.handed is not None and iso(one.handed) >= iso(datetime.fromisoformat(event.at))


def tick(state_dir: Path, items: Iterable[Item], read_lock: Callable[[], bool], now: datetime) -> None:
    """Read the lock state while something waits for it, queue what is to report, and take out of the queue
    what no longer holds."""
    waits = waiting(items)
    locked = read_lock() if waits else True
    with events.locked(state_dir) as directory:
        state = events.State.load(directory)
        if not waits and not state.mac_lock:
            return
        watch, report = step(Watch.of(state.mac_lock), waits, locked, now)
        queued = [e for e in events.pending(directory, state) if e.type == MAC_UNLOCKED]
        by_item = {one.item: one for one in waits}
        state.mark([e for e in queued if stale(e, by_item, locked)], VIA_MOOT, now)
        queue(directory, report, now)
        state.mac_lock = asdict(watch) if waits else {}
        state.save(directory)


# ---- what the other commands show ----------------------------------------------------------------


def saved_watch(state_dir: Path) -> Watch:
    return Watch.of(events.State.load(events.events_dir(state_dir)).mac_lock)


def lines(items: Iterable[Item], watch: Watch, read_lock: Callable[[], bool]) -> list[str]:
    """`bosun context`'s line per step not recorded as carried out: that it waits, that it can go now (its
    event may have gone out with a check-in, which reads this instead), or that it was handed over."""
    waits = waiting(items)
    if not waits:
        return [NONE]
    locked = read_lock()
    return [f"- {one.item}: {context_text(one, look(one, watch, locked), locked)}" for one in waits]


def context_text(one: Waiting, seen: Seen, locked: bool) -> str:
    if locked:
        return handed_text(one) if seen.handed else since_text(one.approved)
    return f"{now_text(one, seen)} (if it was carried out: bosun ledger resolve {shlex.quote(one.item)} done)"


def phone_waits(items: Iterable[Item], watch: Watch) -> list[Waiting]:
    """The steps the phone says to unlock the Mac for, by the last tick's reading: locked since the approval,
    with no unlock in between, so that it says so once."""
    if not watch.at or not watch.locked:
        return []
    found = []
    for one in waiting(items):
        seen = watch.items.get(one.item)
        if seen and seen.approved == iso(one.approved) and seen.locked and not (seen.freed or seen.handed):
            found.append(one)
    return found


def main(argv: Sequence[str], env: Mapping[str, str] = os.environ) -> int:
    try:
        state_dir = Path(env["BOSUN_STATE_DIR"])
        items: list[Item] = list(ledger.load_at(state_dir)["items"].values())
        if list(argv) == ["tick"]:
            tick(state_dir, items, mac_locked, events.current_time(env))
        elif list(argv) == ["lines"]:
            print("\n".join(lines(items, saved_watch(state_dir), mac_locked)))
        else:
            print("usage: unlock_watch.py tick|lines", file=sys.stderr)
            return 2
    except (EventsError, ledger.LedgerError, KeyError, OSError, TypeError, ValueError) as exc:
        print(f"the watch for the Mac's unlock: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
