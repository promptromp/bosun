"""What a waiting Claude Code window asks, read from its transcript and bosun's signals (pure; design:
docs/design/phone-relay.md, "What counts as which kind"; the plan's facts: docs/plans/phone-relay-mac.md,
"What depends on the live facts").

Every ask fails closed to a `dialog`, which only the Mac answers:

- `permission`: the newest asking signal of this wait is a PermissionRequest of the window's own (no
  `agent`: a subagent's prompt stays a dialog), and the call it asks about is the one it names, or else the
  newest unresolved call, whose tool and input are a check, never the selector (an earlier, answered call
  can have the same input: on 2.1.332 matching by input took q-digit's call for q-arrows'). The
  `permission_prompt` Notification that follows a request (about 6 s later on 2.1.332) is passed over for
  the request behind it.
- `question`: an AskUserQuestion call with one question, 2 to 6 options as the phone's `Choice` keeps
  them, and no multiSelect. AskUserQuestion fires a PermissionRequest of its own, so it is classed before a
  permission, and is never one.
- `dialog`: anything else that waits. Its key is the newest unresolved call's id, else `wait-<ms>` from
  when the wait began (the record's statusUpdatedAt, stable through a wait on 2.1.332), so one wait keeps
  one key.

The wait's signals are those from 30 s before the record says it began (the hook can land first), never
back past the turn's last Stop, StopFailure or SessionStart. The candidates are the calls still pending
(`pending_calls`): the transcript's, and those the async PreToolUse hook recorded with no PostToolUse yet,
since the transcript can lag the prompt (4 of 9 prompts on 2.1.332). Matching a request to its call is one
function, `pick_call`, over them: the newest, its tool and input a check. A known limit: when the PreToolUse
line itself lands more than 5 s after the prompt and the transcript still lags, a dialog's key moves from
`wait-<ms>` to the call's id.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import signals
from agent_files import (
    OWN_DIALOG,
    START_SCREEN,
    STARTED_OUTSIDE,
    STARTED_OUTSIDE_BODY,
    Ask,
    CallEnd,
    PendingCall,
)
from redact import redact
from screen_text import NBSP, OTHER_ESCAPES, SGR, is_rule


ASK_USER_TOOL = "AskUserQuestion"
FRESH_WAIT = timedelta(seconds=5)  # with no call yet, a shorter wait is left out: its signal may still come
BODY_CHARS = 600
COMMAND_CHARS = (
    10_000  # a longer command than a body, shown whole on the phone up to this; longer: at the Mac
)
EFFECT_CHARS = 300
MIN_OPTIONS, MAX_OPTIONS = 2, 6  # the phone's Choice
RECOMMENDED = re.compile(r"\s*\(Recommended\)$")
ELLIPSIS = "…"
TURN_BOUNDARIES = (signals.STOP, signals.STOP_FAILURE, signals.SESSION_START)
REQUEST_NOTIFICATION = "permission_prompt"  # the Notification that follows a PermissionRequest

# Recorded on Claude Code 2.1.332 (tests/fixtures/claude/prompts/2.1.332/facts.json, held by tests): the
# permission's rows "1. Yes" and "4. No", and "no, with text" as 4 then the text sent as a new prompt.
PERMISSION_YES_LABEL = "Yes"
PERMISSION_NO_LABEL = "No"
PERMISSION_TAKES_TEXT = True
# The keys that answer it (tmux key names): 1 runs the call, Esc refuses it, and 4 refuses it before a text,
# which is then sent as a new prompt of its own (pasted and Enter, as `bosun send` does), never typed into the
# dialog: the dialog has no row to tell Claude, and 4 closes it at once.
PERMISSION_YES = ("1",)
PERMISSION_NO = ("Escape",)
PERMISSION_TEXT = ("4",)
# What the pane shows while it asks: the permission's question, its first row and the "No" row, and the
# row after a question's options (each line read without its escapes and the mark of the selected row). A
# screen without them is not the prompt, whatever Claude Code's version: an answer is never keyed into it.
PERMISSION_MARKERS = (
    "Do you want to proceed?",
    f"{PERMISSION_YES[0]}. {PERMISSION_YES_LABEL}",
    f"{PERMISSION_TEXT[0]}. {PERMISSION_NO_LABEL}",  # the row PERMISSION_TEXT picks
)
PERMISSION_START = "Do you want to "  # every permission dialog's question, whatever its tool
PERMISSION_FIRST_ROW = re.compile(r"^1\. Yes\b")
PERMISSION_NO_ROW = re.compile(r"^\d\. No\b")
QUESTION_OTHER_ROW = "Type something."
COMMAND_RULE = "\u254c"  # the dashed rule above and below a permission's command
REDACTED = re.compile(r"<(?:redacted|key|aws-key|token|jwt|email)>")  # lib/redact.py's placeholders
SELECTED = "\u276f"  # the mark before the selected row

# A permission's title and effect by tool: (title, effect), with {window}, {path}, {url} and {where} filled
# in. The title says plainly that the window asks to do something, and what: a card that read "Read in phone"
# and a bare path was taken for a stray task. {where} is WHERE_OUTSIDE when the file is known to be outside
# the window's folder (file_where), which is why Claude Code asks before a read.
PERMISSION_TEXTS = {
    "Bash": ("{window} wants to run a command", "Runs this command in {window}'s folder, once."),
    "Edit": ("{window} wants to change a file{where}", "Changes {path}, once."),
    "Write": ("{window} wants to change a file{where}", "Changes {path}, once."),
    "NotebookEdit": ("{window} wants to change a notebook{where}", ""),
    "Read": ("{window} wants to read a file{where}", ""),
    "Glob": ("{window} wants to list files{where}", ""),
    "Grep": ("{window} wants to search files{where}", ""),
    "WebFetch": ("{window} wants to fetch a page", "Fetches {url}, once."),
    "WebSearch": ("{window} wants to search the web", ""),
}
MCP_TEXTS = ("{window} wants to use {server}", "Calls {tool} on {server}, once.")
OTHER_TEXTS = ("{window} wants to use {tool}", "")
WHERE_OUTSIDE = " outside its folder"
PATH_FIELDS = ("file_path", "notebook_path", "path")  # where a file tool's input names its file or folder
WORKTREES_SUFFIX = ".worktrees"  # the window's worktrees folder beside it (worktrees_folder, lib/common.sh)

# Why only the Mac answers a permission the phone may not (AskReader.why_at_mac): the phone's card shows it in
# place of what answering does, so that it reads as a permission and says why it waits for the Mac.
WHY_TOOL = (
    "Claude Code asks your permission for this {tool}. Only the Mac can answer it: the phone answers only a"
    " command's prompt, which bosun checks on the Mac's screen before it presses a key, and it cannot check"
    " this kind."
)
WHY_COMMAND = (
    "Claude Code asks your permission to run this command. Only the Mac can answer it: part of it is cut or"
    " hidden here, so bosun cannot check on the Mac's screen that the prompt is this one."
)
WHY_LONG_COMMAND = (
    "Claude Code asks your permission to run this command. Only the Mac can answer it now: a command this"
    " long is answered from the phone only while bosun's hook waits at its prompt, and it does not."
)
WHY_DIALOG = "Answer it at the Mac."


def cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + ELLIPSIS


def choice_clean(label: str) -> str:
    """A label as the phone's Choice.clean keeps it: `|` as `/`, trimmed, at most 40 characters."""
    return label.replace("|", "/").strip()[:40]


