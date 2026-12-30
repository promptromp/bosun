"""What an Antigravity (`agy`) session's transcript says around a prompt I typed: what it answers (`before`),
and which prompts the session scheduled for itself (`scheduled`); agy's `Profile.prompts` (a PromptReader).

Read on a Mac in a working window's transcript (agy 1.6.6, 2026-12-30; docs/design/antigravity.md, "What I
typed"), one JSON object a line, appended in the order of `step_index`:
  - USER_INPUT is a prompt, mine or pasted: `<USER_REQUEST>`, its text, which is the hook's lastUserInput
    exactly, `</USER_REQUEST>`, each on lines of their own, and metadata.
  - PLANNER_RESPONSE is a model call: `content` is what the window shows (most calls have none, only
    `tool_calls`), and `created_at` when it began, in whole seconds: 0 or 1 after the prompt it answers. So
    the reply before a prompt is told by its place, never by the time.
  - A timer of the `schedule` tool comes as a SYSTEM_MESSAGE when it fires, and PreInvocation repeats the last
    prompt I typed. So no scheduled prompt has reached the hook as mine; `scheduled` is for the day one does.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from agent_files import GivenPrompt, PromptReader, SaidBefore, reversed_lines


PROMPT, REPLY = "USER_INPUT", "PLANNER_RESPONSE"
OPENING, CLOSING = "<USER_REQUEST>\n", "\n</USER_REQUEST>"
SCHEDULE_TOOL, QUESTION_TOOL = "schedule", "ask_question"
# The hook runs as the prompt is given: how long its record is waited for, in case agy writes it just after.
RECORD_WAIT_SECONDS = 5.0
RECORD_POLL_SECONDS = 0.25


def entry_of(line: bytes) -> dict[str, Any]:
    """The record on <line>, {} for one that cannot be read."""
    try:
        entry = json.loads(line)
    except ValueError:
        return {}
    return entry if isinstance(entry, dict) else {}


def prompt_text(entry: dict[str, Any]) -> str:
    """The text of a USER_INPUT."""
    content = str(entry.get("content") or "")
    return content.removeprefix(OPENING).split(CLOSING, 1)[0].strip()


def tool_calls(entry: dict[str, Any], name: str) -> list[dict[str, Any]]:
    """The arguments of <entry>'s calls of the tool <name>."""
    calls = entry.get("tool_calls")
    found = [call for call in calls if isinstance(call, dict)] if isinstance(calls, list) else []
    return [args for call in found if call.get("name") == name and isinstance(args := call.get("args"), dict)]


def spoken(transcript: Path) -> Iterator[dict[str, Any]]:
    """The prompts and the model calls of <transcript>, newest first."""
    for line in reversed_lines(transcript):
        if PROMPT.encode() in line or REPLY.encode() in line:
            entry = entry_of(line)
            if entry.get("type") in (PROMPT, REPLY):
                yield entry


def reply_before(entries: Iterator[dict[str, Any]]) -> SaidBefore:
    """The first thing said to me in <entries>, newest first."""
    for entry in entries:
        text = str(entry.get("content") or "") if entry["type"] == REPLY else ""
        asked = bool(tool_calls(entry, QUESTION_TOOL))
        if text.strip() or asked:
            return SaidBefore(text, asked)
    return SaidBefore("")


def recorded_before(prompt: GivenPrompt) -> SaidBefore | None:
    """What was said before <prompt>, when the transcript's newest prompt is it; None: it is not there."""
    entries = spoken(Path(prompt.transcript))
    newest = next((entry for entry in entries if entry["type"] == PROMPT), None)
    if newest is None or prompt_text(newest) != prompt.text.strip():
        return None
    said = reply_before(entries)
    return SaidBefore(said.text, said.asked, datetime.fromisoformat(str(newest["created_at"])))


def before(prompt: GivenPrompt) -> SaidBefore | None:
    """What the session last said before <prompt> (PromptReader), once its transcript has <prompt>."""
    if not prompt.transcript:
        return None
    waited = 0.0
    while True:
        try:
            found = recorded_before(prompt)
        except (OSError, ValueError, KeyError):
            return None
        if found is not None or waited >= RECORD_WAIT_SECONDS:
            return found
        time.sleep(RECORD_POLL_SECONDS)
        waited += RECORD_POLL_SECONDS


def scheduled(transcript: Path) -> frozenset[str]:
    """The prompts of the session's `schedule` calls (PromptReader.scheduled), after a delay, on a condition
    or by a cron expression: `Prompt`, a JSON string inside the arguments."""
    found: set[str] = set()
    try:
        with transcript.open("rb") as handle:
            for line in handle:
                if b'"schedule"' in line:
                    found.update(given(args) for args in tool_calls(entry_of(line), SCHEDULE_TOOL))
    except OSError:
        return frozenset()
    return frozenset(found - {""})


def given(args: dict[str, Any]) -> str:
    """The prompt of one `schedule` call: decoded, or as it is when it is no JSON string."""
    prompt = args.get("Prompt")
    if not isinstance(prompt, str):
        return ""
    try:
        decoded = json.loads(prompt)
    except ValueError:
        decoded = prompt
    return (decoded if isinstance(decoded, str) else prompt).strip()


READER = PromptReader(before, scheduled)
