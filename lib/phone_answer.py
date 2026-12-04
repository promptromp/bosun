"""`bosun phone answer`: the phone's answer to a window's prompt, typed only while the window still waits at
that prompt (design: docs/design/phone-relay.md). Pure over `Ports`; lib/phone_live.py has the live ones.

`answer` takes the Mac-wide lock (exit 1 when it is not had in 10 s), finds the waiting window whose ask id,
rebuilt as the report builds it, is the one asked for (exit 3 when none is), and `plan`s the keys:

- a question's `--choice` is exactly one of its labels, a permission's its yes or no label;
- `--text` needs an ask that takes text. On a permission whose agent's keys say `text_as_prompt` (Claude
  Code: the dialog has no row to tell the agent), the keys refuse the call and the text then goes as a new
  prompt of its own, once the window takes input again (at most 5 s); an agent with `text_submit` keys types
  the text into the dialog instead, and one with neither refuses `--text`;
- a dialog, a label not among the ask's, text where it takes none, text `bosun send` refuses from the relay
  (lib/activity.py's phone_message_problem: empty, over 2,000 characters, starting with /, ! or #), an agent
  without keys: exit 4.

Just before the first key `run` reads the ask again and compares its id (key, pid, session), kind and
options, then notes any text as bosun's paste, so it never reads as my words whatever becomes of it; before
every key it checks the screen still shows the ask. A failure, or any unexpected error after the lock, is
exit 3, with `partial` once a key was pressed. After the last key it waits, at most 5 s, for the window to
stop waiting at the ask; when it does not, the answer still counts (exit 0, `confirmed` false), the keys
having been typed. `confirmed` means the window stopped waiting within 5 s, or for a text answer that the
prompt was sent. Nothing is ever retried.

The whole answer stays within TOTAL_SECONDS (50 s), under the relay's 60 s kill: the lock waits at most 10 s,
each wait 5 s, and the text's `bosun send` at most 30 s and never past the 50.
"""

from __future__ import annotations

import sys
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Protocol


sys.path.insert(0, str(Path(__file__).resolve().parent))
from activity import phone_message_problem
from agent_files import AnswerKeys, Ask, AskReader


OK = 0
NOT_LOCKED = 1
GONE = 3
REFUSED = 4
LOCK_SECONDS = 10.0
SETTLE = timedelta(seconds=5)  # how long the window gets to take the answer, or to take input again
POLL_SECONDS = 0.2
# The whole answer's budget, under the relay's 60 s kill (RelayEngine.answerTimeout): the lock (10 s), the
# reads, the waits (5 s each) and the text's send (lib/phone_live.py: at most 30 s, and only what is left).
TOTAL_SECONDS = 50.0

Found = tuple[str, Ask]  # a waiting window and what it asks


@dataclass(frozen=True)
class Press:
    """Keys pressed in the window, the screen checked first."""

    keys: tuple[str, ...]


@dataclass(frozen=True)
class Type:
    """Text typed into the window's dialog, the screen checked first."""

    text: str


@dataclass(frozen=True)
class Prompt:
    """Text sent as a new prompt of its own once the window takes input again (the dialog closed)."""

    text: str


Step = Press | Type | Prompt


@dataclass(frozen=True)
class Plan:
    window: str
    ask_id: str
    ask: Ask
    steps: tuple[Step, ...]
    text: str | None  # noted as bosun's paste before the first key


@dataclass(frozen=True)
class Outcome:
    exit: int
    error: str | None = None
    window: str | None = None
    partial: bool = False
    confirmed: bool | None = None

    def json(self, ask_id: str) -> dict[str, Any]:
        return {
            "id": ask_id,
            "exit": self.exit,
            "answered": self.exit == OK,
            "window": self.window,
            "partial": self.partial,
            "confirmed": self.confirmed,
            "error": self.error,
        }


