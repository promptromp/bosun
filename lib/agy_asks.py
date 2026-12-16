"""agy's prompts on the phone (design: docs/design/prompt-answers.md, "agy's prompts on the phone").

agy shows its own dialog only after bosun's PreToolUse hook has answered, so no key the phone could send would
reach it while the hook runs, and keys after it would race the person at the Mac. Instead, while the phone
relay is on, the hook asks first: for a command its checks leave to agy, it leaves a request in the decision
bridge (lib/prompt_bridge.py) saying what the command is, and waits for the phone's answer, at most
BOSUN_PHONE_HOOK_WAIT_SECONDS and never past the plugin's own timeout less MARGIN_SECONDS. Allow runs the
command once (`auto_approve`, the sandbox kept where agy has one); Deny refuses it, with a reason the model
reads; anything else (the wait over, the turn ended, a fault anywhere) answers nothing, and agy shows its own
dialog as it always did. Never an approval the phone did not give.

While the hook waits the window reads waiting (agy_state's `settle`, through the request's heartbeat), and
`read_ask` is the phone's card. No card for a subagent's command, for one that names git, gh or bosun (their
hard limits stay at the Mac), or for one the phone could not show whole: those go to agy's dialog at once.
This module imports no agent module but agy's own `agy_safe`; agy_state hands it what it read of the payload.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import agy_hold
import agy_safe
import prompt_bridge
from agent_files import Ask, AskReader, Decision
from redact import redact


TOOL = "run_command"
WAIT_ENV = "BOSUN_PHONE_HOOK_WAIT"  # the seconds to wait, as bosun's hook passes them: 0 with the relay off
TIMEOUT_ENV = "BOSUN_HOOK_TIMEOUT"  # the timeout of the plugin's hook that runs this one, from its hooks.json
MARGIN_SECONDS = 60.0  # the wait ends this long before agy's timeout of the hook would kill it
DENY = json.dumps({"decision": "deny", "reason": "Declined from the phone."})
HARD_LIMITED = re.compile(r"(?<![\w.-])(?:git|gh|bosun)(?![\w.-])")
BODY_CHARS = 600  # what the card shows of a command, as for Claude Code's
COMMAND_CHARS = 2000  # the longest command the phone shows whole (scrollable)
ELLIPSIS = "…"
YES_LABEL = "Allow"
NO_LABEL = "Deny"
TITLE = "{window} asks to run a command"
EFFECT = "Allow runs it once, as written. Deny refuses it, and the agent reads that the phone declined it."
DIALOG_BODY = "It asks something at the Mac."
AT_THE_MAC = "Answer it at the Mac."
GONE_BY = "bosun's hook no longer waits at it, so agy's own dialog asks: answer it at the Mac."


@dataclass(frozen=True)
class Call:
    """A command the hook asks the phone about: in <window>, call <key> of conversation <session> (the
    window's own, never a subagent's)."""

    window: str
    key: str
    session: str
    command: str
    cwd: str


def wait_seconds(env: Mapping[str, str]) -> float:
    """How long the hook waits for the phone: the configured wait, cut to the plugin's timeout less the
    margin; 0 when the relay is off, or the plugin that ran this hook says no timeout (one from before the
    wait)."""
    try:
        wanted = float(env.get(WAIT_ENV) or 0)
        limit = float(env.get(TIMEOUT_ENV) or 0)
    except ValueError:
        return 0.0
    return max(0.0, min(wanted, limit - MARGIN_SECONDS))


def showable(command: str) -> bool:
    """Whether the phone can show <command> whole, as it would run: nothing in it redacted, at most
    COMMAND_CHARS. One it cannot is answered at the Mac."""
    return bool(command.strip()) and len(command) <= COMMAND_CHARS and redact(command) == command


def carded(command: str) -> bool:
    """Whether <command> goes to the phone: one the phone shows whole that names no git, gh or bosun."""
    return showable(command) and not HARD_LIMITED.search(command)


def answer_of(decision: Decision | None) -> str:
    """What the hook prints for the phone's <decision>: an approval only for yes, a refusal for no, else
    nothing (agy's own dialog)."""
    if decision is None:
        return ""
    if decision.choice == "yes":
        return agy_safe.KEEP_SANDBOX
    return DENY if decision.choice == "no" else ""


@dataclass
class Waiting:
    """The hook's ports while it waits (prompt_bridge.HookPorts): <still_asked> says whether the call still
    waits (the turn not ended, agy still there); <beat> runs at each heartbeat (agy_state puts the window's
    note back there, if another hook's write lost it)."""

    state: Path
    call: Call
    still_asked: Callable[[], bool]
    beat: Callable[[], None] = lambda: None

    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def ended(self) -> bool:
        """The turn over, agy gone, or the hold released at the Mac (lib/agy_hold.py): agy's own dialog
        then."""
        return not self.still_asked() or agy_hold.released(self.state, self.call.window, self.call.key)

    def claim(self) -> Decision | None:
        return prompt_bridge.claim(self.state, self.call.window, self.call.key, self.call.session)

    def touch(self) -> None:
        prompt_bridge.touch(self.state, self.call.window, self.call.key)
        self.beat()


def asked(ports: Waiting, seconds: float, asked_at: int) -> str:
    """The phone asked about <ports.call> (its request, with the command and when it was asked, <asked_at>
    epoch ms), waited for up to <seconds>, and its request gone again whatever happened: the hook's answer."""
    call = ports.call
    detail = {"command": call.command, "cwd": call.cwd, "started": asked_at}
    prompt_bridge.request(ports.state, call.window, call.key, call.session, TOOL, detail)
    try:
        return answer_of(prompt_bridge.wait(ports, seconds))
    finally:
        prompt_bridge.clear(ports.state, call.window, call.key)


# ---- the phone's side: agy's AskReader --------------------------------------------------------------


def live_requests(state: Path, window: str, session: str) -> Iterator[dict[str, Any]]:
    """The requests a live hook of <session> waits at in <window>, about a command."""
    try:
        files = sorted(prompt_bridge.window_dir(state, window).glob("*.json"))
    except OSError:
        return
    for file in files:
        data = prompt_bridge.read_json(file)
        key = str(data.get("key") or "") if data else ""
        if data is None or data.get("tool") != TOOL or not prompt_bridge.KEY.match(key):
            continue
        if prompt_bridge.waiting(state, window, key, session):
            yield data


def stamp(value: Any) -> datetime | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return datetime.fromtimestamp(value / 1000, UTC)


def started_of(request: Mapping[str, Any]) -> float:
    """When the request's call was asked (epoch ms), for the oldest first; one with no time sorts last."""
    value = request.get("started")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else float("inf")


def cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + ELLIPSIS


def command_ask(window: str, request: Mapping[str, Any]) -> Ask:
    """The card of a command a hook waits at: the whole command beside its cut body when it is longer."""
    command = str(request.get("command") or "")
    return Ask(
        key=str(request["key"]),
        kind="permission",
        tool=TOOL,
        title=TITLE.format(window=window),
        body=cut(command, BODY_CHARS),
        options=(),
        yes=YES_LABEL,
        no=NO_LABEL,
        recommended=None,
        takes_text=False,
        effect=EFFECT,
        started=stamp(request.get("started")) or datetime.now(UTC),
        command=command if len(command) > BODY_CHARS else "",
    )


def dialog_ask(agent: Mapping[str, Any], window: str) -> Ask:
    """agy's own dialog, answered at the Mac: its key the wait's start (wait-<ms>), as before agy had a
    reader."""
    changed = agent.get("statusUpdatedAt")
    ms = int(changed) if isinstance(changed, (int, float)) and not isinstance(changed, bool) else 0
    return Ask(
        key=f"wait-{ms}",
        kind="dialog",
        tool="",
        title=f"{window} waits for you",
        body=DIALOG_BODY,
        options=(),
        yes=None,
        no=None,
        recommended=None,
        takes_text=False,
        effect=AT_THE_MAC,
        started=stamp(changed) or datetime.now(UTC),
    )


def read_ask(agent: Mapping[str, Any], state: Path, window: str) -> Ask | None:
    """What a waiting agy window asks: the command its hook waits at (the oldest, when two calls wait), or
    agy's own dialog."""
    if agent.get("status") != "waiting":
        return None
    session = str(agent.get("sessionId") or "")
    waiting = sorted(live_requests(state, window, session), key=lambda r: (started_of(r), r["key"]))
    return command_ask(window, waiting[0]) if session and waiting else dialog_ask(agent, window)


def decidable(ask: Ask) -> bool:
    return ask.kind == "permission" and ask.tool == TOOL


def why_at_mac(ask: Ask) -> str:
    return GONE_BY if decidable(ask) else AT_THE_MAC


def hook_waits(state: Path, deciding: Any, session: str) -> bool:
    """Whether a hook of <session> still waits at a request in the window <deciding> names ({"window"}, from
    the window's status file): what makes a busy window read waiting while no dialog is on its screen. Any
    live request counts, not only the last hook's, so that one hook's end never hides another's card."""
    if not isinstance(deciding, Mapping) or not session:
        return False
    window = deciding.get("window")
    if not isinstance(window, str) or not window:
        return False
    return any(True for _ in live_requests(state, window, session))


READER = AskReader(
    read=read_ask,
    watch=prompt_bridge.watched,
    decide=prompt_bridge.DECIDER,
    decidable=decidable,
    why_at_mac=why_at_mac,
)