# ---- the transcript ---------------------------------------------------------------------------


def blocks(entry: Mapping[str, Any], kind: str) -> list[Mapping[str, Any]]:
    content = (entry.get("message") or {}).get("content")
    return (
        [b for b in content if isinstance(b, Mapping) and b.get("type") == kind]
        if isinstance(content, list)
        else []
    )


def entry_at(entry: Mapping[str, Any]) -> datetime | None:
    try:
        return datetime.fromisoformat(str(entry.get("timestamp")))
    except ValueError:
        return None


def pending(entry: Mapping[str, Any]) -> list[PendingCall]:
    """The tool calls an assistant entry makes."""
    at = entry_at(entry) if entry.get("type") == "assistant" else None
    if at is None:
        return []
    uses = blocks(entry, "tool_use")
    inputs = [use.get("input") for use in uses]
    return [
        PendingCall(
            str(use.get("id")), str(use.get("name") or ""), given if isinstance(given, Mapping) else {}, at
        )
        for use, given in zip(uses, inputs, strict=True)
    ]


def transcript_calls(entries: Iterable[Mapping[str, Any]]) -> tuple[list[PendingCall], set[str]]:
    """The main transcript's tool calls with no result after them, oldest first, and the ids of those with one
    (a subagent's calls are on its sidechain)."""
    calls: dict[str, PendingCall] = {}
    done: set[str] = set()
    for entry in entries:
        if entry.get("isSidechain"):
            continue
        for result in blocks(entry, "tool_result") if entry.get("type") == "user" else []:
            done.add(str(result.get("tool_use_id")))
            calls.pop(str(result.get("tool_use_id")), None)
        calls.update((call.id, call) for call in pending(entry) if call.id not in done)
    return list(calls.values()), done


