#!/usr/bin/env python3
"""Events from repo sessions, pushed to the orchestrator (design: docs/design/events.md).

Usage: events.py dispatch [--dry-run]    (facts JSON on stdin; run it as `bosun events`)
       events.py prompt                  the orchestrator's prompt hook: the pending events for its prompt
       events.py covered                 mark every pending event delivered (a check-in went out)
       events.py pasted <window>         `bosun send` pastes the text on stdin into <window>
       events.py phone <window>          `bosun send` from the relay pastes my message on stdin into <window>
       events.py phone-check             whether the phone may send the message on stdin (exit 3: no, and why)
       events.py status | list [--all]

With BOSUN_EVENTS_ENABLED=1, the ledger appends an event when a repo session reports, records
outreach or spawns a task, and when I type in a repo window (user-said); the dispatcher adds one
when a repo window waits at a prompt. Events are kept in $BOSUN_STATE_DIR/events/queue.jsonl
(append-only, one JSON object per line, each with an id); state.json next to it records which were
delivered, when and how, and the dispatcher's last run.

The dispatcher runs from the check-in loop every BOSUN_EVENTS_INTERVAL_SECONDS. It delivers one
batched summary to the orchestrator, through `bosun send --no-item` (the transport), only when:
- events are pending that the orchestrator did not cause itself;
- a lane is due (lib/event_lanes.py): its newest event is its debounce old (a burst becomes one
  delivery), or its oldest has waited its longest wait. The fast lane (BOSUN_EVENTS_FAST_KINDS)
  uses BOSUN_EVENTS_FAST_DEBOUNCE_SECONDS / _FAST_MAX_WAIT_SECONDS, the routine lane
  BOSUN_EVENTS_DEBOUNCE_SECONDS / _MAX_WAIT_SECONDS, or the AWAY_ ones while nobody typed in
  tmux for BOSUN_EVENTS_AWAY_MINUTES; a delivery takes every pending event;
- the orchestrator is on today's conversation and its turn ended BOSUN_EVENTS_MIN_IDLE_SECONDS
  ago: idle, or shell (only a background command still runs; not busy, never at a prompt), and
  nobody typed in its own window within BOSUN_ACTIVE_CLIENT_MINUTES (a tmux client showing that
  window; typing in another window holds nothing back);
- fewer than BOSUN_EVENTS_MAX_PER_HOUR deliveries went out in the last hour, a rolling hour (the
  rest go once the oldest of them is an hour old, or with the next prompt or check-in).
With my word among the pending events (event_model.YOURS: a phone answer), only the turn gate applies: the
orchestrator runs, its turn is over (idle or shell), it is on today's conversation, and nobody is typing in
its own window (the facts' `blocked`: `bosun send`'s paste_blocker; the prompt typed there brings the events
through the prompt hook); the delivery is marked `yours` and the budget does not count it. So it is with an
event that is worth a turn at once (event_model.AT_ONCE: the Mac unlocked while an approved step waits for
that, lib/unlock_watch.py), whose delivery is marked `at_once` instead: it is no word of mine.
The summary (lib/event_summary.py) shows BOSUN_EVENTS_MAX_LINES events, each with up to
BOSUN_EVENTS_INLINE_CHARS of what was recorded.
A delivery marks its events delivered (at least once: a crash between the send and the mark sends
them again). A check-in that goes out marks the pending events as covered by it.

With BOSUN_EVENTS_IN_PROMPTS=1 (the default) the orchestrator's UserPromptSubmit hook (`bosun events
--prompt`) attaches the pending events to whatever prompt it is about to take: mine, a check-in or a
delivery. Those turns happen anyway, so no lane, gate or budget applies, and events reach it while I talk
to it instead of waiting until I stop. A send claims its events first (`in_flight`), so its own paste,
which fires that hook, never brings them twice.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import activity
import agent_files
import agent_state
import approvals
import event_lanes
import event_summary
import signals
from event_lanes import Lanes, Timing
from event_model import AT_ONCE, SUMMARY_LENGTH, YOURS, Event, EventsError, new_event, parse_kinds, short
from event_summary import Render


BOSUN = Path(__file__).resolve().parent.parent / "bin" / "bosun"
SUBDIR = "events"
QUEUE_FILE = "queue.jsonl"
STATE_FILE = "state.json"
LOCK_FILE = "lock"
# Prompts bosun pasted into a window (`bosun send`), by hash, so neither the window's hook nor a
# quote of my words (kg --from-user) takes them for mine; how long one counts and is kept (longer than
# knowledge.QUOTE_MAX_AGE, as long as a quote looks back, by the hours a queued paste may wait behind a
# long turn), and how many lines the file keeps at most.
PASTED_FILE = "pasted.jsonl"
PASTED_HOURS = 30
PASTED_KEEP = 500
# Messages I sent a window from the phone through the relay (`bosun send` under BOSUN_VIA_RELAY), by hash,
# kept as the paste list is (PASTED_HOURS, PASTED_KEEP): mine, marked as the phone's, never a quote of my
# words (activity.who_said; a hash on the paste list wins).
PHONE_FILE = "phone.jsonl"
# How far back a prompt can still be told apart from those lists: a paste or a phone message may reach the
# transcript up to QUEUED_HOURS after it was noted, so one delivered earlier than PASTED_HOURS - QUEUED_HOURS
# ago may have lost its entry, and would read as typed. An older prompt is never a quote of my words
# (approvals.Speaker.since; an approval checked when it was recorded keeps counting, approvals.verified_when).
QUEUED_HOURS = 6
CLASSIFIED_HOURS = PASTED_HOURS - QUEUED_HOURS
SECONDS_PER_HOUR = 3600
DELIVERED_RETENTION_DAYS = 7
WAITING_SEEN_KEEP = 100  # prompts remembered as already turned into waiting events
SECONDS_PER_DAY = 86400
SECONDS_PER_HOUR = 3600
MS_PER_SECOND = 1000
VIA_SEND = "send"
VIA_CHECKIN = "check-in"
VIA_OWN = "own"  # caused by the orchestrator itself: never delivered to it
VIA_PROMPT = "prompt"  # attached to a prompt the orchestrator was about to take anyway (its prompt hook)
IN_FLIGHT_SECONDS = 900  # a send claimed longer ago crashed: its events are pending again for the prompt hook
PROMPT_LOCK_SECONDS = 2.0  # the most the prompt hook waits for the lock; then it attaches nothing
NOTHING_PENDING = "nothing pending"
# The deliveries outside the hourly budget, by their mark, with what the log says of one: my word (YOURS), and
# what is worth a turn at once (AT_ONCE).
FREE_YOURS, FREE_AT_ONCE = "yours", "at_once"
FREE = {FREE_YOURS: "your answer on the phone", FREE_AT_ONCE: "the Mac is unlocked"}
# The orchestrator's turn is over: idle, or shell (only a background command still runs). It takes a
# prompt in both, and the command's completion notice queues behind it. In both, statusUpdatedAt is
# when the turn ended, so the idle time counts from there (agent_turn_over in lib/common.sh).
TURN_OVER = ("idle", "shell")


# ---- the queue ---------------------------------------------------------------------------------


def events_dir(state_dir: Path) -> Path:
    return state_dir / SUBDIR


class LockBusy(EventsError):
    """The lock stayed held past the wait the caller gave."""


@contextlib.contextmanager
def locked(state_dir: Path, wait: float | None = None) -> Iterator[Path]:
    """The queue's folder, under its lock; <wait>: give up after that many seconds (LockBusy)."""
    directory = events_dir(state_dir)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / LOCK_FILE).open("w") as lock:
        if wait is None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        else:
            take_within(lock.fileno(), wait)
        yield directory


