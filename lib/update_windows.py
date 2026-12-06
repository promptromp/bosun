"""Bringing the windows along, for real (docs/design/update.md, "Bringing the agents along"): the
decisions of lib/update_agents.py carried out by bosun's own commands, and the update's wait. The notes
the windows answer with are lib/update_notes.py's files.

- Commands are the turn's Actions: `bosun send` and `bosun refresh --update-restart` of the new
  version, each in a session of its own, so a Ctrl-C at the terminal never stops one half way (a
  restart that stopped an agent and never started it again), and the facts a turn asks for, from one
  listing of the session's windows (`bosun sessions --json`) and the Stop hook's signals.
- turn() is one turn under update.lock; bring_along() is the update's own wait, a turn every
  POLL_SECONDS (poll_seconds(): BOSUN_UPDATE_POLL_SECONDS, for tests, sets another). Each turn brings
  along every window that is ready, whatever the others do. The wait ends once every window still
  waited for waits for me (a permission prompt, a question), at Ctrl-C (noted, never raised
  mid-restart), or after WAIT_LIMIT_SECONDS (wait_limit_seconds(): BOSUN_UPDATE_WAIT_LIMIT_SECONDS, for
  tests), so that a window busy for long never holds the update and nobody has to press Ctrl-C (an
  update the menu bar app started has no terminal for it). It leaves those windows to the check-in loop
  (`bosun update advance`, each tick: a busy one is restarted at its first tick idle), recording that
  it handed them over (`handed_over`), and says each one and why it was left, in the update's day log
  too (update-YYYY-MM-DD.log in BOSUN_LOG_DIR).
- The windows the last update still waited for when this one started (its record, kept in `carried`)
  are taken over (update_agents.take_over): brought along with this update's own.
"""

from __future__ import annotations

import contextlib
import fnmatch
import os
import signal
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import install_paths
import update_agents
import update_facts
import update_notes
import update_plan
import update_state
import wait_knobs
from update_agents import STATUS, Started
from update_plan import Plan
from update_state import UpdateState


POLL_SECONDS = 5
MINUTE = 60
WAIT_LIMIT_SECONDS = 10 * MINUTE  # the update's own wait at most; the check-in loop brings along the rest
CTRL_C_POLL_SECONDS = 0.2
LEFT_RUNNING_STATUS = 3  # bosun refresh --update-restart's status when it left the agent running
NEXT_CONVERSATION_STATUS = 4  # ... and when it started the window's next conversation
LAUNCH_FAILED_STATUS = 5  # ... and when the window's launch failed (its reason the last line on stderr)
# What the check-in loop, or `bosun update advance` by hand, does once I answer a window waiting for me.
ONCE_ANSWERED = {
    update_agents.Owed.RESTART: "{who} restarts it for the update",
    update_agents.Owed.REREAD: "{who} asks it to re-read its prompts for the update",
    update_agents.Owed.ANSWER: "it carries on with the update ({who} takes its answer)",
}
WAITS_FOR_YOU = "{window} waits for your answer at its prompt; once you answer, {then}"


# ---- the turn's actions ------------------------------------------------------------------------


