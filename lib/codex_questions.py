"""Codex's questions, answered from the phone or the orchestrator's chat (design:
docs/design/prompt-answers.md, "Codex's questions"). Codex 0.178.0 asks in two ways (tests/sandbox/live.sh's
adopt-facts, its questions probe; the screens and session files in tests/fixtures/codex/):

  - In Plan mode, its `request_user_input` tool: code mode's `exec` call
    `tools.message_user__request_user_input({questions: [{question: "...", options: [{label: "...",
    description: "..."}, ...]}]})` stays without output while it asks, and a panel at the bottom of the screen
    shows "Question 1/1 (1 unanswered)", the question, the options numbered with "None of the above" last,
    and "tab to add notes | enter to submit answer | esc to interrupt". The option's digit picks it and
    submits it in one key.
  - In its default mode, its `request_user_input_async` tool: a `function_call` whose JSON arguments are
    `{"questions": [{"title": "...", "options": ["...", ...]}]}`, answered at once (`{"accepted": true}`)
    while the model sleeps; the transcript shows "? <question>" and its options as bullets, and above the
    input box "? 1 question" and "⇧← to answer". ⇧← opens a panel (the question, the options numbered with
    "Other" last, "enter submit   ⌃] skip   ⇧→ main prompt"), where the digit picks and submits. The answer
    comes into the session file as a message, `<send_user_message_question_reply>`, naming the call.

The phone answers one question with plain string options only, its labels as the panel shows them, the
screen checked before each key: the closed question before ⇧←, the panel before the digit. Several questions
in one call, an option built from parts, or "None of the above" and "Other" with words are answered at the
Mac. This module is pure: it reads entries and screens it is handed.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, TypeGuard


PLAN_CALL = "tools.message_user__request_user_input("
ASIDE_CALL = "request_user_input_async"
REPLY_TAG = "send_user_message_question_reply"
JS_STRING = r"""("(?:[^"\\\n]|\\.)*")"""
MARK = "\u203a"  # Codex's mark before the highlighted row, and in its input box
OPTION_ROW = re.compile("^(?:" + MARK + r"\s*)?(\d+)\.\s+(.*)$")  # "1. Teal   Use teal ...", "2. Amber"
PLAN_FOOTER = "enter to submit answer"  # Plan mode's panel's last line
PLAN_HEADING = "Question 1/1"  # above its question: one question
ASIDE_FOOTER = "\u2303] skip"  # the default mode's panel's last line, "enter submit   ^] skip   ..."
ASIDE_WAITS = "? 1 question"  # above the input box while one question waits
ASIDE_HINT = "\u21e7\u2190 to answer"  # under it: shift-left opens it
EMPTY_BOX = MARK + " Ask Codex to do anything"  # the input box with nothing typed in it
OPEN_KEY = "S-Left"  # opens the default mode's question
BOTTOM_LINES = 8  # how far up from the bottom "⇧← to answer" can be: the box, its rules and the status lines
TITLE_LINES = 4  # how many lines a long question can wrap over
DIGITS = 9  # options past the ninth have no key of their own


@dataclass(frozen=True)
class Question:
    """A question of Codex's waiting for its answer: its call, when it was asked, its question and options
    (Plan mode's with their descriptions), and whether it was asked aside, in the default mode, and opens with
    ⇧← before its digit."""

    call_id: str
    at: int | None  # epoch milliseconds
    title: str
    options: tuple[str, ...]
    details: tuple[str, ...] = ()
    aside: bool = False


def js_strings(code: str, name: str) -> tuple[int, tuple[str, ...]]:
    """How many times <code> names the key <name>, and the values of those that are plain JSON-style
    strings."""
    key = r"""(?:^|[{,\s])["']?""" + name + r"""["']?\s*:\s*"""
    keys = len(re.findall(key, code))
    values = []
    for literal in re.findall(key + JS_STRING, code):
        try:
            value = json.loads(literal)
        except ValueError:
            continue
        if isinstance(value, str):
            values.append(value)
    return keys, tuple(values)