def take_within(fd: int, wait: float) -> None:
    deadline = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise LockBusy(f"the events lock stayed held for {wait:g}s") from None
            time.sleep(0.05)


def write(directory: Path, event: Event) -> None:
    """Append <event> to the queue (the caller holds the lock)."""
    with (directory / QUEUE_FILE).open("a") as queue:
        queue.write(json.dumps(asdict(event), sort_keys=True) + "\n")


def append(state_dir: Path, event: Event) -> Event:
    """Add <event> (event_model.new_event) to the queue."""
    with locked(state_dir) as directory:
        write(directory, event)
    return event


def append_failed_turn(state_dir: Path, turn: str, event: Event) -> None:
    """Add <event> about its window's failed turn <turn> (lib/failed_turns.py), unless that turn has one."""
    with locked(state_dir) as directory:
        state = State.load(directory)
        if state.failed_turns.get(event.window) == turn:
            return
        write(directory, event)
        state.failed_turns[event.window] = turn
        state.save(directory)


def read_queue(directory: Path) -> list[Event]:
    try:
        lines = (directory / QUEUE_FILE).read_text().splitlines()
    except FileNotFoundError:
        return []
    found = []
    for line in lines:
        with contextlib.suppress(json.JSONDecodeError, TypeError):
            found.append(Event.of(json.loads(line)))
    return sorted(found, key=lambda e: e.id)