class Commands:
    """update_agents.Actions as bosun commands of the version in <root>, saying (<say>) why one failed,
    once per window and reason. The windows are listed once, at the first question about them."""

    def __init__(self, root: Path, state_dir: Path, say: Callable[[str], None]) -> None:
        self.root = root
        self.state_dir = state_dir
        self.say = say
        self.notes = update_notes.Files(state_dir)
        self.said: dict[str, str] = {}
        self.listed: list[dict[str, Any]] | None = None
        self.not_started: dict[str, str] = {}

    def _windows(self) -> list[dict[str, Any]]:
        if self.listed is None:
            self.listed = update_facts.open_windows(self.root)
        return self.listed

    def statuses(self) -> dict[str, str]:
        return {str(w.get("name")): update_facts.status_of(w) for w in self._windows()}

    def on_another_conversation(self, window: str) -> bool:
        return any(
            w.get("name") == window and update_facts.on_another_conversation(w) for w in self._windows()
        )

    def left_running(self, window: str) -> str:
        return update_facts.left_running(self.state_dir, window)

    def _failed(self, window: str, what: str, stderr: str) -> None:
        why = f"{what}: {(stderr.strip().splitlines() or ['it failed'])[-1]}"
        if self.said.get(window) != why:
            self.said[window] = why
            self.say(f"  {window}: {why}")

    def send(self, window: str, text: str) -> bool:
        done = update_facts.bosun(self.root, "send", "--no-item", window, "-", stdin=text, detached=True)
        if done.returncode != 0:
            self._failed(window, "not sent yet", done.stderr)
        return done.returncode == 0

    def restart(self, window: str, prompt: str) -> Started:
        folder = self.state_dir / update_state.UPDATE_DIR
        folder.mkdir(parents=True, exist_ok=True)
        fd, path = tempfile.mkstemp(dir=folder, prefix="prompt.")  # named for no window: any name restarts
        with os.fdopen(fd, "w") as out:
            out.write(prompt)
        try:
            done = update_facts.bosun(self.root, "refresh", "--update-restart", path, window, detached=True)
        finally:
            Path(path).unlink(missing_ok=True)
        if done.returncode == 0:
            return Started.YES
        if done.returncode == LEFT_RUNNING_STATUS:
            return Started.LEFT_RUNNING
        if done.returncode == NEXT_CONVERSATION_STATUS:
            return Started.NEXT_CONVERSATION
        if done.returncode == LAUNCH_FAILED_STATUS:
            self.not_started[window] = _last_line(done.stderr)
            return Started.DID_NOT_START
        self._failed(window, "not restarted yet", done.stderr)
        return Started.FAILED

    def relaunch(self, window: str, prompt: str) -> Started:
        return self.restart(window, prompt)  # refresh --update-restart starts an agent that exited

    def why_not_started(self, window: str) -> str:
        return self.not_started.get(window, "")


def _last_line(text: str) -> str:
    return (text.strip().splitlines() or [""])[-1].strip()


def _news(before: UpdateState, after: UpdateState, state_dir: Path) -> list[str]:
    """A line for each thing done to a window between the two records."""
    lines = []
    for window, entry in after.windows.items():
        for what in entry[2 + len(before.windows.get(window, ())[2:]) :]:
            said = (
                update_notes.read_note(state_dir, window, STATUS) if what == update_agents.ANSWERED else None
            )
            lines.append(f"  {window}: {what}" + (f": {said.splitlines()[0]}" if said else ""))
    return lines


def turn(
    state_dir: Path, say: Callable[[str], None], give_way: Callable[[], bool] = lambda: False
) -> dict[str, str]:
    """One turn at the windows the update in <state_dir> still waits for, by bosun's own commands (the
    caller holds update.lock), each thing done said, giving way between windows when <give_way> says
    so (update_agents.advance); the windows still waited for, each with its status as the turn listed
    it ("" when the listing did not name it)."""
    before = update_state.read(state_dir)
    if before is None:
        return {}
    commands = Commands(Path(before.to_root), state_dir, say)
    waiting = update_agents.advance(state_dir, commands.statuses, commands, give_way)
    after = update_state.read(state_dir)
    for line in _news(before, after, state_dir) if after else []:
        say(line)
    listed = commands.statuses() if waiting else {}
    return {window: listed.get(window, "") for window in waiting}


# ---- the update's wait -------------------------------------------------------------------------


class _CtrlC:
    """Ctrl-C while the update waits on the windows: noted, never raised, so it never cuts a restart
    short; the wait ends at once, and no turn follows."""

    def __init__(self) -> None:
        self.asked = False

    def _on_signal(self, *_: object) -> None:
        self.asked = True

    @contextlib.contextmanager
    def noted(self) -> Iterator[None]:
        before = signal.signal(signal.SIGINT, self._on_signal)
        try:
            yield
        finally:
            signal.signal(signal.SIGINT, before)

    def wait(self, seconds: float) -> None:
        """<seconds>, or less if Ctrl-C comes; at least one step of CTRL_C_POLL_SECONDS, so that a wait
        shorter than half a step (a test's knob) is never no wait at all."""
        for _ in range(max(1, round(seconds / CTRL_C_POLL_SECONDS))):
            if self.asked:
                return
            time.sleep(CTRL_C_POLL_SECONDS)


def _reread_files(plan: Plan, root: Path) -> tuple[str, ...]:
    """The changed files the orchestrator re-reads, through the install link: by the same patterns as
    the plan's treatment (update_facts.knowledge_on, as plan_for reads it)."""
    install = install_paths.install_path(root)
    patterns = update_plan.reread_patterns(update_facts.knowledge_on(root))
    return tuple(
        str(install / path)
        for path in plan.prompts
        if any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)
    )


