"""Codex's approvals and questions, on the phone (a command's approval also in the orchestrator's chat;
design: docs/design/prompt-answers.md, "Codex's approvals, by keys" and "Codex's edits and questions").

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
checked again before each (`screen_shows`).

Its approval of edits ("Would you like to make the following edits?", a "Destination: " line per file; the
call code mode's `tools.apply_patch("*** Begin Patch ...")` or the `apply_patch` tool) is named the same way
(`askedEdits`) and answered at the Mac, the dialog showing the files but not the changes. Its questions, Plan
mode's and the default mode's asked aside, are lib/codex_questions.py's: named (`askedQuestion`) when exactly
one shows, answered by their digit (aside: shift-left first), the screen checked for each key (`ready_for`).
Anything else of Codex's (the trust screen, a command the dialog does not show whole) is answered at the Mac.
Beside 0.179's sidebar each is read in the pane that shows it, and a key pressed only while that pane has the
keys (lib/codex_panes.py). This module imports no agent module.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import codex_questions
from agent_files import AnswerKeys, Ask, AskReader, reversed_lines, showable
from codex_panes import pane_screens, shown_with_keys
from codex_questions import Question
from redact import redact
from screen_text import OTHER_ESCAPES, SGR


DIALOG_START = "Would you like to "  # every approval dialog's question
DIALOG_QUESTION = DIALOG_START + "run the following command?"
EDITS_QUESTION = DIALOG_START + "make the following edits?"
DESTINATION = "Destination: "  # an edits dialog's line per file
FIELD = re.compile(r"^[A-Z][a-z]+: ")  # a dialog's own field ("Description: ", "Destination: ")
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
# A patch as code mode passes it, `tools.apply_patch("<a JSON-style string>")`, and the files it names.
JS_PATCH = re.compile(r"""tools\.apply_patch\(\s*("(?:[^"\\\n]|\\.)*")""")
PATCH_FILE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+?)\s*$", re.MULTILINE)
BODY_CHARS = 2000  # as agy's: the most of a command the card shows whole
KEY_PREFIX = "codex-"
DIGEST_CHARS = 12
# The most of a turn read, from its end, for its unanswered calls: the call that asks is among the last few
# lines (it, then a token count), and a long turn is never read whole for each status.
TURN_ENTRIES = 200

TOOL = "Codex"
TITLE = "{window} asks to run a command"
EDITS_TOOL = "Codex edits"
EDITS_TITLE = "{window} asks to change files"
EDITS_AT_THE_MAC = (
    "Answer at the Mac: the phone answers only what it shows whole, and Codex's dialog shows these files,"
    " not the changes."
)
YES_LABEL = "Allow"
NO_LABEL = "Deny"
EFFECT = "Allow runs it once (Enter on Codex's “Yes, proceed”); Deny cancels it and stops Codex's turn (Esc)."
AT_THE_MAC = "Answer at the Mac: the phone cannot show this question of Codex's whole."
DIALOG_BODY = "Codex asks something at the Mac."
QUESTION_TOOL = "Codex question"  # Plan mode's, answered by its digit
ASIDE_TOOL = "Codex question aside"  # the default mode's, opened with shift-left before its digit
QUESTION_EFFECT = "Answers {window}'s question (the option's number in Codex's panel)."


@dataclass(frozen=True)
class Pending:
    """A tool call of the turn running with no output yet: its id, when it was made, the commands it names."""

    call_id: str
    at: int | None  # epoch milliseconds
    commands: tuple[str, ...]
    patches: tuple[tuple[str, ...], ...] = ()  # the files each patch it applies names, in order
    question: Question | None = None  # what Plan mode's question tool asks, a call of it


@dataclass(frozen=True)
class Turn:
    """What the running turn waits for: its calls with no output, and its questions with no answer (Plan
    mode's, a pending call's, and the default mode's, asked aside), each last first."""

    pending: tuple[Pending, ...] = ()
    questions: tuple[Question, ...] = ()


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


def patch_files(patch: str) -> tuple[str, ...]:
    """The files a patch adds, updates or deletes, in its order."""
    return tuple(PATCH_FILE.findall(patch))