@dataclass
class State:
    delivered: dict[str, str] = field(default_factory=dict)  # event id -> "<via> <when>"
    deliveries: list[dict[str, Any]] = field(default_factory=list)  # when, via, events (recent)
    waiting_seen: list[str] = field(default_factory=list)  # prompts already turned into events
    failed_turns: dict[str, str] = field(default_factory=dict)  # window -> its last failed turn with an event
    mac_lock: dict[str, Any] = field(default_factory=dict)  # lib/unlock_watch.py's Watch, while a step waits
    last_tick: str | None = None
    last_error: dict[str, str] | None = None  # when, what: the last failed delivery
    last_reason: str = ""  # why the last run delivered nothing (logged only when it changes)
    in_flight: dict[str, Any] = field(default_factory=dict)  # at, events: what a send is delivering now

    @classmethod
    def load(cls, directory: Path) -> State:
        try:
            data = json.loads((directory / STATE_FILE).read_text())
        except FileNotFoundError:
            return cls()
        except (OSError, json.JSONDecodeError) as exc:
            raise EventsError(f"unreadable {directory / STATE_FILE} ({exc}); move it aside") from exc
        return cls(**{k: data[k] for k in cls.__dataclass_fields__ if k in data})

    def save(self, directory: Path) -> None:
        replace_text(directory / STATE_FILE, json.dumps(asdict(self), indent=2, sort_keys=True))

    def mark(self, events: list[Event], via: str, when: datetime) -> None:
        for event in events:
            self.delivered[event.id] = f"{via} {when.isoformat(timespec='seconds')}"

    def sending(self, now: datetime) -> set[str]:
        """The events a send claimed and has not settled, unless it claimed them so long ago it crashed."""
        at = self.in_flight.get("at")
        if not isinstance(at, str) or before(at, now.timestamp() - IN_FLIGHT_SECONDS):
            return set()
        return {str(i) for i in self.in_flight.get("events") or []}

    def deliveries_on(self, day: date, via: str = VIA_SEND, free: str = "") -> int:
        """The deliveries of <day> by <via>: by default those the hourly budget counts, or with <free> (one of
        FREE) those marked so, which it never counts."""
        return sum(
            1
            for d in self.deliveries
            if d["via"] == via
            and free_mark(d) == free
            and datetime.fromisoformat(d["at"]).astimezone().date() == day
        )

    def counted_since(self, now: datetime) -> list[datetime]:
        """When each delivery the budget counts (a send, not one of FREE) went out in the hour up to <now>,
        oldest first."""
        start = now - timedelta(seconds=SECONDS_PER_HOUR)
        times = (
            datetime.fromisoformat(d["at"])
            for d in self.deliveries
            if d["via"] == VIA_SEND and not free_mark(d)
        )
        return sorted(t for t in times if start < t <= now)

    def forget(self, old: set[str], cutoff: float) -> None:
        """Drop the marks of pruned events, and deliveries older than <cutoff>."""
        self.delivered = {k: v for k, v in self.delivered.items() if k not in old}
        self.deliveries = [d for d in self.deliveries if not before(d["at"], cutoff)]


def free_mark(delivery: Mapping[str, Any]) -> str:
    """Which of FREE <delivery> is marked with, or "" for one the hourly budget counts."""
    return next((mark for mark in FREE if delivery.get(mark)), "")


def pending(directory: Path, state: State) -> list[Event]:
    return [e for e in read_queue(directory) if e.id not in state.delivered]


def prune(directory: Path, state: State, now: datetime) -> None:
    """Drop delivered events (and their marks) older than the retention, under the lock."""
    cutoff = now.timestamp() - DELIVERED_RETENTION_DAYS * SECONDS_PER_DAY
    events = read_queue(directory)
    old = {e.id for e in events if e.id in state.delivered and before(e.at, cutoff)}
    if not old:
        return
    rewrite_queue(directory, [e for e in events if e.id not in old])
    state.forget(old, cutoff)


def rewrite_queue(directory: Path, events: list[Event]) -> None:
    replace_text(
        directory / QUEUE_FILE, "".join(json.dumps(asdict(e), sort_keys=True) + "\n" for e in events)
    )


