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
each wait 5 s, each read (`bosun sessions`, tmux) at most 10 s, and the text's `bosun send` at most 30 s, none
of them past the 50 (`LivePorts.command_seconds`): a read with nothing left ends the answer, exit 3.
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
from agent_files import AnswerKeys, Ask, AskReader, Decision


OK = 0
NOT_LOCKED = 1
GONE = 3
REFUSED = 4
LOCK_SECONDS = 10.0
SETTLE = timedelta(seconds=5)  # how long the window gets to take the answer, or to take input again
# How long an agent's hook gets to take a handed answer. Its hook runs at the window's lowered priority
# (BOSUN_WINDOW_NICE), polling every second, and on a loaded Mac (xelatex, load average 38, 2026-12-16) 5 s
# was not enough: the answer was taken back and reported gone, and the phone sent the request to the Mac while
# the hook still held it (task:2026-12-16/mdv5kr). The lock (10 s), the windows (20 s) and this stay within
# TOTAL_SECONDS.
HAND_OVER = timedelta(seconds=20)
POLL_SECONDS = 0.2
# The whole answer's budget, under the relay's 60 s kill (RelayEngine.answerTimeout): the lock (10 s), the
# reads, the waits (5 s each) and the text's send (lib/phone_live.py: at most 30 s, and only what is left).
TOTAL_SECONDS = 50.0

Found = tuple[str, Ask]  # a waiting window and what it asks


class WindowsUnread(Exception):
    """The windows could not be read (`bosun sessions --json` failed or ran out of time): never "no window
    waits", which read as gone on a loaded Mac and sent a live ask to the Mac (task:2026-12-16/mdv5kr)."""


# Why an answer failed, as the phone shows it (`reason` in --json, on exits 3 and 4 only; never screen text).
# Exit 3, nothing answered or not all of it: the ask is gone, it changed, the screen could not be read as it,
# the text was not sent, or the answer stopped on an unexpected error. Exit 4, refused: the kind of prompt is
# not answered from the phone, the label is not the ask's, the text is one `bosun send` refuses.
GONE_REASON = "gone"
CHANGED = "changed"
UNVERIFIABLE = "unverifiable"
TEXT_NOT_SENT = "text-not-sent"
ERROR = "error"
KIND_NOT_ANSWERED = "kind-not-answered"
LABEL_UNKNOWN = "label-unknown"
TEXT_REFUSED = "text-refused"
REASONS = (
    GONE_REASON,
    CHANGED,
    UNVERIFIABLE,
    TEXT_NOT_SENT,
    ERROR,
    KIND_NOT_ANSWERED,
    LABEL_UNKNOWN,
    TEXT_REFUSED,
)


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


@dataclass(frozen=True)
class Decide:
    """The answer handed to the agent's own hook, which waits at the prompt (no keys, no screen)."""

    decision: Decision


Step = Press | Type | Prompt | Decide


@dataclass(frozen=True)
class Plan:
    window: str
    ask_id: str
    ask: Ask
    steps: tuple[Step, ...]  # by keys
    text: str | None  # noted as bosun's paste before the first key
    decided: tuple[Step, ...] = ()  # the same answer through the agent's hook, when one waits at the prompt


