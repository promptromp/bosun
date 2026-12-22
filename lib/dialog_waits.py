"""A permission dialog left open in a repo window, read from its screen: what it asks about, since when, and
what the watchdog's `waiting` check says of it (lib/watchdog.py; guide: docs/watchdog.md).

The screen is read by each agent's own reader (`Screen.permission`, lib/agent_files.py), so it needs no
record: of the agents started outside bosun, agy has none (agent_files.STARTED_OUTSIDE), and Codex's says
busy through a dialog. A recorded wait says since when it is; without one the wait is timed here, from the
first run that saw the dialog, for as long as the same dialog stays on the screen.

Pure, but for `capture`."""

from __future__ import annotations

import subprocess
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

import agent_state
from event_model import short
from redact import redact


DIALOG_MINUTES = 15  # a dialog open this long alerts, or BOSUN_ALERT_WAITING_MINUTES when that is shorter
ASKS_CHARS = 200  # what an alert shows of a command
CAPTURE_TIMEOUT_SECONDS = 5


@dataclass(frozen=True)
class Episode:
    """One dialog in the window of an agent whose record does not tell of it: which agent, what it asks about,
    and since when (epoch ms, as a record's statusUpdatedAt)."""

    pid: int
    asks: str
    since: int

    @classmethod
    def of(cls, data: Mapping[str, Any] | None) -> Episode | None:
        """The episode as the watchdog's state keeps it; None for none, or one it cannot read."""
        try:
            return cls(int(data["pid"]), str(data["asks"]), int(data["since"])) if data else None
        except (KeyError, TypeError, ValueError):
            return None

    def data(self) -> dict[str, Any]:
        return asdict(self)


def capture(socket: str, pane: str) -> str | None:
    """The screen of tmux pane <pane> on the server <socket> (BOSUN_TMUX_SOCKET; "": tmux's own), with its
    escape sequences; None if it could not be read."""
    server = ["-L", socket] if socket else []
    try:
        result = subprocess.run(
            ["tmux", "-u", *server, "capture-pane", "-e", "-p", "-t", pane],
            check=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=CAPTURE_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def asks_about(screen: str) -> str | None:
    """What the permission dialog open on <screen> asks about, whichever agent's it is, without its secrets
    and cut to a line; None when there is none."""
    readers = (agent.PROFILE.screen.permission for agent in agent_state.AGENTS.values())
    asks = next((asks for read in readers if (asks := read(screen)) is not None), None)
    return short(redact(asks), ASKS_CHARS) if asks is not None else None


def same(one: str, other: str) -> bool:
    """Whether two readings are of one dialog: the same but for spaces (a window made narrower wraps the
    command elsewhere) and for where the agent cut it (a lower one hides more of its lines)."""
    one, other = ("".join(text.split()).removesuffix("...") for text in (one, other))
    return one.startswith(other) or other.startswith(one)


def episode(prior: Episode | None, pid: int, screen: str | None, now_ms: int) -> Episode | None:
    """The dialog open in the window of agent <pid> after a look at its <screen>: the <prior> one while the
    same dialog stays (its text as first read), a new one from now, or None. A screen that could not be read
    (None) says nothing, so what was there stays."""
    held = prior if prior is not None and prior.pid == pid else None
    if screen is None:
        return held
    asks = asks_about(screen)
    if asks is None:
        return None
    return held if held is not None and same(held.asks, asks) else Episode(pid, asks, now_ms)


def threshold(waiting_minutes: float) -> float:
    """After how many minutes an open dialog alerts, with BOSUN_ALERT_WAITING_MINUTES at <waiting_minutes>."""
    return min(DIALOG_MINUTES, waiting_minutes)


def line(asks: str, minutes: int, attach: str, refresh: str | None) -> str:
    """What the alert and the orchestrator's event both say of the dialog, after "<window> is". <attach>: the
    command that opens the window; <refresh>: the one that starts it again under bosun, for an agent bosun did
    not start (None: it did)."""
    said = f"waiting at a permission dialog for {minutes} min: {asks} (answer it there: {attach})"
    if refresh is None:
        return f"{said}."
    return (
        f"{said}. Its agent was started outside bosun: quit it there, then {refresh} puts the window back "
        "under bosun."
    )