def replace_text(path: Path, text: str) -> None:
    """Write <path> whole through a temporary file beside it and a rename, under the events lock the
    caller holds: a reader that takes no lock (the hook, the guard, kg reading pasted.jsonl) sees the
    file before or after, never one truncated or half written."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def before(at: str, cutoff: float) -> bool:
    return datetime.fromisoformat(at).timestamp() < cutoff


# ---- prompts bosun pasted ---------------------------------------------------------------------


def note_pasted(state_dir: Path, window: str, text: str) -> None:
    """`bosun send` is about to paste <text> into <window>."""
    _note(state_dir, PASTED_FILE, window, text, datetime.now(UTC))


def note_phone(state_dir: Path, window: str, text: str, now: datetime) -> None:
    """`bosun send` from the relay is about to paste <text>, a message I sent from the phone, into
    <window> (at <now>)."""
    _note(state_dir, PHONE_FILE, window, text, now)


def _note(state_dir: Path, name: str, window: str, text: str, now: datetime) -> None:
    """Add <text>'s hash for <window> to the list <name>, dropping what is older than PASTED_HOURS and
    keeping at most PASTED_KEEP earlier lines."""
    line = json.dumps(
        {"at": now.isoformat(timespec="seconds"), "window": window, "hash": activity.prompt_hash(text)}
    )
    with locked(state_dir) as directory:
        path = directory / name
        lines = path.read_text().splitlines() if path.exists() else []
        recent = [old for old in lines if _pasted_since(old, now) is not None]
        replace_text(path, "\n".join([*recent[-PASTED_KEEP:], line]) + "\n")


def _pasted_since(line: str, now: datetime) -> dict[str, Any] | None:
    """The entry of the pasted log's <line> if it is from the last PASTED_HOURS before <now>; None if
    older, or not an entry."""
    cutoff = now.timestamp() - PASTED_HOURS * SECONDS_PER_HOUR
    with contextlib.suppress(json.JSONDecodeError, KeyError, TypeError, ValueError):
        entry = json.loads(line)
        if isinstance(entry, dict) and not before(entry["at"], cutoff):
            return entry
    return None


def speaker(
    state_dir: str | os.PathLike[str] | None,
    window: str | None,
    drain_prompt: str,
    now: datetime | None = None,
) -> approvals.Speaker:
    """How to tell my prompts in <window> from what bosun put there: the hashes of what it pasted
    (pasted_hashes) and of what I sent from the phone (phone_hashes; none of either without a state
    folder or a window), its drain prompt, and since when a prompt can be told apart at all
    (CLASSIFIED_HOURS before <now>). What the guard, `ledger approve` and kg check a quote of my words
    with. <window> None: what bosun pasted into any window (a project's yes, which trusts no window's
    name)."""
    when = now or clock()
    since = when - timedelta(hours=CLASSIFIED_HOURS)
    if not state_dir or window == "":
        return approvals.Speaker(drain_prompt=drain_prompt, since=since)
    return approvals.Speaker(
        pasted=frozenset(pasted_hashes(Path(state_dir), window, when)),
        drain_prompt=drain_prompt,
        phone=frozenset(phone_hashes(Path(state_dir), window, when)),
        since=since,
    )


def clock() -> datetime:
    """Now (UTC), for speaker: what the tests move to check a quote hours later."""
    return datetime.now(UTC)


def pasted_hashes(state_dir: Path, window: str | None, now: datetime) -> set[str]:
    """Hashes of what bosun pasted into <window> (None: any) in the last PASTED_HOURS."""
    return _hashes(state_dir, PASTED_FILE, window, now)


def phone_hashes(state_dir: Path, window: str | None, now: datetime) -> set[str]:
    """Hashes of what I sent <window> from the phone in the last PASTED_HOURS."""
    return _hashes(state_dir, PHONE_FILE, window, now)


def _hashes(state_dir: Path, name: str, window: str | None, now: datetime) -> set[str]:
    try:
        lines = (events_dir(state_dir) / name).read_text().splitlines()
    except FileNotFoundError:
        return set()
    entries = (_pasted_since(line, now) for line in lines)
    return {
        str(entry["hash"])
        for entry in entries
        if entry is not None and window in (None, entry.get("window")) and "hash" in entry
    }


# ---- the dispatcher ----------------------------------------------------------------------------


# The shortest inline text that still shows something besides the pointer to the rest.
MIN_INLINE_CHARS = 80


@dataclass(frozen=True)
class Settings:
    """The BOSUN_* settings `bosun events` passes (defaults: lib/common.sh)."""

    env: Mapping[str, str]

    def text(self, name: str) -> str:
        value = self.env.get(f"BOSUN_{name}")
        if value is None:
            raise EventsError(f"BOSUN_{name} is not set; run this as `bosun events`")
        return value

    def number(self, name: str, minimum: float = 0) -> float:
        try:
            value = float(self.text(name))
        except ValueError as exc:
            raise EventsError(f"BOSUN_{name} must be a number, got {self.text(name)!r}") from exc
        if value < minimum:
            raise EventsError(f"BOSUN_{name} must be at least {minimum:g}, got {value:g}")
        return value

    def timing(self, lane: str) -> Timing:
        """BOSUN_EVENTS_<lane>DEBOUNCE_SECONDS and ..._MAX_WAIT_SECONDS."""
        return Timing(
            self.number(f"EVENTS_{lane}DEBOUNCE_SECONDS"), self.number(f"EVENTS_{lane}MAX_WAIT_SECONDS")
        )

    def lanes(self) -> Lanes:
        return Lanes(
            routine=self.timing(""),
            fast=self.timing("FAST_"),
            away=self.timing("AWAY_"),
            fast_kinds=parse_kinds(self.text("EVENTS_FAST_KINDS"), "BOSUN_EVENTS_FAST_KINDS"),
            away_minutes=self.number("EVENTS_AWAY_MINUTES"),
        )

    def render(self) -> Render:
        return Render(
            inline_chars=int(self.number("EVENTS_INLINE_CHARS", MIN_INLINE_CHARS)),
            max_lines=int(self.number("EVENTS_MAX_LINES", 1)),
        )

    def transport(self) -> str:
        transport = self.text("EVENTS_TRANSPORT")
        if transport not in TRANSPORTS:
            raise EventsError(f"BOSUN_EVENTS_TRANSPORT must be one of {', '.join(TRANSPORTS)}")
        return transport


@dataclass(frozen=True)
class Config:
    state_dir: Path
    orchestrator: str
    lanes: Lanes
    render: Render
    min_idle: float
    max_per_hour: int
    waiting_seconds: float
    active_client_minutes: float
    transport: str = VIA_SEND
    hook_signals: bool = True

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Config:
        settings = Settings(env)
        return cls(
            state_dir=Path(settings.text("STATE_DIR")),
            orchestrator=settings.text("ORCHESTRATOR"),
            lanes=settings.lanes(),
            render=settings.render(),
            min_idle=settings.number("EVENTS_MIN_IDLE_SECONDS"),
            max_per_hour=int(settings.number("EVENTS_MAX_PER_HOUR")),
            waiting_seconds=settings.number("EVENTS_WAITING_SECONDS"),
            active_client_minutes=settings.number("ACTIVE_CLIENT_MINUTES"),
            transport=settings.transport(),
            hook_signals=env.get("BOSUN_HOOK_SIGNALS", "1") == "1",
        )


@dataclass(frozen=True)
class Orchestrator:
    pid: int | None = None
    name: str = ""  # its Claude session's name
    expected_name: str = ""  # today's conversation
    blocked: str = ""  # why `bosun send` would not paste into its window now (paste_blocker), or ""
    # minutes since a keystroke in a tmux client showing its window (None: no client shows it): typing in
    # another window never holds a delivery
    typed_minutes: float | None = None


@dataclass(frozen=True)
class Facts:
    """What `bosun events` saw of tmux: the orchestrator, the repo windows' Claude pids, and
    minutes since the last keystroke in any attached client (None: no client attached), which says only
    whether I am away (lib/event_lanes.py)."""

    orchestrator: Orchestrator = Orchestrator()
    windows: tuple[tuple[str, int], ...] = ()
    client_idle_minutes: float | None = None

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> Facts:
        orch = data.get("orchestrator") or {}
        pid = orch.get("pid")
        return cls(
            Orchestrator(
                pid if isinstance(pid, int) else None,
                str(orch.get("name") or ""),
                str(orch.get("expected_name") or ""),
                str(orch.get("blocked") or ""),
                minutes(orch.get("typed_minutes")),
            ),
            tuple(
                (str(w["name"]), int(w["agent_pid"]))
                for w in data.get("windows") or []
                if isinstance(w.get("agent_pid"), int)
            ),
            minutes(data.get("client_idle_minutes")),
        )


def minutes(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


Record = Callable[[int], "dict[str, Any] | None"]


def seconds_in_status(record: Mapping[str, Any], now: datetime) -> float:
    updated = record.get("statusUpdatedAt")
    return now.timestamp() - updated / MS_PER_SECOND if isinstance(updated, (int, float)) else 0.0


def asked(config: Config, window: str, entry: Mapping[str, Any]) -> str:
    """What the waiting window was asked, from its hook signals (" (Bash: make test)"), or ""."""
    updated = entry.get("statusUpdatedAt")
    if not config.hook_signals or not isinstance(updated, (int, float)):
        return ""
    since = datetime.fromtimestamp(updated / MS_PER_SECOND) - signals.WAITING_SLACK
    question = signals.Signals.load(config.state_dir, window, entry.get("sessionId")).asking(since)
    return f" ({question})" if question else ""


def waiting_windows(config: Config, facts: Facts, state: State, now: datetime, record: Record) -> list[Event]:
    """New events for repo windows waiting at a prompt for BOSUN_EVENTS_WAITING_SECONDS: once
    per prompt (pid and status time)."""
    found = []
    for name, pid in facts.windows:
        entry = record(pid) if name != config.orchestrator else None
        if not entry or entry.get("status") != "waiting":
            continue
        key = f"{pid}:{entry.get('statusUpdatedAt')}"
        waited = seconds_in_status(entry, now)
        if key in state.waiting_seen or waited < config.waiting_seconds:
            continue
        state.waiting_seen = [*state.waiting_seen, key][-WAITING_SEEN_KEEP:]
        question = "" if agent_files.at_own_dialog(entry) else asked(config, name, entry)
        summary = f"waiting at {agent_files.waits_at(entry)} for {waited / 60:.0f} min{question}"
        found.append(new_event("waiting", window=name, origin=name, summary=summary, now=now))
    return found


def turn_gate(facts: Facts, now: datetime, record: Record) -> str | None:
    """Why the orchestrator cannot take a prompt now (not running, its turn not over, yesterday's
    conversation), or None if it can."""
    orch = facts.orchestrator
    entry = record(orch.pid) if orch.pid else None
    if entry is None:
        return "the orchestrator's Claude is not running"
    status, idle = str(entry.get("status") or "unknown"), seconds_in_status(entry, now)
    if status not in TURN_OVER:
        return f"the orchestrator is {status} (for {idle:.0f}s)"
    if orch.expected_name and orch.name != orch.expected_name:
        return (
            "the orchestrator is still on yesterday's conversation (a check-in, or bosun refresh"
            " of its window, starts today's)"
        )
    return None


def typing_gate(facts: Facts) -> str | None:
    """Why not to paste into the orchestrator's window now: someone is typing there (`bosun send` would wait,
    and the prompt being typed takes the events through the prompt hook anyway), or None."""
    blocked = facts.orchestrator.blocked
    return f"not pasting into the orchestrator's window: {blocked}" if blocked else None


def orchestrator_gate(config: Config, facts: Facts, now: datetime, record: Record) -> str | None:
    """Why the orchestrator cannot take a summary now, or None if it can: its turn over for min_idle, and
    nobody typed in its own window lately (typing in another window, such as answering a repo window's
    prompt, holds nothing back)."""
    reason = turn_gate(facts, now, record)
    if reason:
        return reason
    entry = record(facts.orchestrator.pid) or {} if facts.orchestrator.pid else {}
    status, idle = str(entry.get("status") or "unknown"), seconds_in_status(entry, now)
    if idle < config.min_idle:
        return f"the orchestrator has been {status} for only {idle:.0f}s (waits for {config.min_idle:.0f}s)"
    typed = facts.orchestrator.typed_minutes
    if typed is not None and typed < config.active_client_minutes:
        return f"you typed in the orchestrator's window {typed:.0f} minute(s) ago"
    return None


def send_via_bosun(config: Config, message: str) -> str | None:
    """The send transport: paste into the orchestrator's window like a check-in. None, or the error."""
    done = subprocess.run(
        [str(BOSUN), "send", "--no-item", config.orchestrator, "-"],
        input=message,
        capture_output=True,
        text=True,
        check=False,
    )
    return None if done.returncode == 0 else (done.stderr or done.stdout).strip()[-SUMMARY_LENGTH:]