def call_patches(payload: Mapping[str, Any]) -> tuple[tuple[str, ...], ...]:
    """The files of each patch a call applies: code mode's `tools.apply_patch("...")`, or Codex's own
    `apply_patch` tool, whose input is the patch."""
    code = payload.get("input")
    if not isinstance(code, str):
        return ()
    if payload.get("name") == "apply_patch":
        return tuple(files for files in (patch_files(code),) if files)
    found = []
    for literal in JS_PATCH.findall(code):
        try:
            patch = json.loads(literal)
        except ValueError:
            continue
        if isinstance(patch, str) and patch_files(patch):
            found.append(patch_files(patch))
    return tuple(found)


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


def payloads(entries: Iterable[Mapping[str, Any]]) -> list[tuple[Mapping[str, Any], int | None]]:
    """The payloads of <entries> and their times, in their order."""
    found = []
    for entry in entries:
        payload = entry.get("payload")
        if isinstance(payload, Mapping):
            found.append((payload, epoch_ms(entry.get("timestamp"))))
    return found


def pending_calls(entries: Iterable[tuple[Mapping[str, Any], int | None]]) -> tuple[Pending, ...]:
    """The tool calls among <entries> (a turn's payloads and times, last first) with no output after them,
    last first."""
    answered: set[str] = set()
    pending = []
    for payload, at in entries:
        call_id = payload.get("call_id")
        if not isinstance(call_id, str) or not call_id:
            continue
        if payload.get("type") in OUTPUTS:
            answered.add(call_id)
        elif payload.get("type") in CALLS and call_id not in answered:
            question = codex_questions.plan_call(payload, call_id, at)
            pending.append(Pending(call_id, at, call_commands(payload), call_patches(payload), question))
    return tuple(pending)


def read_turn(rollout: Path) -> Turn:
    """What <rollout>'s running turn waits for; nothing when it cannot be read."""
    try:
        entries = payloads(turn_entries(rollout))
    except OSError:
        return Turn()
    pending = pending_calls(entries)
    asked = tuple(call.question for call in pending if call.question)
    return Turn(pending, asked + codex_questions.asked_aside(entries))


def unanswered(rollout: Path) -> tuple[Pending, ...]:
    """The calls of <rollout>'s running turn with no output yet; none when it cannot be read."""
    return read_turn(rollout).pending


def last_line(lines: list[str], matches: Callable[[str], bool]) -> int | None:
    """The index of the last of <lines> that, stripped, <matches>; None when none does."""
    return next((n for n in range(len(lines) - 1, -1, -1) if matches(lines[n].strip())), None)


def dialog_rows(screen: str) -> tuple[str, list[str], list[str]] | None:
    """The last approval dialog on <screen>, read bottom up from its footer: its question (the nearest "Would
    you like to ..." above its highlighted first choice: Codex asks to run a command, make edits, grant
    permissions and more in the same frame), the lines from there to that choice, and the choices with the
    footer; None when the screen ends in no such dialog."""
    lines = [plain(line) for line in screen.rstrip().splitlines()]
    if not lines or lines[-1].strip() != FOOTER:
        return None
    yes = last_line(lines, lambda line: YES_ROW.match(line) is not None)
    if yes is None:
        return None
    asks = last_line(lines[:yes], lambda line: line.startswith(DIALOG_START))
    if asks is None:
        return None
    return lines[asks].strip(), lines[asks + 1 : yes], lines[yes:]


def shown_command(screen: str) -> str | None:
    """The command <screen>'s dialog asks about, whitespace taken out (the screen wraps it): what follows the
    last "$ " the dialog starts a line with, ready for its keys (the first choice highlighted, the third
    Esc's, the footer last); None otherwise."""
    rows = dialog_rows(screen)
    if rows is None:
        return None
    question, head, choices = rows
    if question != DIALOG_QUESTION or not any(NO_ROW.match(line) for line in choices):
        return None
    starts = [n for n, line in enumerate(head) if line.strip().startswith(COMMAND_MARK + " ")]
    if not starts:
        return None
    return squeezed("\n".join(head[starts[0] :]))[len(COMMAND_MARK) :] or None


