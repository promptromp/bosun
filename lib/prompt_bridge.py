"""The decision bridge's files, whichever agent (design: docs/design/prompt-answers.md).

An agent's own hook that can answer its prompt (Claude Code's PermissionRequest: lib/claude_bridge.py) leaves
a request here while the prompt waits, and waits for an answer that `bosun phone answer` hands it. Neither
side types a key or reads a screen. The files, in $BOSUN_STATE_DIR/decide/<window>/:

- `<key>.json`: the request, while a hook waits: the session and the tool, and for agy the command. Its
  modification time is the hook's heartbeat, touched every few seconds; a request older than FRESH_SECONDS is
  no live hook's.
- `<key>.answer`: the answer, written once (`hand`), never over another.
- `<key>.taken`: the answer once the hook took it. The hook takes it by renaming `.answer` to `.taken`, and
  `withdraw` takes it back by renaming it away, so exactly one of them has it: an answer `phone answer`
  gave up on is never taken after.

`wait` is the hook's loop, pure over `HookPorts`: it gives up, deciding nothing, when the agent says the call
no longer waits (a terminal answer wins), or at its deadline, short of the hook's own timeout. The hook
removes its files when it ends (`clear`).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol

from agent_files import Decider, Decision


BRIDGE_DIR = "decide"
RECEIPT_SECONDS = 3600  # a receipt no phone answer read is pruned after this
FRESH_SECONDS = 15.0  # a request touched longer ago than this is no live hook's
HEARTBEAT_SECONDS = 5.0  # how often a waiting hook touches its request
POLL_SECONDS = 1.0  # how often a waiting hook looks for an answer, or for its call to have ended
KEY = re.compile(r"^[A-Za-z0-9_-]{1,128}$")  # a call id, as an agent names it: a file name, never a path
CHOICES = ("yes", "no", "option")
# A hold released at the Mac (lib/agy_hold.py): a marker of its own, never an answer, so it approves nothing.
RELEASED = "mac"


def window_dir(state: Path, window: str) -> Path:
    """The window's folder: its name with anything but letters, digits, `.`, `_` and `-` as `_`."""
    return state / BRIDGE_DIR / (re.sub(r"[^A-Za-z0-9._-]", "_", window) or "_")


def watched(state: Path) -> tuple[Path, ...]:
    """The folders a hook's request lands in: the bridge's own (a window's first) and each window's, those
    there now (the relay watches a folder's own entries and arms the list again each time), sorted."""
    root = state / BRIDGE_DIR
    try:
        windows = sorted(entry for entry in root.iterdir() if entry.is_dir())
    except OSError:
        windows = []
    return (root, *windows)


def path(state: Path, window: str, key: str, suffix: str) -> Path:
    if not KEY.match(key):
        raise ValueError(f"not a call id: {key!r}")
    return window_dir(state, window) / f"{key}.{suffix}"