Transport = Callable[[Config, str], "str | None"]
Emit = Callable[[str], None]
TRANSPORTS: dict[str, Transport] = {VIA_SEND: send_via_bosun}


@dataclass
class Tick:
    """What one dispatcher run decided: deliver these events, or why not."""

    deliver: list[Event] = field(default_factory=list)
    reason: str = ""
    free: str = ""  # one of FREE: outside the hourly budget, and why


def budget_gate(config: Config, state: State, now: datetime) -> str:
    """Why nothing goes now because BOSUN_EVENTS_MAX_PER_HOUR deliveries went out in the last hour (a rolling
    hour: the next may go once the oldest of them is an hour old); "" while the budget has room."""
    if config.max_per_hour <= 0:
        return "BOSUN_EVENTS_MAX_PER_HOUR is 0: events go only with a prompt or a check-in"
    counted = state.counted_since(now)
    if len(counted) < config.max_per_hour:
        return ""
    free = counted[len(counted) - config.max_per_hour] + timedelta(seconds=SECONDS_PER_HOUR)
    return (
        f"{len(counted)} deliveries in the last hour already; the next can go at {free.astimezone():%H:%M}"
        " (a prompt or a check-in takes them sooner)"
    )


def free_of(events: list[Event]) -> str:
    """Which of FREE a delivery of <events> is, or ""."""
    kinds = {e.type for e in events}
    if kinds & YOURS:
        return FREE_YOURS
    return FREE_AT_ONCE if kinds & AT_ONCE else ""