def unresolved_calls(entries: Iterable[Mapping[str, Any]]) -> list[PendingCall]:
    """The main transcript's tool calls with no result after them, oldest first."""
    return transcript_calls(entries)[0]


# ---- the signals ------------------------------------------------------------------------------


def signal_at(entry: Mapping[str, Any]) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(entry.get("at")))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.astimezone()


def window_call_lines(found: signals.Signals) -> list[dict[str, Any]]:
    """The window's own tool-call lines this turn, newest first (a subagent's, with agent_id, are never the
    window's)."""
    lines = []
    for entry in found.entries:  # newest first, back to the turn's start
        if entry.get("event") in TURN_BOUNDARIES:
            break
        if entry.get("event") in signals.TOOL_EVENTS and entry.get("tool_use_id") and not entry.get("agent"):
            lines.append(entry)
    return lines


def hook_calls(found: signals.Signals) -> tuple[list[PendingCall], set[str]]:
    """The window's own calls this turn that the PreToolUse hook told of with no PostToolUse yet, oldest
    first, and the ids of those that ended."""
    started: list[PendingCall] = []
    ended: set[str] = set()
    for entry in window_call_lines(found):
        call_id, at = str(entry["tool_use_id"]), signal_at(entry)
        if entry["event"] != signals.PRE_TOOL_USE:
            ended.add(call_id)
        elif at is not None:
            started.append(
                PendingCall(call_id, str(entry.get("kind") or ""), {}, at, str(entry.get("detail") or ""))
            )
    # The async hooks may land out of order: a fast call's PostToolUse line before its PreToolUse.
    return [call for call in started[::-1] if call.id not in ended], ended


def pending_calls(entries: Iterable[Mapping[str, Any]], found: signals.Signals) -> list[PendingCall]:
    """The window's calls still pending, oldest first: the transcript's, and the ones the PreToolUse hook told
    of while the transcript lags. A call either side has seen end is left out (a refused call gets a result in
    the transcript but no PostToolUse); one both have keeps the transcript's input."""
    transcript, answered = transcript_calls(entries)
    hooked, ended = hook_calls(found)
    known = {call.id for call in transcript}
    merged = [c for c in transcript if c.id not in ended]
    merged += [c for c in hooked if c.id not in known and c.id not in answered]
    return sorted(merged, key=lambda call: call.at)


def call_detail(call: PendingCall) -> str:
    """What the call asks to run or touch, as a signal line says it."""
    return call.detail if call.detail is not None else signals.asked(call.input)


def is_asking(entry: Mapping[str, Any]) -> bool:
    event = entry.get("event")
    return event == signals.PERMISSION_REQUEST or (
        event == signals.NOTIFICATION and entry.get("kind") in signals.ASKING
    )


def wait_signals(found: signals.Signals, waiting_since: datetime | None) -> list[dict[str, Any]]:
    """The asking signals of this wait, newest first: back to 30 s before it began, never past the turn's
    end."""
    lower = waiting_since - signals.WAITING_SLACK if waiting_since else None
    asking = []
    for entry in found.entries:
        if entry.get("event") in TURN_BOUNDARIES:
            break
        at = signal_at(entry)
        if lower is not None and (at is None or at < lower):
            break
        if is_asking(entry):
            asking.append(entry)
    return asking


