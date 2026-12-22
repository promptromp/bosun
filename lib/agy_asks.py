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
agy's own dialog is a card of its own ("agy's own dialog, by keys" in the design note): when the record says
the screen shows it about the command the hook left to agy (agy_state.dialog_command), Allow is Enter on its
"Yes, run command" and Deny is Esc, the screen checked again before the key (`screen_shows`).
This module imports no agent module but agy's own `agy_safe`; agy_state hands it what it read of the payload.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import agy_hold
import agy_safe
import prompt_bridge
import screen_text
from agent_files import STARTED_OUTSIDE, STARTED_OUTSIDE_BODY, AnswerKeys, Ask, AskReader, Decision, showable


TOOL = "run_command"
WAIT_ENV = "BOSUN_PHONE_HOOK_WAIT"  # the seconds to wait, as bosun's hook passes them: 0 with the relay off
TIMEOUT_ENV = "BOSUN_HOOK_TIMEOUT"  # the timeout of the plugin's hook that runs this one, from its hooks.json
MARGIN_SECONDS = 60.0  # the wait ends this long before agy's timeout of the hook would kill it
DENY = json.dumps({"decision": "deny", "reason": "Declined from the phone."})
HARD_LIMITED = re.compile(r"(?<![\w.-])(?:git|gh|bosun)(?![\w.-])")
BODY_CHARS = 600  # what the card shows of a command, as for Claude Code's
ELLIPSIS = "…"
YES_LABEL = "Allow"
NO_LABEL = "Deny"
TITLE = "{window} asks to run a command"
EFFECT = "Allow runs it once, as written. Deny refuses it, and the agent reads that the phone declined it."
DIALOG_BODY = "It asks something at the Mac."
AT_THE_MAC = "Answer it at the Mac."
GONE_BY = "bosun's hook no longer waits at it, so agy's own dialog asks: answer it at the Mac."
# agy's own dialog about a command (1.5.32, tests/fixtures/agy/screens/dialog.ansi), answered by keys: Allow
# is Enter on its highlighted "Yes, run command" row (once, as written), Deny is Esc ("esc to cancel"),
# which cancels the command and ends agy's turn. Its "always allow" rows are never picked.
DIALOG_KEY = "wait-"
DIALOG_ASKS = "Requesting permission for:"
DIALOG_QUESTION = "Run this command?"
DIALOG_YES_ROW = re.compile(r"^\s*>\s*\d+\.\s*Yes, run command\s*$")
DIALOG_FOOTER = "↑/↓ Navigate"
DIALOG_CANCEL = "esc to cancel"
DIALOG_FEET = (DIALOG_FOOTER, DIALOG_CANCEL)
DIALOG_FIRST_ROW = re.compile(r"^\s*(?:>\s*)?1\.\s")
# The question of a dialog about a command, and those agy 1.6.1's binary has for a file, a URL and a tool
# ("Allow access to this file?", "Allow calling this tool?"), which were never seen live.
DIALOG_PERMISSION = re.compile(r"^(?:Run this command\?|Allow .*\?)$")
DIALOG_HIDDEN = re.compile(r"^\u22ef \(\d+ lines? hidden\)$")  # a long command's cut lines (1.6.1)
DIALOG_YES_KEYS = ("Enter",)
DIALOG_NO_KEYS = ("Escape",)
DIALOG_EFFECT = (
    'Allow picks agy\'s "Yes, run command": it runs once, as written. Deny cancels it (Esc), which ends '
    'agy\'s turn. Its "always allow" choices are never picked.'
)
TOO_LONG_BODY = "agy asks to run a command too long to show whole here."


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


def dialog_body(agent: Mapping[str, Any]) -> str:
    """An agy typed in the window's shell (STARTED_OUTSIDE) is no dialog of agy's: its card says what it
    is."""
    return STARTED_OUTSIDE_BODY if agent.get("waitingFor") == STARTED_OUTSIDE else DIALOG_BODY


def dialog_ask(agent: Mapping[str, Any], window: str) -> Ask:
    """agy's own dialog: its key the wait's start (wait-<ms>), as before agy had a reader. When the record
    names the command bosun's hook left to agy at that start (`askedCommand`, only while the screen shows the
    dialog about it), and the phone can show it whole, a permission its keys answer (`screen_shows` checks
    the screen again before each); else answered at the Mac."""
    changed = agent.get("statusUpdatedAt")
    ms = int(changed) if isinstance(changed, (int, float)) and not isinstance(changed, bool) else 0
    command = agent.get("askedCommand")
    command = command if isinstance(command, str) else ""
    asked = Ask(
        key=f"{DIALOG_KEY}{ms}",
        kind="dialog",
        tool="",
        title=f"{window} waits for you",
        body=TOO_LONG_BODY if command else dialog_body(agent),
        options=(),
        yes=None,
        no=None,
        recommended=None,
        takes_text=False,
        effect=AT_THE_MAC,
        started=stamp(changed) or datetime.now(UTC),
    )
    if not command or not showable(command) or len(command) > BODY_CHARS:
        return asked
    return replace(
        asked,
        kind="permission",
        tool=TOOL,
        title=TITLE.format(window=window),
        body=command,
        yes=YES_LABEL,
        no=NO_LABEL,
        effect=DIALOG_EFFECT,
    )