def decide(
    config: Config, facts: Facts, state: State, events: list[Event], now: datetime, record: Record
) -> Tick:
    """Whether the pending <events> (the orchestrator's own already removed) go out now. With my word among
    them (YOURS: a phone answer) they go as soon as the orchestrator's turn is over, as a prompt I typed
    would: no budget, lane or idle time holds them, only someone typing in its own window (typing_gate), whose
    prompt takes them through the prompt hook. So do they with one that is worth a turn at once (AT_ONCE)."""
    if not events:
        return Tick(reason=NOTHING_PENDING)
    free = free_of(events)
    if free:
        reason = turn_gate(facts, now, record) or typing_gate(facts)
        return Tick(reason=reason) if reason else Tick(deliver=events, free=free)
    spent = budget_gate(config, state, now)
    if spent:
        return Tick(reason=spent)
    reason = event_lanes.due(config.lanes, events, facts.client_idle_minutes, now) or orchestrator_gate(
        config, facts, now, record
    )
    return Tick(reason=reason) if reason else Tick(deliver=events)


@dataclass(frozen=True)
class Inputs:
    config: Config
    facts: Facts
    now: datetime
    record: Record = agent_state.record
    transports: Mapping[str, Transport] = field(default_factory=lambda: TRANSPORTS)


