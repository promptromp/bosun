"""The report `bosun phone report --json` prints for the phone relay (design: docs/design/phone-relay.md).

Pure: the Mac's facts in, the object the phone decodes out (phone/Tests/CodecTests/Fixtures/phone-report.json
is its sample). What is unknown is left out, never guessed, and the fields are only ever added to."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from agent_files import Ask
from phone_ids import DEPLOYMENT_MAX, ask_id, clean_deployment


CONTRACT = 1
STATUS_VERSION = 1
DOING_MAX = 60
HOLD_IDLE_SECONDS = 60  # an ask is sent once the Mac has been idle this long...
HOLD_WAIT_SECONDS = 120  # ...or the ask has waited this long

_WORKING = frozenset({"busy", "shell"})
_CATEGORIES = {"permission": "ASK_DECIDE_AUTH", "dialog": "ASK_AT_MAC"}


@dataclass(frozen=True)
class WindowFacts:
    """One window's facts; every datetime is tz-aware (a naive one is taken as UTC)."""

    name: str
    agent: str
    version: str | None
    pid: int
    session: str
    status: str  # idle | busy | shell | waiting
    status_since: datetime | None
    item_title: str | None  # the window's active item
    ask: Ask | None


@dataclass(frozen=True)
class PhoneFacts:
    """The Mac's facts; every datetime is tz-aware (a naive one is taken as UTC)."""

    deployment: str | None  # BOSUN_DEPLOYMENT
    mac_name: str | None  # BOSUN_MAC_NAME
    bosun_version: str
    running: bool
    since: datetime | None
    schedule: Mapping[str, Any] | None  # days, start, awakeUntil, startAtLogin, as the phone names them
    wake_needs_password: bool | None
    update_available: str | None  # the newer version when one is known to be available; None: none or unknown
    idle_seconds: float | None  # the Mac's input idle time, None when unknown
    now: datetime
    windows: tuple[WindowFacts, ...]
    watch: tuple[str, ...]


def _aware(moment: datetime) -> datetime:
    """Every datetime is meant to be tz-aware (they are compared); a naive one is taken as UTC."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _time(moment: datetime) -> str:
    return _aware(moment).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def _agents(windows: tuple[WindowFacts, ...]) -> list[dict[str, Any]]:
    """One entry per agent: the newest version it runs, its windows, and how many are below that."""
    out: list[dict[str, Any]] = []
    for agent in dict.fromkeys(w.agent for w in windows):
        own = [w for w in windows if w.agent == agent]
        versions = [w.version for w in own if w.version]
        entry: dict[str, Any] = {"agent": agent, "windows": len(own), "outdated": 0}
        if versions:
            newest = max(versions, key=_version_key)
            entry["version"] = newest
            entry["outdated"] = sum(1 for v in versions if _version_key(v) < _version_key(newest))
        out.append(entry)
    return out


def _activity(window: WindowFacts, now: datetime) -> dict[str, Any]:
    state = "working" if window.status in _WORKING else "waiting" if window.status == "waiting" else "idle"
    doing = window.ask.title if state == "waiting" and window.ask else window.item_title
    entry: dict[str, Any] = {"window": window.name, "state": state}
    if doing:
        entry["doing"] = doing[:DOING_MAX]
    entry["since"] = _time(window.status_since or now)
    return entry


def _status(facts: PhoneFacts) -> dict[str, Any]:
    status: dict[str, Any] = {"version": STATUS_VERSION}
    name = (facts.mac_name or "").strip()
    if name:
        status["name"] = name[:DEPLOYMENT_MAX]
    if facts.bosun_version:  # an unknown version is left out, never sent empty
        status["bosunVersion"] = facts.bosun_version
    status["running"] = facts.running
    if facts.since:
        status["since"] = _time(facts.since)
    if facts.schedule is not None:
        status["schedule"] = dict(facts.schedule)
    status["windows"] = [w.name for w in facts.windows]
    status["agents"] = _agents(facts.windows)
    status["activity"] = [_activity(w, facts.now) for w in facts.windows]
    if facts.update_available:  # the phone decodes a String (phone/Shared/Codec/Macs.swift)
        status["updateAvailable"] = facts.update_available
    if facts.wake_needs_password is not None:
        status["wakeNeedsPassword"] = facts.wake_needs_password
    return status


def _category(ask: Ask) -> str:
    if ask.kind == "question":
        return "ASK_CHOICE" if ask.recommended is not None else "ASK_CHOICE_NOREC"
    return _CATEGORIES.get(ask.kind, "ASK_AT_MAC")  # an unknown kind fails closed to a dialog


def _held(facts: PhoneFacts, since: datetime) -> bool:
    if facts.idle_seconds is None:
        return False
    waited = (_aware(facts.now) - _aware(since)).total_seconds()
    return facts.idle_seconds < HOLD_IDLE_SECONDS and waited < HOLD_WAIT_SECONDS


def _ask(facts: PhoneFacts, window: WindowFacts, ask: Ask) -> tuple[datetime, dict[str, Any]]:
    since = _aware(window.status_since or ask.started or facts.now)
    entry: dict[str, Any] = {
        "id": ask_id(ask.key, window.pid, window.session),
        "window": window.name,
        "kind": str(ask.kind),
        "title": ask.title,
        "body": ask.body,
        "options": list(ask.options),
    }
    if ask.yes is not None:
        entry["yes"] = ask.yes
    if ask.no is not None:
        entry["no"] = ask.no
    entry.update(
        recommended=ask.recommended,
        takesText=ask.takes_text,
        effect=ask.effect,
        category=_category(ask),
        variant="timeSensitive",
        since=_time(since),
        held=_held(facts, since),
    )
    return since, entry


def _asks(facts: PhoneFacts) -> list[dict[str, Any]]:
    found = [_ask(facts, w, w.ask) for w in facts.windows if w.ask is not None]
    # longest wait first, then by window: the same state is the same report, whatever the windows' order
    return [entry for _, entry in sorted(found, key=lambda pair: (pair[0], pair[1]["window"]))]


def report(facts: PhoneFacts) -> dict[str, Any]:
    ident = clean_deployment(facts.deployment or "")
    return {
        "contract": CONTRACT,
        "mac": {"id": ident, "name": ident, "status": _status(facts)},
        "asks": _asks(facts),
        "watch": list(facts.watch),
    }