def head_command(head: Iterable[str]) -> str | None:
    """The command a dialog's <head> shows, on one line: from its "$ " row on; None when it has none."""
    rows = [line.strip() for line in head if line.strip()]
    start = next((n for n, row in enumerate(rows) if row.startswith(COMMAND_MARK + " ")), None)
    return " ".join(rows[start:]).removeprefix(COMMAND_MARK).strip() if start is not None else None


def permission_asks(screen: str) -> str | None:
    """What the approval dialog open on <screen> asks about, on one line: its command, the files of its edits,
    or its question for any other; None with no such dialog. Each pane is read on its own, as a sidebar may be
    beside the conversation's."""
    rows = next((rows for pane in pane_screens(screen) if (rows := dialog_rows(pane))), None)
    if rows is None:
        return None
    question, head, _choices = rows
    if question == EDITS_QUESTION and (files := destinations(head)):
        return f"edits to {', '.join(files)}"
    return (head_command(head) if question == DIALOG_QUESTION else None) or question


def shown_edits(screen: str) -> tuple[str, ...] | None:
    """The files <screen>'s edits dialog names, ready for its keys; None when it shows no such dialog."""
    rows = dialog_rows(screen)
    if rows is None:
        return None
    question, head, choices = rows
    if question != EDITS_QUESTION or not any(NO_ROW.match(line) for line in choices):
        return None
    return destinations(head) or None


def destinations(head: list[str]) -> tuple[str, ...]:
    """The files an edits dialog's "Destination: " lines name, each joined again where the screen wrapped it
    (a line under one that is neither blank nor another field)."""
    files: list[str] = []
    within = False
    for line in (line.strip() for line in head):
        if line.startswith(DESTINATION):
            files.append(line[len(DESTINATION) :])
            within = True
        elif within and line and not FIELD.match(line):
            files[-1] += line
        else:
            within = False
    return tuple(files)


def edits_asked(screen: str, pending: Iterable[Pending]) -> tuple[Pending, tuple[str, ...]] | None:
    """The unanswered call <screen>'s edits dialog asks about, and the files the dialog shows: the one call
    that applies a patch, or of several the one whose patch names exactly those files (a patch's path can be
    relative, the dialog's are not); None otherwise. The phone only shows these files, never answers them."""
    shown = shown_edits(screen)
    if not shown:
        return None
    patching = [call for call in pending if call.patches]
    if len(patching) > 1:
        patching = [call for call in patching if any(set(files) == set(shown) for files in call.patches)]
    return (patching[0], shown) if len(patching) == 1 else None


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


def edits_fields(call: Pending, files: tuple[str, ...]) -> dict[str, Any]:
    """What the window's record says of the edits its dialog asks about: the files, never the changes."""
    key = ask_key(call.call_id, "\x00".join(files))
    return {"askedCall": call.call_id, "askedEdits": list(files), "askedKey": key}


def question_shown(question: Question, screen: str) -> bool:
    """Whether <screen> shows <question> waiting: its panel, or, for one asked aside, its closed line too."""
    lines = codex_questions.screen_lines(screen, plain)
    title, options = question.title, question.options
    if codex_questions.panel_shows(lines, title, options, question.aside):
        return True
    return question.aside and codex_questions.closed_shows(lines, title, options)


def question_fields(question: Question) -> dict[str, Any]:
    """What the window's record says of the question it asks."""
    asked = {"title": question.title, "options": list(question.options), "details": list(question.details)}
    return {
        "askedCall": question.call_id,
        "askedQuestion": {**asked, "aside": question.aside},
        "askedKey": ask_key(question.call_id, question.title),
    }


def asked_fields(screen: str, turn: Turn) -> dict[str, Any]:
    """What the window's record names of what <screen> asks, read in each of its panes (a sidebar beside the
    conversation, lib/codex_panes.py) until one shows it: the record says what Codex asks whichever pane has
    the keys, and the phone's answer checks that before every key (`screen_shows`, `ready_for`)."""
    return next((fields for pane in pane_screens(screen) if (fields := pane_asks(pane, turn))), {})