def who_finishes(root: Path, windows: Sequence[str]) -> str:
    """Who brings along <windows> once the update no longer waits: the check-in loop, if its window
    is open in the session, else `bosun update advance` run by hand."""
    named = ", ".join(windows)
    if update_facts.loop_runs(root):
        return (
            f"the check-in loop brings along {named}, each once its turn is over (bosun update advance "
            "takes a turn by hand)"
        )
    return f"no check-in loop runs here: bosun update advance, run by hand, takes a turn at {named}"


def waits_for_you(root: Path, state: UpdateState, windows: Sequence[str]) -> list[str]:
    """A line for each of <windows>, which wait for me at a prompt: what happens once I answer, and who
    does it (the check-in loop, or `bosun update advance` by hand: who_finishes)."""
    who = "the check-in loop" if update_facts.loop_runs(root) else "bosun update advance, run by hand,"
    return [
        WAITS_FOR_YOU.format(
            window=window, then=ONCE_ANSWERED[update_agents.owed(state, window)].format(who=who)
        )
        for window in windows
    ]


def poll_seconds() -> float:
    """How long the update's wait waits between turns: POLL_SECONDS, or BOSUN_UPDATE_POLL_SECONDS (the
    variable is for tests; lib/wait_knobs.py says what a bad value does)."""
    return wait_knobs.seconds("BOSUN_UPDATE_POLL_SECONDS", POLL_SECONDS)


def wait_limit_seconds() -> float:
    """How long the update's own wait lasts at most: WAIT_LIMIT_SECONDS, or BOSUN_UPDATE_WAIT_LIMIT_SECONDS
    (the variable is for tests; lib/wait_knobs.py says what a bad value does)."""
    return wait_knobs.seconds("BOSUN_UPDATE_WAIT_LIMIT_SECONDS", WAIT_LIMIT_SECONDS)


class Why(StrEnum):
    """Why the update's own wait ended with windows still waited for."""

    FOR_YOU = "for-you"  # every one waits for me at a prompt
    CTRL_C = "ctrl-c"
    LIMIT = "limit"  # wait_limit_seconds() passed


@dataclass(frozen=True)
class Ended:
    """How the update's own wait ended: the windows still waited for (none: all brought along), each with
    its status at the last turn, and why it ended with them."""

    statuses: dict[str, str]
    why: Why | None = None


def _waited(state_dir: Path, waiting: list[str], say: Callable[[str], None]) -> Ended:
    """Turns every poll_seconds() until no window is waited for, every one still waited for waits for me
    (update_agents.only_waiting_for_me), Ctrl-C comes or wait_limit_seconds() passed since the wait
    began, saying which windows it waits for whenever that changes."""
    ctrl_c, said, interval = _CtrlC(), list[str](), poll_seconds()
    deadline = time.monotonic() + wait_limit_seconds()
    statuses = dict.fromkeys(waiting, "")
    with ctrl_c.noted():
        while statuses:
            if ctrl_c.asked:
                return Ended(statuses, Why.CTRL_C)
            statuses = turn(state_dir, say)
            if update_agents.only_waiting_for_me(statuses):
                return Ended(statuses, Why.FOR_YOU)
            if statuses and time.monotonic() >= deadline:
                return Ended(statuses, Why.LIMIT)
            if statuses and list(statuses) != said:
                said = list(statuses)
                say(f"Waiting for {', '.join(said)} (Ctrl-C stops waiting)...")
            if statuses:
                ctrl_c.wait(interval)
    return Ended(statuses)


def _span(seconds: float) -> str:
    """<seconds> as the hand-over says it: whole minutes once a minute or more, else seconds."""
    return f"{round(seconds / MINUTE)} min" if seconds >= MINUTE else f"{seconds:g} s"