def plan_question(code: str) -> tuple[str, tuple[str, ...], tuple[str, ...]] | None:
    """The one question code mode's call to Plan mode's question tool asks: its words, its options' labels and
    descriptions; None unless it is one question whose every label and description is a plain string."""
    if code.count(PLAN_CALL) != 1:
        return None
    asked, titles = js_strings(code, "question")
    labelled, labels = js_strings(code, "label")
    described, details = js_strings(code, "description")
    if asked != 1 or len(titles) != 1 or not labels or len(labels) != labelled or len(details) != described:
        return None
    return titles[0], labels, details if len(details) == len(labels) else ()


def plan_call(payload: Mapping[str, Any], call_id: str, at: int | None) -> Question | None:
    """The question a pending call of Plan mode's question tool asks; None for any other call."""
    code = payload.get("input")
    if payload.get("type") != "custom_tool_call" or not isinstance(code, str):
        return None
    found = plan_question(code)
    return Question(call_id, at, found[0], found[1], found[2]) if found else None


def aside_call(payload: Mapping[str, Any], call_id: str, at: int | None) -> Question | None:
    """The question a call of the default mode's question tool asks: one, its options plain strings."""
    try:
        arguments = json.loads(str(payload.get("arguments")))
    except ValueError:
        return None
    asked = only_question(arguments.get("questions") if isinstance(arguments, Mapping) else None)
    title, options = (asked.get("title"), asked.get("options")) if asked else (None, None)
    if not isinstance(title, str) or not plain_strings(options):
        return None
    return Question(call_id, at, title, tuple(options), aside=True)


def only_question(questions: Any) -> Mapping[str, Any] | None:
    """The one question of a call's list of <questions>, or None for no list, none or several."""
    if not isinstance(questions, list) or len(questions) != 1 or not isinstance(questions[0], Mapping):
        return None
    return questions[0]


def plain_strings(options: Any) -> TypeGuard[list[str]]:
    """Whether <options> is a list of strings, not empty, none of them empty."""
    return isinstance(options, list) and bool(options) and all(isinstance(o, str) and o for o in options)


def message_text(payload: Mapping[str, Any]) -> str:
    """The text of a message entry's content, its parts joined."""
    content = payload.get("content")
    if not isinstance(content, list):
        return ""
    return "\n".join(str(part.get("text") or "") for part in content if isinstance(part, Mapping))


def asked_aside(entries: Iterable[tuple[Mapping[str, Any], int | None]]) -> tuple[Question, ...]:
    """The default mode's questions among <entries> (a turn's payloads and times, last first) that no reply
    after them names, last first."""
    replies: list[str] = []
    found = []
    for payload, at in entries:
        if payload.get("type") == "message":
            replies += [text for text in (message_text(payload),) if REPLY_TAG in text]
        elif (call_id := aside_id(payload)) and not any(call_id in reply for reply in replies):
            question = aside_call(payload, call_id, at)
            found += [question] if question else []
    return tuple(found)


def aside_id(payload: Mapping[str, Any]) -> str | None:
    """The call id of <payload> when it is the default mode's question, else None."""
    if payload.get("type") != "function_call" or payload.get("name") != ASIDE_CALL:
        return None
    call_id = payload.get("call_id")
    return call_id if isinstance(call_id, str) and call_id else None


# ---- the screen ---------------------------------------------------------------------------------------


def screen_lines(screen: str, plain: Any) -> list[str]:
    """<screen>'s lines that are not blank, each through <plain> (the escapes taken out) and stripped."""
    return [line for line in (plain(raw).strip() for raw in screen.rstrip().splitlines()) if line]


def squeezed(text: str) -> str:
    return "".join(text.split())