def is_dialog(ask: Ask) -> bool:
    """Whether <ask> is agy's own dialog about a command (answered by keys), not a command bosun's hook
    holds (answered through the hook)."""
    return ask.kind == "permission" and ask.tool == TOOL and ask.key.startswith(DIALOG_KEY)


def squeezed(text: str) -> str:
    """<text> with all its whitespace taken out: agy wraps a long command over the dialog's lines."""
    return "".join(text.split())


def plain(line: str) -> str:
    """<line> without its escape sequences (a capture with -e), faint runs kept."""
    return screen_text.SGR.sub("", screen_text.OTHER_ESCAPES.sub("", line)).rstrip()


def dialog_rows(screen: str, command: str) -> list[str] | None:
    """The lines below "Run this command?" when the last "Requesting permission for:" on <screen> asks
    about <command> (wrapping aside); None when it does not."""
    lines = [plain(line) for line in screen.splitlines()]
    starts = [n for n, line in enumerate(lines) if line.strip() == DIALOG_ASKS]
    if not starts or not command.strip():
        return None
    after = lines[starts[-1] + 1 :]
    question = next((n for n, line in enumerate(after) if line.strip() == DIALOG_QUESTION), None)
    if question is None or squeezed("\n".join(after[:question])) != squeezed(command):
        return None
    return after[question + 1 :]


def last_row(lines: Sequence[str], matches: Callable[[str], object], before: int | None = None) -> int | None:
    """The index of the last of <lines> (above <before>) that <matches>; None when none does."""
    end = len(lines) if before is None else before
    return next((n for n in range(end - 1, -1, -1) if matches(lines[n])), None)


def permission_question(lines: Sequence[str]) -> int | None:
    """The index of the question of the permission dialog open on <lines>: one of DIALOG_PERMISSION's (not the
    trust screen's, nor one the model asks) right above the first choice, highlighted or not, with the
    dialog's footer below; None with no such dialog."""
    first = last_row(lines, DIALOG_FIRST_ROW.match)
    below = "\n".join(lines[first:]) if first is not None else ""
    if not all(foot in below for foot in DIALOG_FEET):
        return None
    asks = last_row(lines, str.strip, first)
    return asks if asks is not None and DIALOG_PERMISSION.match(lines[asks].strip()) else None


def shown_row(row: str) -> str:
    """One row of a dialog's command, without the backslash that carries it on; "..." where agy hides rows."""
    return "..." if DIALOG_HIDDEN.match(row) else row.removesuffix("\\").strip()


def permission_asks(screen: str) -> str | None:
    """What the permission dialog open on <screen> asks about, on one line: the command under the last
    "Requesting permission for:" (as much as agy shows of it), or the question itself when no such line says;
    None with no such dialog. By the screen alone, so also for an agy bosun did not start."""
    lines = [plain(line) for line in screen.splitlines()]
    asks = permission_question(lines)
    if asks is None:
        return None
    start = last_row(lines, lambda line: line.strip() == DIALOG_ASKS, asks)
    about = map(str.strip, lines[start + 1 : asks]) if start is not None else ()
    return " ".join(shown_row(row) for row in about if row) or lines[asks].strip()


def dialog_on_screen(screen: str, command: str) -> bool:
    """Whether <screen> shows agy's dialog about <command>, ready for its keys: the "Yes, run command" row
    highlighted first under the question, and the dialog's footer ("↑/↓ Navigate", "esc to cancel")."""
    rows = dialog_rows(screen, command)
    if not rows:
        return False
    return (
        DIALOG_YES_ROW.match(rows[0]) is not None
        and any(DIALOG_FOOTER in line for line in rows)
        and any(DIALOG_CANCEL in line for line in rows)
    )


def screen_shows(ask: Ask, screen: str) -> bool:
    """Whether the pane (<screen>, a capture of it) still shows agy's dialog about <ask>'s command, ready for
    its keys. A command bosun's hook holds is never shown: its answer goes through the hook alone."""
    return is_dialog(ask) and dialog_on_screen(screen, ask.body)


def verifiable(ask: Ask) -> bool:
    """Whether the phone may answer <ask> by keys: agy's own dialog about a command it shows whole."""
    return is_dialog(ask) and showable(ask.body) and len(ask.body) <= BODY_CHARS


def read_ask(agent: Mapping[str, Any], state: Path, window: str) -> Ask | None:
    """What a waiting agy window asks: the command its hook waits at (the oldest, when two calls wait), or
    agy's own dialog."""
    if agent.get("status") != "waiting":
        return None
    session = str(agent.get("sessionId") or "")
    waiting = sorted(live_requests(state, window, session), key=lambda r: (started_of(r), r["key"]))
    return command_ask(window, waiting[0]) if session and waiting else dialog_ask(agent, window)


def decidable(ask: Ask) -> bool:
    """Whether <ask> is a command bosun's hook holds, answered through the hook alone."""
    return ask.kind == "permission" and ask.tool == TOOL and not is_dialog(ask)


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


KEYS = AnswerKeys(
    yes=DIALOG_YES_KEYS,
    no=DIALOG_NO_KEYS,
    text_pick=(),
    text_submit=(),
    question=lambda _position: (),  # agy's questions are dialogs, answered at the Mac
)


READER = AskReader(
    read=read_ask,
    watch=prompt_bridge.watched,
    keys=KEYS,
    shows=screen_shows,
    verifiable=verifiable,
    decide=prompt_bridge.DECIDER,
    decidable=decidable,
    why_at_mac=why_at_mac,
)