@dataclass(frozen=True)
class Outcome:
    exit: int
    error: str | None = None
    window: str | None = None
    partial: bool = False
    confirmed: bool | None = None
    reason: str | None = None  # one of REASONS, on exits 3 and 4

    def json(self, ask_id: str) -> dict[str, Any]:
        return {
            "reason": self.reason,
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
    # the agent's own hook at the window's ask (lib/prompt_bridge.py): whether one waits, the answer handed to
    # it, whether it took it, and the answer taken back (True) unless it had (False)
    def bridge_waiting(self, window: str, ask_id: str) -> bool: ...
    def bridge_hand(self, window: str, ask_id: str, decision: Decision) -> None: ...
    def bridge_taken(self, window: str, ask_id: str) -> bool: ...
    def bridge_withdraw(self, window: str, ask_id: str) -> bool: ...
    # the ask the phone answered, noted so that the report says the phone settled it (lib/phone_settled.py)
    def answered(self, ask_id: str) -> None: ...


def find(wanted_id: str, asks: Mapping[str, Found]) -> tuple[str, Found] | None:
    """The rebuilt id and the window and ask it names, if a waiting window's ask has <wanted_id>."""
    found = asks.get(wanted_id)
    return (wanted_id, found) if found else None


@dataclass(frozen=True)
class Refusal:
    reason: str  # one of REASONS
    why: str


Routes = tuple[tuple[Step, ...], tuple[Step, ...]]  # an answer's steps by keys, and through the agent's hook


def refused(refusal: Refusal, window: str | None = None) -> Outcome:
    return Outcome(REFUSED, refusal.why, window, reason=refusal.reason)


def choice_decision(ask: Ask, choice: str) -> Decision | Refusal:
    """<choice>, exactly one of the ask's own labels, as a decision; else why not."""
    if ask.kind == "permission":
        if choice not in (ask.yes, ask.no):
            return Refusal(LABEL_UNKNOWN, f"{choice!r} is not this permission's {ask.yes!r} or {ask.no!r}")
        return Decision("yes" if choice == ask.yes else "no")
    if choice not in ask.options:
        return Refusal(LABEL_UNKNOWN, f"{choice!r} is not one of the question's options")
    return Decision("option", ask.options.index(choice) + 1)


def decision_keys(decision: Decision, keys: AnswerKeys) -> tuple[str, ...] | Refusal:
    """The keys that give <decision>; else why not."""
    if decision.choice == "option":
        try:
            return keys.question(decision.position or 0)
        except ValueError as error:  # a label that matched always has keys; never a traceback if not
            return Refusal(LABEL_UNKNOWN, f"no keys pick option {decision.position}: {error}")
    picked = keys.yes if decision.choice == "yes" else keys.no
    return picked or Refusal(LABEL_UNKNOWN, f"no keys give {decision.choice!r}")


def text_steps(ask: Ask, text: str, keys: AnswerKeys) -> Routes | Refusal:
    """The steps that answer with <text>, by keys and through the agent's hook; else why not."""
    if not ask.takes_text:
        return Refusal(KIND_NOT_ANSWERED, "this prompt takes no text")
    problem = phone_message_problem(text)  # what `bosun send` refuses from the relay, refused here too
    if problem:
        return Refusal(TEXT_REFUSED, problem)
    decided: tuple[Step, ...] = (Decide(Decision("no")), Prompt(text)) if ask.kind == "permission" else ()
    if keys.text_as_prompt:
        return (Press(keys.text_pick), Prompt(text)), decided
    if keys.text_submit:
        return (Press(keys.text_pick), Type(text), Press(keys.text_submit)), decided
    return Refusal(KIND_NOT_ANSWERED, "this agent's prompts take no text from the phone")


def choice_steps(ask: Ask, choice: str, keys: AnswerKeys) -> Routes | Refusal:
    decision = choice_decision(ask, choice)
    if isinstance(decision, Refusal):
        return decision
    picked = decision_keys(decision, keys)
    return picked if isinstance(picked, Refusal) else ((Press(picked),), (Decide(decision),))


def hook_steps(ask: Ask, choice: str | None, text: str | None) -> Routes | Refusal:
    """The answer of an agent whose prompts take no keys, only through its hook (agy's PreToolUse): a choice,
    never text."""
    if text is not None:
        return Refusal(KIND_NOT_ANSWERED, "this agent's prompts take no text from the phone")
    decision = choice_decision(ask, choice or "")
    return decision if isinstance(decision, Refusal) else ((), (Decide(decision),))


def plan(
    found: tuple[str, Found] | None,
    choice: str | None,
    text: str | None,
    keys: AnswerKeys | None,
    hook_only: bool = False,
) -> Plan | Outcome:
    """What answering means: the steps, or why there are none (an Outcome). <hook_only>: the agent answers
    through its hook alone, with no keys (its reader's `decide` and no `keys`)."""
    if found is None:
        return Outcome(GONE, "no window waits at that ask any more", reason=GONE_REASON)
    ask_id, (window, ask) = found
    if ask.kind not in ("permission", "question"):
        return refused(Refusal(KIND_NOT_ANSWERED, "this prompt waits for you at the Mac"), window)
    if keys is None and not hook_only:
        return refused(
            Refusal(KIND_NOT_ANSWERED, "this agent's prompts are not answered from the phone"), window
        )
    if keys is None:
        routes = hook_steps(ask, choice, text)
    elif text is not None:
        routes = text_steps(ask, text, keys)
    else:
        routes = choice_steps(ask, choice or "", keys)
    if isinstance(routes, Refusal):
        return refused(routes, window)
    return Plan(window, ask_id, ask, routes[0], text, routes[1])


def same_ask(plan: Plan, again: tuple[str, Ask] | None) -> bool:
    """Whether the ask read again is the planned one: its id (key, pid, session), kind and options."""
    if again is None:
        return False
    ask_id, ask = again
    return (ask_id, ask.kind, ask.options) == (plan.ask_id, plan.ask.kind, plan.ask.options)


def wait_for(ports: Ports, done: Callable[[], bool], within: timedelta = SETTLE) -> bool:
    """Whether <done> comes true within <within> on the ports' clock."""
    deadline = ports.now() + within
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
    # the reader's check for each key (AskReader.ready); None: `shows` before every key
    ready: Callable[[Ask, str, str], bool] | None = None

    def gone(self, why: str, reason: str) -> Outcome:
        return Outcome(GONE, why, self.plan.window, partial=self.pressed, reason=reason)

    def screen_ok(self, ports: Ports, key: str) -> bool:
        """Whether the screen is ready for <key>: one look, or, with the reader's check for each key and a key
        pressed before, a wait of SETTLE at most for the screen that key opened."""
        ask, window, ready = self.plan.ask, self.plan.window, self.ready
        if ready is None:
            return self.shows is not None and self.shows(ask, ports.screen(window))
        if not self.pressed:
            return ready(ask, ports.screen(window), key)
        return wait_for(ports, lambda: ready(ask, ports.screen(window), key))


def send_prompt(step: Prompt, typing: Typing, ports: Ports) -> Outcome | None:
    """The text as a new prompt, once the window takes input again."""
    window = typing.plan.window
    if not wait_for(ports, lambda: ports.takes_input(window)):
        return typing.gone(
            "the window did not take input again after the dialog closed; the text was not sent",
            TEXT_NOT_SENT,
        )
    if ports.paste(window, step.text):
        return None
    return typing.gone("the text could not be sent as a prompt", TEXT_NOT_SENT)


def hand_over(step: Decide, typing: Typing, ports: Ports) -> Outcome | None:
    """The answer handed to the agent's hook, which takes it within HAND_OVER; else taken back, unanswered."""
    window, ask_id = typing.plan.window, typing.plan.ask_id
    ports.bridge_hand(window, ask_id, step.decision)
    took = wait_for(ports, lambda: ports.bridge_taken(window, ask_id), HAND_OVER)
    if took or not ports.bridge_withdraw(window, ask_id):  # taken back too late: the hook had it
        typing.pressed = True
        return None
    return typing.gone("the prompt no longer waited for the answer; nothing was answered", GONE_REASON)


def do_step(step: Step, typing: Typing, ports: Ports) -> Outcome | None:
    """One step, the screen checked before each of its keys; an Outcome when the run stops there."""
    if isinstance(step, Prompt):
        return send_prompt(step, typing, ports)
    if isinstance(step, Decide):
        return hand_over(step, typing, ports)
    window = typing.plan.window
    for key in step.keys if isinstance(step, Press) else (step.text,):
        if not typing.screen_ok(ports, key):
            # before the first key the screen could not be read as the ask; after one, it moved on
            reason = CHANGED if typing.pressed else UNVERIFIABLE
            return typing.gone("the window's screen no longer shows that prompt", reason)
        if isinstance(step, Type):
            ports.type_text(window, key)
        else:
            ports.press(window, key)
        typing.pressed = True
    return None


def hook_only(plan: Plan) -> bool:
    """Whether <plan> answers only through the agent's hook, never by keys: a long command, or an agent whose
    prompts take no keys."""
    return bool(plan.ask.command) or not plan.steps


def typed(typing: Typing, ports: Ports) -> Outcome:
    """The planned answer typed: the ask read again, the text noted, the steps, the confirmation."""
    plan = typing.plan
    if not same_ask(plan, ports.read_ask(plan.window)):
        return typing.gone("the window's prompt changed", CHANGED)
    waits = bool(plan.decided) and ports.bridge_waiting(plan.window, plan.ask_id)
    if hook_only(plan) and not waits:
        return typing.gone("the prompt's hook no longer waits, and its answer takes no keys", UNVERIFIABLE)
    steps = plan.decided if waits else plan.steps
    if plan.text is not None:
        ports.note(plan.window, plan.text)  # before the first key, and only for the ask still there
    for step in steps:
        stopped = do_step(step, typing, ports)
        if stopped is not None:
            return stopped
    if isinstance(steps[-1], Prompt):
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
    typing = Typing(plan, reader.shows if reader else None, ready=reader.ready if reader else None)
    try:
        return typed(typing, ports)
    except Exception as error:  # noqa: BLE001 (broad on purpose: tmux, an agent's reader or a bad record can
        # fail anywhere; the phone must still learn whether a key was pressed, as JSON, never a traceback)
        return typing.gone(unexpected(error), ERROR)


def planned_for(found: Any, choice: str | None, text: str | None, ports: Ports) -> Plan | Outcome:
    """The plan for the ask <found> names, with its window's reader's keys for that ask."""
    reader = ports.reader(found[1][0]) if found else None
    hook_only = reader is not None and reader.decide is not None
    keys = reader.keys_of(found[1][1]) if reader and found else None
    return plan(found, choice, text, keys, hook_only)


def answer(wanted_id: str, choice: str | None, text: str | None, ports: Ports) -> Outcome:
    """The whole answer: the lock, the ask found, the plan, the keys."""
    if not ports.lock(LOCK_SECONDS):
        return Outcome(NOT_LOCKED, f"another answer still runs after {LOCK_SECONDS:.0f} s; nothing typed")
    try:
        planned = planned_for(find(wanted_id, ports.asks()), choice, text, ports)
    except WindowsUnread as error:  # nothing was typed, and the ask may well still wait: not gone
        return Outcome(NOT_LOCKED, f"{error}; nothing typed")
    except Exception as error:  # noqa: BLE001 (broad on purpose: reading the windows can fail in many ways
        # before any key; the phone gets exit 3 as JSON, never a traceback)
        return Outcome(GONE, unexpected(error), reason=ERROR)
    if isinstance(planned, Outcome):
        return planned
    outcome = run(planned, ports)
    if outcome.exit == OK or outcome.partial:  # a key the phone pressed answered the prompt
        ports.answered(wanted_id)
    return outcome
