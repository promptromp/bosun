"""Codex's approval of a command, on the phone and in the orchestrator's chat (design:
docs/design/prompt-answers.md, "Codex's approvals").

Codex asks a person only in a mode that asks (`--ask-for-approval on-request` with a sandbox, say); bosun's
default flags (`--approve-for-me`) never do, and then there is nothing here to read. When it asks, it draws a
dialog over its input box and writes nothing about it: what Codex 0.178.0 showed (tests/sandbox/live.sh's
adopt-facts, its question probe; the screens in tests/fixtures/codex/screens/approval-*):

  - its session file ("rollout") ends at the call that asks, a `custom_tool_call` (code mode: the `exec` tool,
    whose JavaScript calls `tools.exec_command({cmd: "<command>", ...})`) or a `function_call` (its JSON
    arguments' `cmd`), with no output for its `call_id` yet, and it does not grow while the dialog is up;
  - the dialog: "Would you like to run the following command?", "Environment:", "Reason:", the command after
    "$ " (wrapped over the screen's lines), the choices "1. Yes, proceed (y)" (highlighted: Codex's mark
    before it), "2. Yes, and don't ask again for commands that start with ..." (p) and "3. No, and tell Codex
    what to do differently (esc)", and "Press enter to confirm or esc to cancel" under them;
  - Enter on the highlighted first choice runs the command once; Esc cancels it and ends the turn
    ("You canceled the request", "Conversation interrupted"). `p` is never pressed: it allows more than the
    command shown.

So the window's record (codex_state.build_record) reads waiting while its turn runs, a call has no output and
the pane shows a question; and it names the asked command (`askedCommand`, `askedCall`) only when exactly one
command of the unanswered calls is the one the dialog shows, its whitespace aside (the screen wraps it), the
command taken from the session file whole. The phone shows that command and answers it by keys, the screen
checked again before each (`screen_shows`); any other question of Codex's (a patch to apply, the trust screen,
one the dialog does not show whole) is answered at the Mac. This module imports no agent module.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_files import AnswerKeys, Ask, AskReader, reversed_lines, showable
from screen_text import OTHER_ESCAPES, SGR


DIALOG_QUESTION = "Would you like to run the following command?"
COMMAND_MARK = "$"  # the line the command starts on: "$ <command>"
YES_ROW = re.compile("^\u203a" + r"\s*1\.\s+Yes, proceed \(y\)$")  # highlighted: Codex's mark before it
NO_ROW = re.compile(r"^\s*3\.\s+No, and tell Codex what to do differently \(esc\)$")
FOOTER = "Press enter to confirm or esc to cancel"
TURN_STARTED = b'"task_started"'
CALLS = ("custom_tool_call", "function_call")
OUTPUTS = ("custom_tool_call_output", "function_call_output")
# A command as code mode's JavaScript passes it: `cmd: "<a JSON-style string>"`. Anything else (a template
# literal, a string built from parts) names no command here, and its dialog is answered at the Mac.
JS_COMMAND = re.compile(r"""(?:^|[{,\s])["']?cmd["']?\s*:\s*("(?:[^"\\\n]|\\.)*")""")
BODY_CHARS = 2000  # as agy's: the most of a command the card shows whole
KEY_PREFIX = "codex-"
DIGEST_CHARS = 12
# The most of a turn read, from its end, for its unanswered calls: the call that asks is among the last few
# lines (it, then a token count), and a long turn is never read whole for each status.
TURN_ENTRIES = 200

TOOL = "Codex"
TITLE = "{window} asks to run a command"
YES_LABEL = "Allow"
NO_LABEL = "Deny"
EFFECT = "Allow runs it once (Enter on Codex's “Yes, proceed”); Deny cancels it and stops Codex's turn (Esc)."
AT_THE_MAC = "Answer at the Mac: the phone cannot show this question of Codex's whole."
DIALOG_BODY = "Codex asks something at the Mac."


@dataclass(frozen=True)
class Pending:
    """A tool call of the turn running with no output yet: its id, when it was made, the commands it names."""

    call_id: str
    at: int | None  # epoch milliseconds
    commands: tuple[str, ...]


def plain(line: str) -> str:
    """<line> without its escape sequences (a capture with -e) or trailing blanks."""
    return SGR.sub("", OTHER_ESCAPES.sub("", line)).rstrip()


def squeezed(text: str) -> str:
    """<text> with all its whitespace taken out: Codex wraps a long command over the dialog's lines."""
    return "".join(text.split())


def epoch_ms(timestamp: object) -> int | None:
    if not isinstance(timestamp, str):
        return None
    try:
        return int(datetime.fromisoformat(timestamp).timestamp() * 1000)
    except ValueError:
        return None


def js_commands(code: str) -> tuple[str, ...]:
    """The commands code mode's JavaScript passes as `cmd: "..."`, each read as JSON (one that is not, as a
    string with an escape JSON lacks, is none)."""
    found = []
    for literal in JS_COMMAND.findall(code):
        try:
            value = json.loads(literal)
        except ValueError:
            continue
        if isinstance(value, str) and value.strip():
            found.append(value)
    return tuple(found)


def json_commands(arguments: object) -> tuple[str, ...]:
    """The command a `function_call`'s JSON arguments name in `cmd` or `command`, when it is one string."""
    try:
        parsed = json.loads(arguments) if isinstance(arguments, str) else None
    except ValueError:
        return ()
    if not isinstance(parsed, Mapping):
        return ()
    command = parsed.get("cmd", parsed.get("command"))
    return (command,) if isinstance(command, str) and command.strip() else ()


def call_commands(payload: Mapping[str, Any]) -> tuple[str, ...]:
    if payload.get("type") == "custom_tool_call":
        code = payload.get("input")
        return js_commands(code) if isinstance(code, str) else ()
    return json_commands(payload.get("arguments"))


def turn_entries(rollout: Path) -> Iterator[Mapping[str, Any]]:
    """The entries of <rollout>'s last turn, last first, down to its `task_started`, at most TURN_ENTRIES."""
    for n, line in enumerate(reversed_lines(rollout)):
        if n >= TURN_ENTRIES:
            return
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, Mapping):
            continue
        yield entry
        if TURN_STARTED in line:
            return


def pending_calls(entries: Iterable[Mapping[str, Any]]) -> tuple[Pending, ...]:
    """The tool calls among <entries> (a turn's, last first) with no output after them, last first."""
    answered: set[str] = set()
    pending = []
    for entry in entries:
        payload = entry.get("payload")
        if not isinstance(payload, Mapping):
            continue
        call_id = payload.get("call_id")
        if not isinstance(call_id, str) or not call_id:
            continue
        if payload.get("type") in OUTPUTS:
            answered.add(call_id)
        elif payload.get("type") in CALLS and call_id not in answered:
            pending.append(Pending(call_id, epoch_ms(entry.get("timestamp")), call_commands(payload)))
    return tuple(pending)


def unanswered(rollout: Path) -> tuple[Pending, ...]:
    """The calls of <rollout>'s running turn with no output yet; none when it cannot be read."""
    try:
        return pending_calls(turn_entries(rollout))
    except OSError:
        return ()


def last_line(lines: list[str], matches: Callable[[str], bool]) -> int | None:
    """The index of the last of <lines> that, stripped, <matches>; None when none does."""
    return next((n for n in range(len(lines) - 1, -1, -1) if matches(lines[n].strip())), None)


def dialog_rows(screen: str) -> tuple[list[str], list[str]] | None:
    """The last command dialog on <screen>, read bottom up from its footer: the lines from its question to its
    first choice, and the choices with the footer; None when the screen ends in no such dialog."""
    lines = [plain(line) for line in screen.rstrip().splitlines()]
    if not lines or lines[-1].strip() != FOOTER:
        return None
    yes = last_line(lines, lambda line: YES_ROW.match(line) is not None)
    asks = last_line(lines, lambda line: line == DIALOG_QUESTION)
    if yes is None or asks is None or asks >= yes:
        return None
    return lines[asks + 1 : yes], lines[yes:]


def shown_command(screen: str) -> str | None:
    """The command <screen>'s dialog asks about, whitespace taken out (the screen wraps it): what follows the
    last "$ " the dialog starts a line with, ready for its keys (the first choice highlighted, the third
    Esc's, the footer last); None otherwise."""
    rows = dialog_rows(screen)
    if rows is None:
        return None
    head, choices = rows
    if not any(NO_ROW.match(line) for line in choices):
        return None
    starts = [n for n, line in enumerate(head) if line.strip().startswith(COMMAND_MARK + " ")]
    if not starts:
        return None
    return squeezed("\n".join(head[starts[0] :]))[len(COMMAND_MARK) :] or None


def asked(screen: str, pending: Iterable[Pending]) -> tuple[Pending, str] | None:
    """The one unanswered call and its command that <screen>'s dialog shows: the dialog's text after its first
    "$ " ending in "$" and the command (a justification can hold a "$"; the command is last), and exactly one
    such command among the calls; None otherwise (no dialog, none or two of them)."""
    shown = shown_command(screen)
    if not shown:
        return None
    dialog = COMMAND_MARK + shown
    found = {
        (call.call_id, command): call
        for call in pending
        for command in call.commands
        if dialog.endswith(COMMAND_MARK + squeezed(command))
    }
    if len(found) != 1:
        return None
    ((_, command), call), *_ = found.items()
    return call, command


def ask_key(call_id: str, command: str) -> str:
    """The ask's key: the call and the command (code mode's one call can ask for several), never the time, so
    two reads of one dialog are one ask and the next one another."""
    digest = hashlib.sha256(f"{call_id}\x00{command}".encode()).hexdigest()[:DIGEST_CHARS]
    return f"{KEY_PREFIX}{digest}"


def stamp(ms: object) -> datetime | None:
    if isinstance(ms, bool) or not isinstance(ms, (int, float)) or not ms:
        return None
    return datetime.fromtimestamp(ms / 1000, UTC)


def record_fields(call: Pending, command: str) -> dict[str, Any]:
    """What the window's record says of the command its dialog asks about."""
    return {"askedCall": call.call_id, "askedCommand": command, "askedKey": ask_key(call.call_id, command)}


def read_ask(agent: Mapping[str, Any], _state: Path, window: str) -> Ask | None:
    """What a waiting Codex window asks: the command its record names (one the phone shows whole), else a
    dialog answered at the Mac."""
    if agent.get("status") != "waiting":
        return None
    since = stamp(agent.get("statusUpdatedAt")) or datetime.now(UTC)
    command, key = agent.get("askedCommand"), agent.get("askedKey")
    if isinstance(command, str) and isinstance(key, str) and showable(command) and len(command) <= BODY_CHARS:
        return Ask(
            key=key,
            kind="permission",
            tool=TOOL,
            title=TITLE.format(window=window),
            body=command,
            options=(),
            yes=YES_LABEL,
            no=NO_LABEL,
            recommended=None,
            takes_text=False,
            effect=EFFECT,
            started=since,
        )
    ms = agent.get("statusUpdatedAt")
    return Ask(
        key=f"{KEY_PREFIX}wait-{int(ms) if isinstance(ms, (int, float)) and not isinstance(ms, bool) else 0}",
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
        started=since,
    )


def is_command(ask: Ask) -> bool:
    return ask.kind == "permission" and ask.tool == TOOL and ask.key.startswith(KEY_PREFIX)


def screen_shows(ask: Ask, screen: str) -> bool:
    """Whether the pane (<screen>, a capture of it) still shows Codex's dialog about <ask>'s command, ready
    for its keys: the dialog ends in that command, its first choice highlighted."""
    shown = shown_command(screen)
    if not is_command(ask) or not shown:
        return False
    return (COMMAND_MARK + shown).endswith(COMMAND_MARK + squeezed(ask.body))


def verifiable(ask: Ask) -> bool:
    """Whether the phone may answer <ask> by keys: Codex's dialog about a command it shows whole."""
    return is_command(ask) and showable(ask.body) and len(ask.body) <= BODY_CHARS


def no_watch(_state: Path) -> tuple[Path, ...]:
    """None: Codex writes nothing while it asks (its session file stops at the call), so the relay finds the
    dialog at its next timed report."""
    return ()


KEYS = AnswerKeys(yes=("Enter",), no=("Escape",), text_pick=(), text_submit=(), question=lambda _: ())

READER = AskReader(read=read_ask, watch=no_watch, keys=KEYS, shows=screen_shows, verifiable=verifiable)