def dispatch(inputs: Inputs, dry_run: bool = False) -> str:
    """One dispatcher run: note waiting windows, drop the orchestrator's own events, and deliver
    the rest if the gates allow; returns what it did, for the log. The lock is not held while the
    transport runs, so ledger writes never wait for a delivery."""
    config, now = inputs.config, inputs.now
    if dry_run:
        with locked(config.state_dir) as directory:
            tick = plan(inputs, State.load(directory), directory)
        return (
            f"dry-run: would deliver:\n{event_summary.compose(tick.deliver, config.render)}"
            if tick.deliver
            else f"dry-run: {tick.reason}"
        )
    with locked(config.state_dir) as directory:
        state = State.load(directory)
        for event in waiting_windows(config, inputs.facts, state, now, inputs.record):
            write(directory, event)
        tick = plan(inputs, state, directory)
        if tick.reason == NOTHING_PENDING:
            state.last_error = None  # what failed to go out went another way (a check-in), or is gone
        state.last_tick = now.isoformat(timespec="seconds")
        reason = re.sub(r"\d+", "#", tick.reason)  # "busy (for 27s)" and "(for 37s)" are one reason
        repeated, state.last_reason = reason == state.last_reason, reason
        if tick.deliver:  # claimed: the prompt hook leaves them to this send (its paste fires that hook)
            claimed = [e.id for e in tick.deliver]
            state.in_flight = {"at": now.isoformat(timespec="seconds"), "events": claimed}
        state.save(directory)
    if not tick.deliver:
        return "" if repeated or tick.reason == NOTHING_PENDING else f"skip: {tick.reason}"
    error = inputs.transports[config.transport](config, event_summary.compose(tick.deliver, config.render))
    with locked(config.state_dir) as directory:
        state = State.load(directory)
        outcome = record_delivery(config, state, tick, now, error)
        state.in_flight = {}
        prune(directory, state, now)
        state.save(directory)
    return outcome


def plan(inputs: Inputs, state: State, directory: Path) -> Tick:
    """What to deliver: the pending events, minus those the orchestrator caused itself (marked
    delivered as its own), if the gates allow."""
    config = inputs.config
    others = deliverable(directory, state, config.orchestrator, inputs.now)
    return decide(config, inputs.facts, state, others, inputs.now, inputs.record)


def deliverable(directory: Path, state: State, orchestrator: str, now: datetime) -> list[Event]:
    """The pending events for the orchestrator: those it caused itself marked delivered as its own and left
    out, and so are those a send is delivering now."""
    queued = pending(directory, state)
    own = [e for e in queued if orchestrator and e.origin == orchestrator]
    state.mark(own, VIA_OWN, now)
    sending = state.sending(now)
    return [e for e in queued if e not in own and e.id not in sending]


def attach_to_prompt(state_dir: Path, orchestrator: str, render: Render, now: datetime, emit: Emit) -> int:
    """The orchestrator's prompt hook: the pending events given to <emit> as one summary, for the prompt it
    is about to take, then marked delivered by it (a crash between the two gives them again, never loses
    them); how many. LockBusy when the lock stays held past PROMPT_LOCK_SECONDS: they stay pending, for
    the dispatcher or the next prompt. The turn happens anyway, so no lane, gate or hourly budget applies, and
    it is not counted in one."""
    with locked(state_dir, PROMPT_LOCK_SECONDS) as directory:
        state = State.load(directory)
        events = deliverable(directory, state, orchestrator, now)
        if events:
            emit(event_summary.attached(events, render))
            state.mark(events, VIA_PROMPT, now)
            state.deliveries.append(
                {"at": now.isoformat(timespec="seconds"), "via": VIA_PROMPT, "events": [e.id for e in events]}
            )
        state.save(directory)
    return len(events)


def record_delivery(config: Config, state: State, tick: Tick, now: datetime, error: str | None) -> str:
    events = tick.deliver
    if error:
        state.last_error = {"at": now.isoformat(timespec="seconds"), "error": error}
        return f"delivery failed ({len(events)} event(s) stay pending; the watchdog reports it): {error}"
    state.mark(events, VIA_SEND, now)
    delivery: dict[str, Any] = {
        "at": now.isoformat(timespec="seconds"),
        "via": VIA_SEND,
        "events": [e.id for e in events],
    }
    if tick.free:
        delivery[tick.free] = True
    state.deliveries.append(delivery)
    state.last_error = None
    why = f" ({FREE[tick.free]})" if tick.free else ""
    return f"delivered {len(events)} event(s) to {config.orchestrator}{why}"


def cover(state_dir: Path, now: datetime) -> str:
    """A check-in went out: it reads the reports and what I said since its scan start, so the
    pending events need no delivery of their own, and a delivery of them that failed is no longer news."""
    with locked(state_dir) as directory:
        state = State.load(directory)
        queued = pending(directory, state)
        state.mark(queued, VIA_CHECKIN, now)
        state.last_error = None
        if queued:
            state.deliveries.append(
                {
                    "at": now.isoformat(timespec="seconds"),
                    "via": VIA_CHECKIN,
                    "events": [e.id for e in queued],
                }
            )
        state.save(directory)
    return f"{len(queued)} pending event(s) covered by the check-in"