def rows_from(lines: list[str]) -> list[str] | None:
    """A panel's options, read down from its last "1." row: each next number starts the next row; any other
    line is a row's description wrapped. None without a first row."""
    first = next((n for n in range(len(lines) - 1, -1, -1) if row_number(lines[n]) == 1), None)
    if first is None:
        return None
    rows: list[str] = []
    for line in lines[first:]:
        match = OPTION_ROW.match(line)
        if match and int(match.group(1)) == len(rows) + 1:
            rows.append(match.group(2))
    return rows


def row_number(line: str) -> int | None:
    match = OPTION_ROW.match(line)
    return int(match.group(1)) if match else None


def labels_shown(rows: list[str], options: tuple[str, ...]) -> bool:
    """Whether row N shows option N's label (Plan mode's, its description after two blanks), and at most one
    more row under them (Codex's own "None of the above" or "Other")."""
    if len(rows) not in (len(options), len(options) + 1):
        return False
    shown = zip(rows[: len(options)], options, strict=True)
    return all(row == label or row.startswith(label + "  ") for row, label in shown)


def title_above(lines: list[str], title: str, heading: str | None) -> bool:
    """Whether <lines> end in <title>, wrapped over at most TITLE_LINES of them, with <heading> just above."""
    want = squeezed(title)
    for k in range(1, min(TITLE_LINES, len(lines)) + 1):
        if squeezed("".join(lines[-k:])) == want:
            return heading is None or (len(lines) > k and lines[-k - 1].startswith(heading))
    return False


def panel_shows(lines: list[str], title: str, options: tuple[str, ...], aside: bool) -> bool:
    """Whether the screen (<lines>) ends in Codex's panel of this question, ready for its digit."""
    if not lines or (ASIDE_FOOTER if aside else PLAN_FOOTER) not in lines[-1]:
        return False
    body = lines[:-1]
    first = next((n for n in range(len(body) - 1, -1, -1) if row_number(body[n]) == 1), None)
    rows = rows_from(body)
    if first is None or rows is None or not labels_shown(rows, options):
        return False
    return title_above(body[:first], title, None if aside else PLAN_HEADING)


def panel_footer(line: str) -> bool:
    """Whether <line> is the last line of a question's panel, Plan mode's or the default mode's."""
    return PLAN_FOOTER in line or ASIDE_FOOTER in line


def closed_shows(lines: list[str], title: str, options: tuple[str, ...]) -> bool:
    """Whether the screen (<lines>) shows the default mode's question waiting, closed, ready for ⇧←: "? 1
    question" and "⇧← to answer" above an empty input box at the bottom, and the question with its options as
    bullets above them."""
    hint = waiting_hint(lines)
    if hint is None:
        return False
    bullets = ["\u2022 " + option for option in options]
    starts = (start for start in range(hint - 1, -1, -1) if lines[start].startswith("? "))
    return any(bullet_question(lines[start:hint], title, bullets) for start in starts)


def waiting_hint(lines: list[str]) -> int | None:
    """The line of "⇧← to answer" when it is near the bottom, under "? 1 question" and over an empty input
    box, else None."""
    hint = next((n for n in range(len(lines) - 1, -1, -1) if lines[n] == ASIDE_HINT), None)
    if hint is None or hint < len(lines) - BOTTOM_LINES or hint == 0 or lines[hint - 1] != ASIDE_WAITS:
        return None
    return hint if EMPTY_BOX in lines[hint + 1 :] else None


def bullet_question(lines: list[str], title: str, bullets: list[str]) -> bool:
    """Whether <lines> start with "? <title>" (wrapped over at most TITLE_LINES), its bullets right under."""
    want = squeezed("? " + title)
    for k in range(1, min(TITLE_LINES, len(lines)) + 1):
        if squeezed("".join(lines[:k])) == want:
            return lines[k : k + len(bullets)] == bullets
    return False


def digit_keys(position: int) -> tuple[str, ...]:
    """The key that picks and submits option <position> (1-based) of Codex's panel."""
    if not 1 <= position <= DIGITS:
        raise ValueError(f"Codex's panel has no key for option {position}")
    return (str(position),)
