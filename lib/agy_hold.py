"""An agy command held for the phone, at the Mac (design: docs/design/prompt-answers.md, "The hold at the
Mac").

While bosun's PreToolUse hook holds a command for the phone (lib/agy_asks.py), agy 1.5.32 shows only
"Running command..." and nothing to answer. So the hold shows itself on its window's pane border, in bosun's
own tmux server: that the command waits for my phone, until when, the command, and how to answer it at the
Mac instead. `bosun phone at-mac <window>`, or the key bosun binds to it on its tmux server
(`set_window_hooks` in lib/common.sh), releases the hold: the hook then answers nothing, and agy shows its
own dialog at once, all its choices, as after a wait nobody answered. A release is a marker of its own
beside the request (`<call id>.mac`), never an answer file: it ends the wait and approves nothing, and it
names the call it releases, so a late one never releases the next command's hold.

The command is the model's text, so it reaches tmux only as a pane option's value (`@bosun-hold`), which
tmux does not expand again (`#(...)` runs nothing, `#{...}` stays text), with every `#` doubled, since tmux
does apply a style (`#[...]`) in it when it draws; the border's format is bosun's own and fixed. Every tmux
call here fails quietly: the hook's answer is its stdout, and a border it could not draw changes nothing of
it. agy ends a waiting hook at Esc with no `finally`, so the border is noted in the window's status file
(`held`, with what the window's options were before) and the next look that finds no hook waiting takes it
down (`stale`, through agy_state's `settle`).
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import prompt_bridge


HOLD_OPTION = "@bosun-hold"  # the pane option that holds the border's text, as data
BORDER_FORMAT = "#[reverse] #{" + HOLD_OPTION + "} #[default]"  # bosun's own, never built from the text
BORDER_OPTIONS = ("pane-border-status", "pane-border-format")  # the window's, put back afterwards
RELEASE_COMMAND = "phone at-mac"  # what the key runs, and how the hook knows the key is bosun's
PANE_ARGS = 2  # --pane <pane>
KEY_WORD = 3  # the key's word in a line of `tmux list-keys`
COMMAND_CHARS = 80  # what the border shows of the command
STALE_MS = int(prompt_bridge.FRESH_SECONDS * 1000)  # a hold this old with no live request is gone
TMUX_TIMEOUT_SECONDS = 3
CONTROL = re.compile(r"[\x00-\x1f\x7f]+")

Tmux = Callable[[str, Sequence[str]], str | None]  # (socket, arguments) -> stdout, None when tmux failed


def tmux(socket: str, args: Sequence[str]) -> str | None:
    try:
        done = subprocess.run(
            ["tmux", "-S", socket, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=TMUX_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


# ---- the release -------------------------------------------------------------------------------


def release_path(state: Path, window: str, key: str) -> Path:
    return prompt_bridge.path(state, window, key, prompt_bridge.RELEASED)


def released(state: Path, window: str, key: str) -> bool:
    """Whether the hold of call <key> in <window> was released at the Mac."""
    try:
        return release_path(state, window, key).exists()
    except ValueError:
        return False


def release(state: Path, window: str, key: str) -> bool:
    """The marker that ends the hold of call <key>, if a live hook holds it now (its request there, touched
    within FRESH_SECONDS); False when none does. It never touches the request or an answer."""
    try:
        request = prompt_bridge.path(state, window, key, "json")
        if time.time() - request.stat().st_mtime >= prompt_bridge.FRESH_SECONDS:
            return False  # a request agy's Esc left behind: no hook waits there
        prompt_bridge.write_new(release_path(state, window, key), {"key": key}, replace=True)
    except (OSError, ValueError):
        return False
    return True


def holding(status: Mapping[str, Any]) -> tuple[str, str] | None:
    """The window and call a status file says its hook holds (`deciding`), if it says so."""
    deciding = status.get("deciding")
    if not isinstance(deciding, Mapping):
        return None
    window, key = deciding.get("window"), deciding.get("key")
    return (window, key) if isinstance(window, str) and isinstance(key, str) and window and key else None


Statuses = Mapping[str, Mapping[str, Any]]  # the windows' status files by name (agy_state's)


def find_hold(statuses: Statuses, window: str | None, pane: str | None) -> tuple[str, str] | None:
    """The hold of the window named <window> (its status file's name, or the window its hook names), or of
    the one whose pane is <pane> (the key's way)."""
    for name, status in statuses.items():
        held = holding(status)
        if held is None:
            continue
        named = window is not None and window in (name, held[0])
        if named or (pane is not None and status.get("pane") == pane):
            return held
    return None


# ---- the border --------------------------------------------------------------------------------


def one_line(command: str) -> str:
    """<command> on one line, with no control characters, cut to COMMAND_CHARS."""
    flat = " ".join(CONTROL.sub(" ", command).split())
    return flat if len(flat) <= COMMAND_CHARS else flat[: COMMAND_CHARS - 1] + "…"


def border_text(command: str, until: str, answer_here: str) -> str:
    """What the border says while the hold lasts, every `#` doubled: tmux applies a style (`#[...]`) in an
    option's value when it draws the border, and draws `##` as `#`, so the command shows as written."""
    text = (
        f"bosun holds this command for your phone until {until}: {one_line(command)}"
        f"  ·  to answer here instead: {answer_here}"
    )
    return text.replace("#", "##")


def answer_here(socket: str, window: str, run: Tmux) -> str:
    """How to release the hold at the Mac: the key bosun bound, when its tmux server has it, else the
    command."""
    keys = run(socket, ["list-keys", "-T", "prefix"]) or ""
    bound = next((line.split() for line in keys.splitlines() if RELEASE_COMMAND in line), None)
    prefix = (run(socket, ["show-options", "-gv", "prefix"]) or "").strip()
    if bound and len(bound) > KEY_WORD and prefix:  # bind-key -T prefix <key> run-shell ...
        return f"{prefix} {bound[KEY_WORD]}"
    return f"bosun phone at-mac {window}"


def window_option(socket: str, pane: str, option: str, run: Tmux) -> str | None:
    """The window's own value of <option> (None: not set on the window, so it comes from the global one)."""
    if not (run(socket, ["show-options", "-w", "-t", pane, option]) or "").strip():
        return None
    return (run(socket, ["show-options", "-wv", "-t", pane, option]) or "").rstrip("\n")


def string_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def before_hold(earlier: Any, socket: str, pane: str, run: Tmux) -> dict[str, str | None]:
    """The window's border options as they were before any hold: an earlier hold's note when its border is
    still up (agy ended that hook before its `finally`, and no look took it down yet), else read now."""
    kept = earlier.get("before") if isinstance(earlier, Mapping) and earlier.get("pane") == pane else None
    if isinstance(kept, Mapping):
        return {option: string_or_none(kept.get(option)) for option in BORDER_OPTIONS}
    return {option: window_option(socket, pane, option, run) for option in BORDER_OPTIONS}


def show(
    status: Mapping[str, Any],
    window: str,
    command: str,
    seconds: float,
    run: Tmux = tmux,
    clock: Callable[[], float] = time.time,
) -> dict[str, Any] | None:
    """The hold on the border of the window's pane (where its status file says the launch put it), until
    <seconds> from now; what to note in the status file to take it down again, or None when there is no pane
    or tmux refused."""
    socket, pane = status.get("socket"), status.get("pane")
    if not isinstance(socket, str) or not isinstance(pane, str) or not socket or not pane:
        return None
    before = before_hold(status.get("held"), socket, pane, run)
    until = time.strftime("%H:%M", time.localtime(clock() + seconds))
    text = border_text(command, until, answer_here(socket, window, run))
    steps = (
        ["set-option", "-p", "-t", pane, HOLD_OPTION, text],
        ["set-option", "-w", "-t", pane, "pane-border-format", BORDER_FORMAT],
        ["set-option", "-w", "-t", pane, "pane-border-status", "top"],
    )
    held = {"socket": socket, "pane": pane, "since": int(clock() * 1000), "before": before}
    for step in steps:
        if run(socket, step) is None:
            take_down(held, run)
            return None
    return held


def take_down(held: Any, run: Tmux = tmux) -> None:
    """The border as it was before the hold: the window's own options put back, or unset."""
    if not isinstance(held, Mapping):
        return
    socket, pane, before = held.get("socket"), held.get("pane"), held.get("before")
    if not isinstance(socket, str) or not isinstance(pane, str) or not isinstance(before, Mapping):
        return
    for option in BORDER_OPTIONS:
        value = before.get(option)
        if isinstance(value, str):
            run(socket, ["set-option", "-w", "-t", pane, option, value])
        else:
            run(socket, ["set-option", "-wu", "-t", pane, option])
    run(socket, ["set-option", "-pu", "-t", pane, HOLD_OPTION])


def stale(held: Any, hook_waits: bool, now_ms: int) -> bool:
    """Whether a border the status file notes is one no hook holds any more (agy ended it at Esc, before its
    `finally`): no live request, and noted long enough ago that the hook has written its request."""
    if not isinstance(held, Mapping) or hook_waits:
        return False
    since = held.get("since")
    return not isinstance(since, int) or now_ms - since > STALE_MS


# ---- the command ---------------------------------------------------------------------------------


def release_command(state: Path, statuses: Statuses, args: Sequence[str]) -> int:
    """`bosun phone at-mac` (`<window>` or `--pane <pane>`, through agy_state's `hold-release`): 0 released
    (agy's own dialog asks at once), 3 when nothing is held there, 2 for anything else."""
    if len(args) == 1 and not args[0].startswith("-"):
        window, pane = args[0], None
    elif len(args) == PANE_ARGS and args[0] == "--pane":
        window, pane = None, args[1]
    else:
        print("at-mac takes a window, or --pane and a pane id", file=sys.stderr)
        return 2
    found = find_hold(statuses, window, pane)
    if found is None or not release(state, *found):
        print(f"{window or pane}: no command waits for the phone there", file=sys.stderr)
        return 3
    print(f"{found[0]}: released; agy asks about the command in its window now")
    return 0