def deciding(asking: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """The newest asking signal, passing over a request's own Notification for the request behind it."""
    later = (
        e
        for e in asking
        if not (e["event"] == signals.NOTIFICATION and e.get("kind") == REQUEST_NOTIFICATION)
    )
    return next(later, asking[0] if asking else None)


def pick_call(candidates: Sequence[PendingCall], request: Mapping[str, Any]) -> PendingCall | None:
    """The call a PermissionRequest asks about, of <candidates> (oldest first): the one it names, else the
    newest; its tool and input are checked against the request's, never used to choose."""
    named = request.get("tool_use_id")
    chosen = (
        next((c for c in candidates if c.id == named), None)
        if named
        else (candidates[-1] if candidates else None)
    )
    if chosen is None or chosen.tool != request.get("kind"):
        return None
    return chosen if call_detail(chosen) == str(request.get("detail") or "") else None


def asked_call(unresolved: Sequence[PendingCall], asking: Sequence[dict[str, Any]]) -> PendingCall | None:
    """The call a permission or question is about, or None for a dialog."""
    request = deciding(asking)
    if request is None:  # no signal: only a question can be read from the transcript alone
        newest = unresolved[-1] if unresolved else None
        return newest if newest and newest.tool == ASK_USER_TOOL else None
    if request["event"] != signals.PERMISSION_REQUEST or request.get("agent"):
        return None
    return pick_call(unresolved, request)


# ---- the kinds --------------------------------------------------------------------------------


def call_field(call: PendingCall, name: str) -> str:
    """A field of the call's input, redacted; for a call only a hook told of, what its line kept (the file of
    an Edit or Write, a WebFetch's URL: the first of ASK_FIELDS they have)."""
    return redact(str(call.input.get(name) or "")) if call.detail is None else call.detail


def inside(path: str, folder: str) -> bool:
    """Whether <path> is <folder>, in it, or in its worktrees folder, by path components (normalized, never
    resolved: this module reads no files)."""
    here, root = Path(os.path.normpath(path)), Path(os.path.normpath(folder))
    return here.is_relative_to(root) or here.is_relative_to(root.with_name(root.name + WORKTREES_SUFFIX))


def file_where(call: PendingCall, folder: str) -> str:
    """WHERE_OUTSIDE when the file or folder <call> names is known to be outside the window's <folder> (its
    own working directory): an absolute path read from the transcript, never a hook's short redacted line;
    else "", which says nothing either way."""
    raw = next((call.input[f] for f in PATH_FIELDS if call.input.get(f)), None)
    if call.detail is not None or not folder or not isinstance(raw, str) or not os.path.isabs(raw):
        return ""
    return "" if inside(raw, folder) else WHERE_OUTSIDE


def permission_texts(window: str, call: PendingCall, folder: str = "") -> tuple[str, str]:
    parts = call.tool.split("__", 2)  # mcp__<server>__<tool>
    mcp = len(parts) == len(("mcp", "server", "tool")) and parts[0] == "mcp" and all(parts)
    title, effect = MCP_TEXTS if mcp else PERMISSION_TEXTS.get(call.tool, OTHER_TEXTS)
    fields = {
        "window": window,
        "tool": parts[2] if mcp else call.tool,
        "server": parts[1] if mcp else "",
        "path": call_field(call, "file_path"),
        "url": call_field(call, "url"),
        "where": file_where(call, folder),
    }
    return title.format(**fields), cut(effect.format(**fields), EFFECT_CHARS)


def asked_text(call: PendingCall) -> str:
    """What the call asks to run or touch, in full where the transcript has it, redacted."""
    if call.detail is not None:
        return call.detail
    return redact(next((str(call.input[f]) for f in signals.ASK_FIELDS if call.input.get(f)), ""))


def whole_command(call: PendingCall) -> str:
    """A Bash call's command when its body is cut and the phone may still show all of it: read from the
    transcript (never a hook's short line), nothing in it redacted, at most COMMAND_CHARS; "" otherwise."""
    raw = call.input.get("command") if call.tool in VERIFIED_TOOLS and call.detail is None else None
    if not isinstance(raw, str) or not BODY_CHARS < len(raw) <= COMMAND_CHARS or redact(raw) != raw:
        return ""
    return raw


def permission_ask(window: str, call: PendingCall, started: datetime, folder: str = "") -> Ask:
    title, effect = permission_texts(window, call, folder)
    return Ask(
        key=call.id,
        kind="permission",
        tool=call.tool,
        title=title,
        body=cut(asked_text(call), BODY_CHARS),
        command=whole_command(call),
        options=(),
        yes=PERMISSION_YES_LABEL,
        no=PERMISSION_NO_LABEL,
        recommended=None,
        takes_text=PERMISSION_TAKES_TEXT,
        effect=effect,
        started=started,
    )


def one_question(tool_input: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The call's question, if it has exactly one, single-choice, with 2 to 6 options."""
    questions = tool_input.get("questions")
    if not (isinstance(questions, list) and len(questions) == 1 and isinstance(questions[0], Mapping)):
        return None
    question = questions[0]
    options = question.get("options")
    if question.get("multiSelect") or not isinstance(question.get("question"), str):
        return None
    if not (isinstance(options, list) and MIN_OPTIONS <= len(options) <= MAX_OPTIONS):
        return None
    return question if all(isinstance(o, Mapping) for o in options) else None


def question_labels(options: Sequence[Mapping[str, Any]]) -> tuple[tuple[str, ...], int | None] | None:
    """A question's labels with " (Recommended)" taken off, and the one it marks (1-based; None for none or
    several); None when a label would be empty on the phone, which drops it and shifts the positions after, or
    two are the same, which an answer by label could not tell apart."""
    raw = [redact(str(option.get("label") or "")) for option in options]
    labels = tuple(RECOMMENDED.sub("", label) for label in raw)
    if not all(choice_clean(label) for label in labels) or len(set(labels)) < len(labels):
        return None
    marked = [n for n, label in enumerate(raw, 1) if RECOMMENDED.search(label)]
    return labels, (marked[0] if len(marked) == 1 else None)


def question_ask(window: str, call: PendingCall, started: datetime) -> Ask | None:
    question = one_question(call.input)
    labelled = question_labels(question["options"]) if question else None
    if question is None or labelled is None:
        return None
    descriptions = (redact(str(option.get("description") or "")) for option in question["options"])
    return Ask(
        key=call.id,
        kind="question",
        tool=call.tool,
        title=cut(redact(str(question["question"])), BODY_CHARS),
        body=cut("\n".join(descriptions), BODY_CHARS),
        options=labelled[0],
        yes=None,
        no=None,
        recommended=labelled[1],
        takes_text=False,
        effect=f"Answers {window}'s question.",
        started=started,
    )


# ---- how a prompt was answered, once it closed ---------------------------------------------------------
# Recorded on 2.1.332 (tests/fixtures/claude/prompts/2.1.332/payloads): the call's result entry says it. An
# answered question has `toolUseResult.answers` (question -> the label picked, or the words typed); a refused
# call has `toolUseResult` REJECTED_RESULT; an allowed one a `permissionDecision` accepted with a "user_*"
# source ("user_temporary": once). A "config" source is a settings rule, no person: no answer.

REJECTED_RESULT = "User rejected tool use"
PERSON_SOURCE = "user_"
HOOK_SOURCE = (
    "hook"  # a PermissionRequest hook's answer, such as bosun's from the phone (lib/claude_bridge.py)
)
ANSWER_CHARS = 60  # as the phone's card line (lib/phone_settled.py's ANSWER_MAX)


def result_entry(entries: Iterable[Mapping[str, Any]], key: str) -> Mapping[str, Any] | None:
    """The main transcript's entry holding the result of call <key>, if it has landed."""
    for entry in entries:
        if entry.get("type") != "user" or entry.get("isSidechain"):
            continue
        if any(str(result.get("tool_use_id")) == key for result in blocks(entry, "tool_result")):
            return entry
    return None


def picked(used: Mapping[str, Any]) -> str | None:
    """A question's one answer: the label without " (Recommended)", or my words, redacted and cut."""
    answers = used.get("answers")
    values = list(answers.values()) if isinstance(answers, Mapping) else []
    if len(values) != 1 or not isinstance(values[0], str):
        return None
    words = redact(RECOMMENDED.sub("", values[0])).strip()
    return cut(words, ANSWER_CHARS) if words else None


def call_end(entries: Sequence[Mapping[str, Any]], key: str) -> CallEnd | None:
    """How a person answered the prompt about call <key> (<entries>: the transcript, oldest first), or None
    while its result has not landed, or when the result shows no person's answer."""
    entry = result_entry(entries, key)
    at = entry_at(entry) if entry else None
    if entry is None or at is None:
        return None
    if any(c.id == key and c.tool == ASK_USER_TOOL for e in entries for c in pending(e)):
        return question_end(entry, at)
    if entry.get("toolUseResult") == REJECTED_RESULT:
        return CallEnd("Denied", at)
    return allowed_end(accepted_from(entry), at)


def allowed_end(source: str, at: datetime) -> CallEnd | None:
    """Allowed, by a key at the prompt or by a hook; None for a settings rule or no allow."""
    if source == HOOK_SOURCE:
        return CallEnd("Allowed", at, hook=True)
    return CallEnd("Allowed", at) if source.startswith(PERSON_SOURCE) else None


def question_end(entry: Mapping[str, Any], at: datetime) -> CallEnd | None:
    """How a question was answered: the option or my words, or Dismissed when refused."""
    used = entry.get("toolUseResult")
    if used == REJECTED_RESULT:
        return CallEnd("Dismissed", at)
    words = picked(used) if isinstance(used, Mapping) else None
    return CallEnd(words, at, choice=True) if words else None


def accepted_from(entry: Mapping[str, Any]) -> str:
    """Who allowed a call, by its result entry: a `user_*` source (a key at the prompt), `hook` or `config` (a
    settings rule); "" when it was not allowed there."""
    decision = entry.get("permissionDecision")
    if not isinstance(decision, Mapping) or decision.get("decision") != "accept":
        return ""
    return str(decision.get("source") or "")


def question_keys(position: int) -> tuple[str, ...]:
    """The keys that pick a question's option at <position> (1-based): its digit, which picks and submits at
    once (2.1.332's record: pick by digit). A question offers at most MAX_OPTIONS, so one digit each."""
    if not 1 <= position <= MAX_OPTIONS:
        raise ValueError(f"no option {position}: a question has 1 to {MAX_OPTIONS}")
    return (str(position),)


def screen_lines(screen_text: str) -> list[str]:
    """The pane's lines as read: no escapes, no selection mark, no surrounding blanks."""
    lines = (
        OTHER_ESCAPES.sub("", SGR.sub("", line)).replace(NBSP, " ").strip()
        for line in screen_text.splitlines()
    )
    return [line.removeprefix(SELECTED).strip() for line in lines]


def in_order(lines: Sequence[str], wanted: Sequence[Callable[[str], bool]]) -> bool:
    """Whether a line matching each of <wanted> is there, each below the one before."""
    at = 0
    for matches in wanted:
        at = next((n + 1 for n in range(at, len(lines)) if matches(lines[n])), -1)
        if at < 0:
            return False
    return True


def option_row(position: int, label: str) -> Callable[[str], bool]:
    row = f"{position}. {label}"
    return lambda line: line in (row, f"{row} (Recommended)")


GUTTERS = ("\u2502", "\u2503", "\u258e")  # a bar some versions draw before a question's lines (2.1.337: │)
MIN_TITLE_PREFIX = 12  # a cut or redacted title's shown part, below which it could be anyone's


def ungutter(line: str) -> str:
    """A line without the bar drawn before it, if any."""
    return line[1:].strip() if line.startswith(GUTTERS) else line


def words(text: str) -> str:
    return " ".join(text.split())


def title_text(title: str) -> tuple[str, bool] | None:
    """What of a title the screen must show, and whether that is all of it (False: a prefix, the title being
    cut or redacted); None when too little of it is left to tell it."""
    cut_at = [n for n in (title.find(ELLIPSIS), *(m.start() for m in REDACTED.finditer(title))) if n >= 0]
    if not cut_at:
        return words(title), True
    shown = words(title[: min(cut_at)])
    return (shown, False) if len(shown) >= MIN_TITLE_PREFIX else None


def title_at(lines: Sequence[str], title: str) -> int:
    """The index of the line after the question's title, or -1: its lines one block (no blank line inside),
    each without its bar, joined as the dialog wraps them (`joined`: a break at a word, the space gone),
    reading the title whole, or starting with its shown part when it was cut or redacted."""
    wanted = title_text(title)
    if wanted is None or not wanted[0]:
        return -1
    plain = [ungutter(line) for line in lines]
    starts = (
        n for n, line in enumerate(plain) if line and wanted[0].startswith(words(line)[:MIN_TITLE_PREFIX])
    )
    return next((end for end in (title_end(plain, n, *wanted) for n in starts) if end >= 0), -1)


def title_end(plain: Sequence[str], start: int, text: str, whole: bool) -> int:
    """The index of the line after a title read from <start>, within its block; -1 when it is not there."""
    block = start
    while block < len(plain) and plain[block]:
        block += 1
    for end in range(start + 1, block + 1):
        read = words(joined(plain[start:end]))
        if read == text or (not whole and read.startswith(text)):
            return end
    return -1


def last_index(lines: Sequence[str], wanted: str, before: int | None = None) -> int:
    """The index of the last line that is <wanted> (above <before>), or -1."""
    end = len(lines) if before is None else before
    return next((n for n in range(end - 1, -1, -1) if lines[n] == wanted), -1)


def joined(lines: Sequence[str]) -> str:
    """Lines as one: each stripped, the blank ones left out, joined by one space. The dialog wraps a long line
    at a word, the space it broke at gone (2.1.332's record: a wrapped prompt and a wrapped row), so a command
    and its wrapped rows join the same, and a newline in the command reads as one of those breaks."""
    return " ".join(line.strip() for line in lines if line.strip())


def shown_command(body: str) -> str | None:
    """A permission's body as its dialog shows it, joined (`joined`); None when it was cut or redacted, or is
    empty: then nothing on the pane can be told to be it."""
    if body.rstrip().endswith((ELLIPSIS, "...")) or REDACTED.search(body):
        return None
    return joined(body.splitlines()) or None


def command_in_dialog(lines: Sequence[str], command: str, asks: int) -> bool:
    """Whether <command> (shown_command's) is the command of the dialog that asks at <asks>: its box's lines
    between the first two dashed rules below its title line (the one under the rule above it), joined."""
    top = next((n for n in range(asks - 1, -1, -1) if is_rule(lines[n])), -1)
    box = lines[top + 2 : asks] if top >= 0 else []
    rules = [n for n, line in enumerate(box) if line.startswith(COMMAND_RULE)]
    return len(rules) >= len("()") and joined(box[rules[0] + 1 : rules[1]]) == command


def rows_are_permissions(rows: Sequence[str]) -> bool:
    """The recorded question and rows in order, the row after "4. No" no question's "Type something." row."""
    if not in_order(rows, [m.__eq__ for m in PERMISSION_MARKERS]):
        return False
    no_row = rows.index(PERMISSION_MARKERS[-1])
    after = next((line for line in rows[no_row + 1 :] if line), "")
    return not after.endswith(QUESTION_OTHER_ROW)


def permission_shows(lines: Sequence[str], body: str) -> bool:
    """A permission dialog showing the call's command (the body's first line, whole) and the recorded rows."""
    command = shown_command(body)
    asks = last_index(lines, PERMISSION_MARKERS[0])
    if command is None or asks < 0:
        return False
    return command_in_dialog(lines, command, asks) and rows_are_permissions(lines[asks:])


def permission_question(lines: Sequence[str]) -> int | None:
    """The index of the question of the permission dialog open on <lines>: "Do you want to ..." with "1. Yes",
    selected or not, right below it and a "No" row; None with no such dialog."""
    asks = next((n for n in range(len(lines) - 1, -1, -1) if lines[n].startswith(PERMISSION_START)), None)
    rows = [line for line in lines[asks + 1 :] if line] if asks is not None else []
    if not rows or not PERMISSION_FIRST_ROW.match(rows[0]):
        return None
    return asks if any(map(PERMISSION_NO_ROW.match, rows)) else None


def dialog_box(lines: Sequence[str], asks: int) -> list[str]:
    """What the dialog shows between the rule at its top and its question (at <asks>)."""
    top = next((n for n in range(asks - 1, -1, -1) if is_rule(lines[n])), asks)
    return [line for line in lines[top + 1 : asks] if line]


def permission_asks(screen_text: str) -> str | None:
    """What the permission dialog open on the pane asks about, on one line: its command (between the dashed
    rules), else the title of its box, or the question where it says what it is about ("Do you want to make
    this edit to notes.txt?"); None with no such dialog. By the screen alone, so also for a Claude bosun did
    not start, whose hooks tell nothing."""
    lines = screen_lines(screen_text)
    asks = permission_question(lines)
    if asks is None or lines[asks] != PERMISSION_MARKERS[0]:
        return None if asks is None else lines[asks]
    box = dialog_box(lines, asks)
    rules = [n for n, line in enumerate(box) if line.startswith(COMMAND_RULE)]
    shown = box[rules[0] + 1 : rules[1]] if len(rules) > 1 else box[:2]
    return joined(shown) or lines[asks]


VERIFIED_TOOLS = ("Bash",)  # the tools whose permission dialog was recorded: the command between dashed rules


def ask_verifiable(ask: Ask) -> bool:
    """Whether screen_shows can ever tell <ask> on the pane, so that the phone may answer it: a question, or a
    permission of a recorded tool whose body is whole. Any other ask is answered at the Mac (a dialog)."""
    if ask.kind == "question":
        return True
    return ask.kind == "permission" and ask.tool in VERIFIED_TOOLS and shown_command(ask.body) is not None


def ask_decidable(ask: Ask) -> bool:
    """Whether the phone may answer <ask> through the bridge alone (`bosun hook decide`): a permission of a
    recorded tool whose whole command it carries (whole_command), too long for its body. Never by keys: the
    screen check cannot tell a command that long, and phone_answer refuses keys for it."""
    return ask.kind == "permission" and ask.tool in VERIFIED_TOOLS and bool(ask.command)


def why_at_mac(ask: Ask) -> str:
    """Why only the Mac answers <ask>, one the phone may not (AskReader.answerable said no), by the same
    tests that decided it: a permission of a tool whose prompt bosun cannot check on the screen, a command
    whose body is cut or redacted, or a long command whose hook does not wait at it now."""
    if ask.kind != "permission":
        return WHY_DIALOG
    if ask.tool not in VERIFIED_TOOLS:
        return cut(WHY_TOOL.format(tool=ask.tool), EFFECT_CHARS)
    return WHY_LONG_COMMAND if ask_decidable(ask) else WHY_COMMAND


def screen_shows(ask: Ask, screen_text: str) -> bool:
    """Whether the pane (<screen_text>, a capture of it) still shows <ask>, by the recorded markers: for a
    permission its command, question, first row and the "No" row that 4 picks, for a question its title, each
    option's row and the row after them. A dialog has no keys, so it is never shown; neither is a screen
    after the answer."""
    lines = screen_lines(screen_text)
    if ask.kind == "permission":
        return permission_shows(lines, ask.body)
    if ask.kind == "question":
        rows = [option_row(n, label) for n, label in enumerate(ask.options, 1)]
        other = f"{len(ask.options) + 1}. {QUESTION_OTHER_ROW}".__eq__
        after = title_at(lines, ask.title)
        return after >= 0 and in_order(lines[after:], [*rows, other])
    return False


def dialog_body(asking: Sequence[dict[str, Any]]) -> str:
    """The newest asking Notification's detail, else what the newest asking signal says."""
    notified = next((e for e in asking if e["event"] == signals.NOTIFICATION), None)
    if notified is not None:
        return str(notified.get("detail") or notified.get("kind") or "")
    newest = asking[0] if asking else {}
    return f"{newest.get('kind', '')}: {newest.get('detail', '')}".strip(": ")


# What the phone says of Claude Code's own screens (agent_files.OWN_SCREENS, by the record's waitingFor):
# never their text, which the auto-mode setup's draft fills with names from local config files.
OWN_SCREEN_BODIES = {
    OWN_DIALOG: (
        "Claude Code shows a dialog of its own (a setup or consent screen). Only you can answer it,"
        " at the Mac."
    ),
    START_SCREEN: (
        "Claude Code has not started its session: it shows its start screen (folder trust, sign-in or first"
        " run). Only you can answer it, at the Mac."
    ),
    STARTED_OUTSIDE: STARTED_OUTSIDE_BODY,
}


@dataclass(frozen=True)
class Record:
    """What a waiting window's session record says besides when the wait began."""

    # its waitingFor when it waits at one of Claude Code's own screens, which is a dialog whatever calls are
    # pending; None otherwise
    own_screen: str | None = None
    folder: str = ""  # its working directory (cwd), "" when unknown


NO_RECORD = Record()


def dialog_ask(window: str, key: str, body: str, started: datetime) -> Ask:
    return Ask(
        key=key,
        kind="dialog",
        tool="",
        title=f"{window} needs you at the Mac",
        body=cut(body, BODY_CHARS),
        options=(),
        yes=None,
        no=None,
        recommended=None,
        takes_text=False,
        effect="",
        started=started,
    )


def read_ask(
    window: str,
    unresolved: Sequence[PendingCall],
    found: signals.Signals,
    waiting_since: datetime | None,
    now: datetime,
    record: Record = NO_RECORD,
) -> Ask | None:
    """What <window> asks while it waits (<unresolved>: its pending calls, oldest first; <waiting_since>:
    when its record says the wait began; <record>: what else its record says), or None to leave it out of
    this report: no call yet and under 5 s of waiting."""
    own_screen, folder = record.own_screen, record.folder
    asking = wait_signals(found, waiting_since)
    began = waiting_since or (signal_at(asking[-1]) if asking else None)
    if too_fresh([] if own_screen else unresolved, began, now):
        return None
    if own_screen:
        started = began or now
        body = OWN_SCREEN_BODIES[own_screen]
        return dialog_ask(window, f"wait-{int(started.timestamp() * 1000)}", body, started)
    started = began if began is not None else unresolved[-1].at
    ask = call_ask(window, asked_call(unresolved, asking), started, folder)
    key = unresolved[-1].id if unresolved else f"wait-{int(started.timestamp() * 1000)}"
    return ask or dialog_ask(window, key, dialog_body(asking), started)


def too_fresh(unresolved: Sequence[PendingCall], began: datetime | None, now: datetime) -> bool:
    """Whether a wait is left out of this report: under 5 s, with no call yet, or with only a question the
    hook told of (its options come with the transcript, which can lag the prompt)."""
    lagging = not unresolved or (unresolved[-1].detail is not None and unresolved[-1].tool == ASK_USER_TOOL)
    return lagging and (began is None or now - began < FRESH_WAIT)


def call_ask(window: str, call: PendingCall | None, started: datetime, folder: str = "") -> Ask | None:
    """The question or permission about <call>, or None when it makes neither (a dialog)."""
    if call is None:
        return None
    if call.tool == ASK_USER_TOOL:
        return question_ask(window, call, started)  # it fires a PermissionRequest too, but is never one
    return permission_ask(window, call, started, folder)