class Ports(Protocol):
    def lock(self, timeout: float) -> bool: ...
    def asks(self) -> Mapping[str, Found]: ...  # every waiting window's ask, by its rebuilt id
    def read_ask(self, window: str) -> tuple[str, Ask] | None: ...  # the window's ask read again, with its id
    def reader(self, window: str) -> AskReader | None: ...  # the window's agent's asks reader
    def screen(self, window: str) -> str: ...
    def press(self, window: str, key: str) -> None: ...
    def type_text(self, window: str, text: str) -> None: ...
    def takes_input(self, window: str) -> bool: ...
    def note(self, window: str, text: str) -> None: ...  # bosun's paste, never the phone's
    def paste(self, window: str, text: str) -> bool: ...  # a new prompt, as `bosun send` sends one
    def now(self) -> datetime: ...
    def sleep(self, seconds: float) -> None: ...


def find(wanted_id: str, asks: Mapping[str, Found]) -> tuple[str, Found] | None:
    """The rebuilt id and the window and ask it names, if a waiting window's ask has <wanted_id>."""
    found = asks.get(wanted_id)
    return (wanted_id, found) if found else None


def refused(why: str, window: str | None = None) -> Outcome:
    return Outcome(REFUSED, why, window)


def choice_keys(ask: Ask, choice: str, keys: AnswerKeys) -> tuple[str, ...] | str:
    """The keys for <choice>, exactly one of the ask's own labels; else why not."""
    if ask.kind == "permission":
        picked = {ask.yes: keys.yes, ask.no: keys.no}.get(choice) if choice in (ask.yes, ask.no) else None
        return picked or f"{choice!r} is not this permission's {ask.yes!r} or {ask.no!r}"
    if choice not in ask.options:
        return f"{choice!r} is not one of the question's options"
    try:
        return keys.question(ask.options.index(choice) + 1)
    except ValueError as error:  # a label that matched always has keys; never a traceback if not
        return f"no keys pick {choice!r}: {error}"


def text_steps(ask: Ask, text: str, keys: AnswerKeys) -> tuple[Step, ...] | str:
    """The steps that answer with <text>; else why not."""
    if not ask.takes_text:
        return "this prompt takes no text"
    problem = phone_message_problem(text)  # what `bosun send` refuses from the relay, refused here too
    if problem:
        return problem
    if keys.text_as_prompt:
        return (Press(keys.text_pick), Prompt(text))
    if keys.text_submit:
        return (Press(keys.text_pick), Type(text), Press(keys.text_submit))
    return "this agent's prompts take no text from the phone"


def plan(
    found: tuple[str, Found] | None, choice: str | None, text: str | None, keys: AnswerKeys | None
) -> Plan | Outcome:
    """What answering means: the steps, or why there are none (an Outcome)."""
    if found is None:
        return Outcome(GONE, "no window waits at that ask any more")
    ask_id, (window, ask) = found
    if ask.kind not in ("permission", "question"):
        return refused("this prompt waits for you at the Mac", window)
    if keys is None:
        return refused("this agent's prompts are not answered from the phone", window)
    steps: tuple[Step, ...] | str
    if text is not None:
        steps = text_steps(ask, text, keys)
    else:
        picked = choice_keys(ask, choice or "", keys)
        steps = (Press(picked),) if isinstance(picked, tuple) else picked
    if isinstance(steps, str):
        return refused(steps, window)
    return Plan(window, ask_id, ask, steps, text)


def same_ask(plan: Plan, again: tuple[str, Ask] | None) -> bool:
    """Whether the ask read again is the planned one: its id (key, pid, session), kind and options."""
    if again is None:
        return False
    ask_id, ask = again
    return (ask_id, ask.kind, ask.options) == (plan.ask_id, plan.ask.kind, plan.ask.options)


def wait_for(ports: Ports, done: Callable[[], bool]) -> bool:
    """Whether <done> comes true within SETTLE on the ports' clock."""
    deadline = ports.now() + SETTLE
    while not done():
        if ports.now() >= deadline:
            return False
        ports.sleep(POLL_SECONDS)
    return True