def render_status(state_dir: Path, now: datetime) -> str:
    directory = events_dir(state_dir)
    state = State.load(directory)
    waiting = pending(directory, state)
    error = f"{state.last_error['at']}: {state.last_error['error']}" if state.last_error else "none"
    today = now.astimezone().date()
    with_prompts = state.deliveries_on(today, VIA_PROMPT)
    yours, at_once = (state.deliveries_on(today, free=mark) for mark in (FREE_YOURS, FREE_AT_ONCE))
    return "\n".join(
        [
            f"pending: {len(waiting)}" + (f" (oldest {waiting[0].at})" if waiting else ""),
            f"last dispatcher run: {state.last_tick or 'never'}",
            f"deliveries in the last hour: {len(state.counted_since(now))}",
            (
                f"deliveries today: {state.deliveries_on(today)} (and {with_prompts} with a prompt,"
                f" {yours} with a phone answer, {at_once} for the Mac's unlock)"
            ),
            f"last delivery error: {error}",
        ]
    )


def render_list(state_dir: Path, show_all: bool) -> str:
    directory = events_dir(state_dir)
    state = State.load(directory)
    rows = [
        f"{e.at} {e.type:<9} {e.window or e.origin or '-':<14} {e.item or e.ref or '-'}  {short(e.summary)}"
        + (f"  [{state.delivered[e.id]}]" if e.id in state.delivered else "  [pending]")
        for e in read_queue(directory)
        if show_all or e.id not in state.delivered
    ]
    return "\n".join(rows) or "(no events)"


PHONE_REFUSED = 3  # events.py phone-check: the message is not one the phone may send


def phone_check(text: str) -> int:
    """`events.py phone-check`: 0 for a message the phone may send (activity.phone_message_problem), else
    PHONE_REFUSED with why on stderr."""
    problem = activity.phone_message_problem(text)
    if problem:
        print(problem, file=sys.stderr)
        return PHONE_REFUSED
    return 0


def prompt_hook(state_dir: Path, env: Mapping[str, str], now: datetime) -> int:
    """`events.py prompt`: the pending events on stdout, for the orchestrator's prompt hook, whose payload is
    on stdin: they go with whatever the prompt is, but for bosun's update prompts, whose turn does only what
    they ask. Always 0, and nothing on stdout but the summary: a hook that fails or prints an error would
    stand in the orchestrator's prompt."""
    try:
        import update_agents  # noqa: PLC0415  (here: at the top it closes a loop, ledger -> events -> update_agents -> ledger)

        if update_agents.is_update_prompt(activity.unwrap(prompt_of(sys.stdin.read()))):
            return 0
        settings = Settings(env)

        def emit(text: str) -> None:
            sys.stdout.write(text + "\n")
            sys.stdout.flush()

        count = attach_to_prompt(state_dir, settings.text("ORCHESTRATOR"), settings.render(), now, emit)
        if count:
            print(f"attached {count} event(s) to the orchestrator's prompt", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001  (never fails the prompt: the events stay pending, the log has why)
        print(f"ERROR: events were not attached to the orchestrator's prompt: {exc}", file=sys.stderr)
    return 0


def prompt_of(payload: str) -> str:
    """The prompt in a UserPromptSubmit hook's JSON payload ("" when there is none)."""
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return ""
    return str(data.get("prompt") or "") if isinstance(data, dict) else ""


def current_time(env: Mapping[str, str]) -> datetime:
    """Now (UTC); BOSUN_EVENTS_NOW (epoch seconds) for tests."""
    override = env.get("BOSUN_EVENTS_NOW")
    return datetime.fromtimestamp(float(override), UTC) if override else datetime.now(UTC)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bosun events", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    dispatch_parser = sub.add_parser("dispatch")
    dispatch_parser.add_argument("--dry-run", action="store_true")
    sub.add_parser("covered")
    sub.add_parser("prompt")
    pasted_parser = sub.add_parser("pasted")
    pasted_parser.add_argument("window")
    phone_parser = sub.add_parser("phone")
    phone_parser.add_argument("window")
    sub.add_parser("phone-check")
    sub.add_parser("status")
    list_parser = sub.add_parser("list")
    list_parser.add_argument("--all", action="store_true")
    return parser


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "phone-check":
        return phone_check(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    now = current_time(os.environ)
    try:
        state_dir = Path(os.environ["BOSUN_STATE_DIR"])
        if args.command == "covered":
            print(cover(state_dir, now))
        elif args.command == "prompt":
            return prompt_hook(state_dir, os.environ, now)
        elif args.command == "pasted":
            note_pasted(state_dir, args.window, sys.stdin.read())
        elif args.command == "phone":
            # the real clock: BOSUN_EVENTS_NOW is the dispatcher's, and a back-dated entry would expire early
            note_phone(state_dir, args.window, sys.stdin.read(), datetime.now(UTC))
        elif args.command == "status":
            print(render_status(state_dir, now))
        elif args.command == "list":
            print(render_list(state_dir, args.all))
        else:
            inputs = Inputs(Config.from_env(os.environ), Facts.from_json(json.load(sys.stdin)), now)
            outcome = dispatch(inputs, args.dry_run)
            if outcome:
                print(outcome)
    except (EventsError, KeyError, json.JSONDecodeError) as exc:
        print(f"events: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