def pane_asks(screen: str, turn: Turn) -> dict[str, Any]:
    """What one pane (<screen>) asks: a command, edits or a question, each only when exactly one of the
    turn's calls or questions is the one it shows; nothing otherwise."""
    command = asked(screen, turn.pending)
    if command:
        return record_fields(*command)
    edits = edits_asked(screen, turn.pending)
    if edits:
        return edits_fields(*edits)
    shown = [question for question in turn.questions if question_shown(question, screen)]
    return question_fields(shown[0]) if len(shown) == 1 else {}


def read_ask(agent: Mapping[str, Any], _state: Path, window: str) -> Ask | None:
    """What a waiting Codex window asks: the command its record names (one the phone shows whole), else a
    dialog answered at the Mac."""
    if agent.get("status") != "waiting":
        return None
    since = stamp(agent.get("statusUpdatedAt")) or datetime.now(UTC)
    key = agent.get("askedKey")
    asked = asked_ask(agent, key, window, since) if isinstance(key, str) else None
    return asked or waits_ask(agent.get("statusUpdatedAt"), window, since)


def asked_ask(agent: Mapping[str, Any], key: str, window: str, since: datetime) -> Ask | None:
    """The ask the record names under <key>: a command the phone shows whole, edits, or a question."""
    command = agent.get("askedCommand")
    if isinstance(command, str) and showable(command) and len(command) <= BODY_CHARS:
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
    edits = agent.get("askedEdits")
    if isinstance(edits, list) and edits and all(isinstance(f, str) for f in edits):
        return edits_ask(window, key, tuple(edits), since)
    question = recorded_question(agent.get("askedQuestion"))
    return question_ask(window, key, question, since) if question else None


def waits_ask(ms: Any, window: str, since: datetime) -> Ask:
    """A dialog answered at the Mac: the window waits on something bosun does not read whole."""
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


def edits_ask(window: str, key: str, files: tuple[str, ...], since: datetime) -> Ask:
    """Codex's dialog about edits: a permission whose card names the files, which the phone never answers
    (decided 2026-12-16, as Claude Code's Edit: its dialog shows the files, not the changes)."""
    return Ask(
        key=key,
        kind="permission",
        tool=EDITS_TOOL,
        title=EDITS_TITLE.format(window=window),
        body=redact("\n".join(files))[:BODY_CHARS],
        options=(),
        yes=YES_LABEL,
        no=NO_LABEL,
        recommended=None,
        takes_text=False,
        effect=EDITS_AT_THE_MAC,
        started=since,
    )


def strings(value: object) -> tuple[str, ...] | None:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        return None
    return tuple(value)


def recorded_question(value: object) -> Question | None:
    """The question a window's record names (`askedQuestion`); None when it names none whole."""
    if not isinstance(value, Mapping):
        return None
    title, options, details = value.get("title"), strings(value.get("options")), strings(value.get("details"))
    if not isinstance(title, str) or not options or details is None:
        return None
    return Question("", None, title, options, details, aside=value.get("aside") is True)


def question_ask(window: str, key: str, question: Question, since: datetime) -> Ask:
    """Codex's question, its options the labels Codex numbers in its panel: answered from the phone when it
    shows them whole (verifiable), else at the Mac."""
    return Ask(
        key=key,
        kind="question",
        tool=ASIDE_TOOL if question.aside else QUESTION_TOOL,
        title=question.title,
        body="\n".join(question.details),
        options=question.options,
        yes=None,
        no=None,
        recommended=None,
        takes_text=False,
        effect=QUESTION_EFFECT.format(window=window),
        started=since,
    )


def why_at_mac(ask: Ask) -> str:
    return EDITS_AT_THE_MAC if ask.tool == EDITS_TOOL else AT_THE_MAC


def is_command(ask: Ask) -> bool:
    return ask.kind == "permission" and ask.tool == TOOL and ask.key.startswith(KEY_PREFIX)


def is_question(ask: Ask) -> bool:
    ours = ask.tool in (QUESTION_TOOL, ASIDE_TOOL) and ask.key.startswith(KEY_PREFIX)
    return ask.kind == "question" and ours