@dataclass
class Typing:
    """A run's progress: whether a key was pressed yet."""

    plan: Plan
    shows: Callable[[Ask, str], bool] | None
    pressed: bool = field(default=False)

    def gone(self, why: str) -> Outcome:
        return Outcome(GONE, why, self.plan.window, partial=self.pressed)

    def screen_ok(self, ports: Ports) -> bool:
        return self.shows is not None and self.shows(self.plan.ask, ports.screen(self.plan.window))


def send_prompt(step: Prompt, typing: Typing, ports: Ports) -> Outcome | None:
    """The text as a new prompt, once the window takes input again."""
    window = typing.plan.window
    if not wait_for(ports, lambda: ports.takes_input(window)):
        return typing.gone(
            "the window did not take input again after the dialog closed; the text was not sent"
        )
    return None if ports.paste(window, step.text) else typing.gone("the text could not be sent as a prompt")


def do_step(step: Step, typing: Typing, ports: Ports) -> Outcome | None:
    """One step, the screen checked before each of its keys; an Outcome when the run stops there."""
    if isinstance(step, Prompt):
        return send_prompt(step, typing, ports)
    window = typing.plan.window
    for key in step.keys if isinstance(step, Press) else (step.text,):
        if not typing.screen_ok(ports):
            return typing.gone("the window's screen no longer shows that prompt")
        if isinstance(step, Type):
            ports.type_text(window, key)
        else:
            ports.press(window, key)
        typing.pressed = True
    return None


def typed(typing: Typing, ports: Ports) -> Outcome:
    """The planned answer typed: the ask read again, the text noted, the steps, the confirmation."""
    plan = typing.plan
    if not same_ask(plan, ports.read_ask(plan.window)):
        return typing.gone("the window's prompt changed")
    if plan.text is not None:
        ports.note(plan.window, plan.text)  # before the first key, and only for the ask still there
    for step in plan.steps:
        stopped = do_step(step, typing, ports)
        if stopped is not None:
            return stopped
    if isinstance(plan.steps[-1], Prompt):
        return Outcome(
            OK, window=plan.window, confirmed=True
        )  # the prompt was sent, the dialog closed before
    confirmed = wait_for(ports, lambda: not same_ask(plan, ports.read_ask(plan.window)))
    return Outcome(OK, window=plan.window, confirmed=confirmed)


def unexpected(error: Exception) -> str:
    """An unexpected failure's words: its class only, never its message (which may hold screen text). The
    whole traceback goes to stderr, outside the JSON, for the relay's log."""
    traceback.print_exception(error, file=sys.stderr)
    return f"the answer stopped on an unexpected {type(error).__name__}"


def run(plan: Plan, ports: Ports) -> Outcome:
    """Types the planned answer, checking before every key; never retried."""
    reader = ports.reader(plan.window)
    typing = Typing(plan, reader.shows if reader else None)
    try:
        return typed(typing, ports)
    except Exception as error:  # noqa: BLE001 (broad on purpose: tmux, an agent's reader or a bad record can
        # fail anywhere; the phone must still learn whether a key was pressed, as JSON, never a traceback)
        return typing.gone(unexpected(error))


def answer(wanted_id: str, choice: str | None, text: str | None, ports: Ports) -> Outcome:
    """The whole answer: the lock, the ask found, the plan, the keys."""
    if not ports.lock(LOCK_SECONDS):
        return Outcome(NOT_LOCKED, f"another answer still runs after {LOCK_SECONDS:.0f} s; nothing typed")
    try:
        found = find(wanted_id, ports.asks())
        reader = ports.reader(found[1][0]) if found else None
        planned = plan(found, choice, text, reader.keys if reader else None)
    except Exception as error:  # noqa: BLE001 (broad on purpose: reading the windows can fail in many ways
        # before any key; the phone gets exit 3 as JSON, never a traceback)
        return Outcome(GONE, unexpected(error))
    return planned if isinstance(planned, Outcome) else run(planned, ports)