def write_new(target: Path, data: dict[str, Any], replace: bool) -> None:
    """<data> as JSON at <target>, whole or not at all: a temporary file renamed into place (<replace>), or
    linked there, which fails when <target> exists (FileExistsError)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=".bridge-")
    try:
        with os.fdopen(handle, "w") as out:
            json.dump(data, out)
            out.flush()
            os.fsync(out.fileno())
        if replace:
            os.replace(temporary, target)
        else:
            os.link(temporary, target)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)


def read_json(file: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(file.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# ---- the hook's side -------------------------------------------------------------------------------


def request(
    state: Path, window: str, key: str, session: str, tool: str, detail: Mapping[str, Any] | None = None
) -> None:
    """The hook's request: it waits at <key> of <session> (any answer left from before is dropped, and
    receipts no phone answer read within RECEIPT_SECONDS). <detail>: what an agent whose ask is read from the
    request itself keeps there (agy's command, lib/agy_asks.py)."""
    clear(state, window, key)
    prune(state, window)
    data = {**(detail or {}), "key": key, "session": session, "tool": tool}
    write_new(path(state, window, key, "json"), data, replace=True)


def touch(state: Path, window: str, key: str) -> None:
    with contextlib.suppress(OSError):
        os.utime(path(state, window, key, "json"))


def clear(state: Path, window: str, key: str) -> None:
    """The hook's files, gone: it no longer waits. A taken answer's receipt (`.taken`) stays, for `bosun phone
    answer` to read (`taken`, `withdraw`) after the hook printed and left: without it, an answer the hook took
    would read as withdrawn."""
    for suffix in ("json", "answer", RELEASED):
        with contextlib.suppress(OSError):
            path(state, window, key, suffix).unlink()


def prune(state: Path, window: str, clock: Callable[[], float] = time.time) -> None:
    """Receipts, requests and releases untouched for RECEIPT_SECONDS: a phone answer that stopped before it
    read its own, and a hook killed before its `finally` (agy ends a waiting hook at Esc and at its timeout).
    A live hook touches its request every HEARTBEAT_SECONDS."""
    with contextlib.suppress(OSError):
        folder = window_dir(state, window)
        for left in [*folder.glob("*.taken"), *folder.glob("*.json"), *folder.glob(f"*.{RELEASED}")]:
            with contextlib.suppress(OSError):
                if clock() - left.stat().st_mtime > RECEIPT_SECONDS:
                    left.unlink()


def decision_of(data: dict[str, Any] | None, key: str, session: str) -> Decision | None:
    """The answer in <data>, if it is for <key> of <session> and well formed."""
    if data is None or data.get("key") != key or data.get("session") != session:
        return None
    choice, position = data.get("choice"), data.get("position")
    if choice not in CHOICES:
        return None
    if choice == "option":
        return Decision(choice, position) if isinstance(position, int) and position >= 1 else None
    return Decision(str(choice))


def claim(state: Path, window: str, key: str, session: str) -> Decision | None:
    """The answer, taken (renamed to `.taken`), if there is one for this call; None otherwise. One that is
    not for it is taken all the same, and decides nothing."""
    answer, taken = path(state, window, key, "answer"), path(state, window, key, "taken")
    try:
        os.rename(answer, taken)
    except FileNotFoundError:
        return None
    return decision_of(read_json(taken), key, session)


class HookPorts(Protocol):
    def now(self) -> float: ...  # seconds, monotonic
    def sleep(self, seconds: float) -> None: ...
    def ended(self) -> bool: ...  # the call no longer waits at its prompt (answered, gone, the turn over)
    def claim(self) -> Decision | None: ...
    def touch(self) -> None: ...


def wait(ports: HookPorts, deadline_seconds: float) -> Decision | None:
    """The answer the hook prints, or None to decide nothing: its call ended first, or the deadline passed."""
    start = last_touch = ports.now()
    while True:
        if ports.ended():
            return None
        decision = ports.claim()
        if decision is not None:
            return decision
        now = ports.now()
        if now - start >= deadline_seconds:
            return None
        if now - last_touch >= HEARTBEAT_SECONDS:
            ports.touch()
            last_touch = now
        ports.sleep(POLL_SECONDS)


# ---- `bosun phone answer`'s side (an agent's Decider) ----------------------------------------------


def waiting(state: Path, window: str, key: str, session: str, clock: Callable[[], float] = time.time) -> bool:
    """Whether a live hook waits at <key> of <session>: its request there, touched within FRESH_SECONDS."""
    try:
        file = path(state, window, key, "json")
        age = clock() - file.stat().st_mtime
    except (OSError, ValueError):
        return False
    data = read_json(file)
    return age < FRESH_SECONDS and data is not None and data.get("session") == session


def hand(state: Path, window: str, key: str, session: str, decision: Decision) -> None:
    """The answer, for the hook to take; never over one already there (FileExistsError)."""
    data = {"key": key, "session": session, "choice": decision.choice, "position": decision.position}
    write_new(path(state, window, key, "answer"), data, replace=False)


def taken(state: Path, window: str, key: str, session: str) -> bool:
    """Whether the hook took the answer for <key> of <session>; its receipt is read once, and removed."""
    receipt = path(state, window, key, "taken")
    if decision_of(read_json(receipt), key, session) is None:
        return False
    with contextlib.suppress(OSError):
        receipt.unlink()
    return True


def withdraw(state: Path, window: str, key: str, session: str) -> bool:
    """The answer taken back: True when it was (the hook never takes it now), False when the hook had it."""
    answer = path(state, window, key, "answer")
    gone = answer.with_suffix(".withdrawn")
    try:
        os.rename(answer, gone)
    except FileNotFoundError:
        return not taken(state, window, key, session)
    with contextlib.suppress(OSError):
        gone.unlink()
    return True


# What an agent whose hook uses these files puts in its AskReader (`decide`).
DECIDER = Decider(waiting=waiting, hand=hand, taken=taken, withdraw=withdraw)