def stopped_lines(root: Path, state: UpdateState, ended: Ended) -> list[str]:
    """What the update says when its wait ended with windows still waited for: why, who brings them along,
    and for the time limit each window it left and its status (a window waiting for me as waits_for_you
    says it)."""
    waiting = list(ended.statuses)
    if ended.why == Why.FOR_YOU:
        lines = ["Stopped waiting: every window still waited for waits for your answer."]
        return lines + [f"  {line}" for line in waits_for_you(root, state, waiting)]
    if ended.why != Why.LIMIT:
        return [f"Stopped waiting: {who_finishes(root, waiting)}."]
    lines = [f"Stopped waiting after {_span(wait_limit_seconds())}: {who_finishes(root, waiting)}."]
    for_you = [w for w, status in ended.statuses.items() if status == update_agents.WAITING]
    busy = [
        f"  left {w}: still {status or 'not listed'}"
        for w, status in ended.statuses.items()
        if w not in for_you
    ]
    return lines + busy + [f"  {line}" for line in waits_for_you(root, state, for_you)]


def log_lines(lines: Sequence[str], now: datetime | None = None) -> None:
    """<lines> in the update's day log (BOSUN_LOG_DIR/update-YYYY-MM-DD.log), when there is a log folder: a
    log is a help, so no failure of it stops the update."""
    log_dir = os.environ.get("BOSUN_LOG_DIR")
    if not log_dir:
        return
    now = now or datetime.now()
    text = "".join(f"{now:%Y-%m-%d %H:%M:%S} [update] {line.strip()}\n" for line in lines)
    with contextlib.suppress(OSError):
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        with (Path(log_dir) / f"update-{now:%Y-%m-%d}.log").open("a") as handle:
            handle.write(text)


def _handed_over(state_dir: Path, root: Path, ended: Ended, say: Callable[[str], None]) -> UpdateState | None:
    """The wait ended with windows still waited for: handed over to the check-in loop (recorded, so the
    status no longer calls the update running), and said (stopped_lines), in the day log too."""
    state = update_state.read(state_dir)
    if state is None:
        return None
    state = update_state.handed(state)
    update_state.write(state_dir, state)
    lines = stopped_lines(root, state, ended)
    for line in lines:
        say(line)
    log_lines(lines)
    return state


def carried_record(state_dir: Path, state: UpdateState) -> UpdateState | None:
    """The last update's record <state>'s update took over (`carried`), its windows that answered since
    (a status note) settled; None without one."""
    last = update_state.from_object(state.carried) if state.carried else None
    return update_agents.settled(last, update_notes.Files(state_dir)) if last is not None else None


def bring_along(
    state: UpdateState,
    plan: Plan,
    say: Callable[[str], None] = print,
    then: Callable[[UpdateState, UpdateState], None] | None = None,
) -> UpdateState:
    """After the release: `agents` recorded with each window the plan gives something to do pending
    (with the kind the plan lists for it), and those the last update still waited for taken over
    (update_agents.take_over, from <state>'s `carried`; notes an earlier update left cleared first, but
    what those windows gave it), then a turn every POLL_SECONDS until each answered (`done`). Once only
    windows waiting for me are left, at Ctrl-C or after wait_limit_seconds(), the wait ends and leaves
    the windows still waited for, at `agents`, to the check-in loop or `bosun update advance`
    (_handed_over). <then>, given the
    record about to be written at `agents` and the last update's (settled), runs first, when there is a
    last one, while the notes its windows answered with are still there (lib/update.py finishes it there;
    cut short, the record still at `released`, it runs again)."""
    state_dir = update_facts.folders().state_dir
    root = Path(state.to_root)
    last = carried_record(state_dir, state)
    windows, reread, kept = update_agents.take_over(
        update_agents.to_bring_along(plan.windows, dict(plan.kinds)),
        dict(plan.windows),
        _reread_files(plan, root),
        last,
        dict(plan.refused),
    )
    # taken over: each of the last one's windows this update brings along, the ones it restarts afresh too
    taken = tuple(window for window in (last.pending if last else ()) if window in windows)
    state = update_state.advanced(
        state, "agents", pending=tuple(windows), windows=windows, reread=reread, taken_over=taken
    )
    if then is not None and last is not None:
        then(state, last)  # before the notes go: the last update's answers are in them
    update_notes.clear_notes(state_dir, keep=kept)
    update_state.write(state_dir, state)
    ended = _waited(state_dir, list(state.pending), say)
    if ended.statuses:
        return _handed_over(state_dir, root, ended, say) or state
    state = update_state.read(state_dir) or state
    if state.step != "done":
        state = update_state.advanced(state, "done", pending=())
        update_state.write(state_dir, state)
    return state