def ask_question(ask: Ask) -> Question:
    return Question(ask.key, None, ask.title, ask.options, aside=ask.tool == ASIDE_TOOL)


def screen_shows(ask: Ask, screen: str) -> bool:
    """Whether the window (<screen>, a capture of its tmux pane) still shows <ask> where a key would reach it:
    in a pane of Codex's that has the keys (lib/codex_panes.py: beside a sidebar, only while the sidebar says
    at its foot that it does not have them, or a key would go there)."""
    return shown_with_keys(screen, lambda pane: pane_shows(ask, pane), aside_panel_open)


def pane_shows(ask: Ask, screen: str) -> bool:
    """Whether one pane (<screen>) shows <ask>, ready for its keys: Codex's dialog ending in its command, the
    first choice highlighted; or its question, in its panel or (asked aside) closed."""
    if is_question(ask):
        return question_shown(ask_question(ask), screen)
    shown = shown_command(screen)
    if not is_command(ask) or not shown:
        return False
    return (COMMAND_MARK + shown).endswith(COMMAND_MARK + squeezed(ask.body))


def ready_for(ask: Ask, screen: str, key: str) -> bool:
    """Whether <screen> is ready for <key> of <ask>'s answer, in a pane of Codex's that has the keys (as
    `screen_shows`)."""
    return shown_with_keys(screen, lambda pane: pane_ready(ask, pane, key), aside_panel_open)


def aside_panel_open(screen: str) -> bool:
    """Whether the pane (<screen>) ends in the default mode's question panel, which takes the keys from a
    sidebar beside it, the sidebar's hint gone (a live 0.179; lib/codex_panes.py). Codex's dialog and Plan
    mode's panel were only seen over the whole screen, the sidebar hidden, so they are not counted."""
    lines = codex_questions.screen_lines(screen, plain)
    return bool(lines) and codex_questions.ASIDE_FOOTER in lines[-1]


def pane_ready(ask: Ask, screen: str, key: str) -> bool:
    """Whether one pane (<screen>) is ready for <key> of <ask>'s answer: a question asked aside closed before
    the key that opens it, and its panel before its digit (a digit typed anywhere else would go into Codex's
    input box)."""
    if not is_question(ask):
        return pane_shows(ask, screen)
    lines = codex_questions.screen_lines(screen, plain)
    if ask.tool == ASIDE_TOOL and key == codex_questions.OPEN_KEY:
        return codex_questions.closed_shows(lines, ask.title, ask.options)
    return codex_questions.panel_shows(lines, ask.title, ask.options, ask.tool == ASIDE_TOOL)


def verifiable(ask: Ask) -> bool:
    """Whether the phone may answer <ask> by keys: Codex's dialog about a command it shows whole, or its
    question with options it has a key for, every word of it as Codex shows it (nothing redacted)."""
    if is_question(ask):
        words = (ask.title, *ask.options)
        return len(ask.options) <= codex_questions.DIGITS and all(redact(word) == word for word in words)
    return is_command(ask) and showable(ask.body) and len(ask.body) <= BODY_CHARS


def no_watch(_state: Path) -> tuple[Path, ...]:
    """None: Codex writes nothing while it asks (its session file stops at the call), so the relay finds the
    dialog at its next timed report."""
    return ()


KEYS = AnswerKeys(
    yes=("Enter",), no=("Escape",), text_pick=(), text_submit=(), question=codex_questions.digit_keys
)
ASIDE_KEYS = replace(KEYS, question=lambda n: (codex_questions.OPEN_KEY, *codex_questions.digit_keys(n)))


def keys_for(ask: Ask) -> AnswerKeys:
    """A question asked aside opens with shift-left before its digit; every other ask has KEYS."""
    return ASIDE_KEYS if ask.tool == ASIDE_TOOL else KEYS


READER = AskReader(
    read=read_ask,
    watch=no_watch,
    keys=KEYS,
    shows=screen_shows,
    verifiable=verifiable,
    why_at_mac=why_at_mac,
    keys_for=keys_for,
    ready=ready_for,
)
