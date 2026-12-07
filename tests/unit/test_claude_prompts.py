"""What a waiting Claude Code window asks: a permission, a question or a dialog, read from its transcript and
bosun's signals, over what Claude Code 2.1.332 recorded (tests/fixtures/claude/prompts/2.1.332/)."""

from __future__ import annotations

import json
import sys
import tempfile
import textwrap
import unittest
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agent_files
import claude_prompts
import claude_state
import signals
from agent_files import Ask, PendingCall
from claude_prompts import pending_calls, read_ask, unresolved_calls


RECORD = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "claude" / "prompts" / "2.1.332"
PAYLOADS = RECORD / "payloads"
SCREENS = RECORD / "screens"
FACTS = json.loads((RECORD / "facts.json").read_text())
WINDOW = "acme-api"
SESSION = "668220d0-123c-4a19-8e08-556108583ab5"


def payload_file(experiment: str, event: str) -> Path:
    return next(PAYLOADS.glob(f"{experiment}--*-{event}.json"))


def payload(experiment: str, event: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(payload_file(experiment, event).read_text())
    return loaded


def received(experiment: str, event: str) -> datetime:
    """When the recorder received the hook's payload (its file name's nanoseconds)."""
    nanoseconds = int(payload_file(experiment, event).name.split("--")[1].split("-")[0])
    return datetime.fromtimestamp(nanoseconds / 1e9, UTC)


def stamp(at: datetime) -> str:
    return at.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def use_entry(experiment: str) -> dict[str, Any]:
    """The assistant entry of the experiment's tool call, as its PreToolUse payload saw it."""
    hook = payload(experiment, "PreToolUse")
    block = {
        "type": "tool_use",
        "id": hook["tool_use_id"],
        "name": hook["tool_name"],
        "input": hook["tool_input"],
    }
    at = received(experiment, "PreToolUse")
    return {
        "type": "assistant",
        "isSidechain": False,
        "timestamp": stamp(at),
        "message": {"content": [block]},
    }


def result_entry(experiment: str) -> dict[str, Any]:
    """The user entry of the call's result, as its PostToolUse payload saw it."""
    hook = payload(experiment, "PostToolUse")
    block = {"type": "tool_result", "tool_use_id": hook["tool_use_id"], "content": ""}
    at = received(experiment, "PostToolUse")
    return {"type": "user", "isSidechain": False, "timestamp": stamp(at), "message": {"content": [block]}}


def recorded_signals(experiment: str, keep: int | None = None) -> list[dict[str, Any]]:
    """The experiment's signal lines, oldest first, the first <keep> of them (those before the answer),
    without the tool calls' lines (a record from 4b's hook on has them; the tests that want them build
    them)."""
    recorded: list[dict[str, Any]] = json.loads((PAYLOADS / f"{experiment}--signals.json").read_text())
    lines = [line for line in recorded if line.get("event") not in signals.TOOL_EVENTS]
    return lines[:keep] if keep is not None else lines


def signals_of(*lines: dict[str, Any]) -> signals.Signals:
    """Signals from lines given oldest first, as the file holds them (Signals keeps them newest first)."""
    return signals.Signals(tuple(reversed(lines)))


def signal_at(line: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(str(line["at"]))


def transcript(experiment: str, moment: str = "shown") -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = json.loads(
        (PAYLOADS / f"{experiment}--transcript-{moment}.json").read_text()
    )
    return entries


def ask_of(
    unresolved: Sequence[PendingCall],
    lines: Sequence[dict[str, Any]],
    since: datetime | None,
    after: timedelta = timedelta(seconds=20),
) -> Ask | None:
    now = (since or signal_at(lines[-1])) + after
    return read_ask(WINDOW, unresolved, signals_of(*lines), since, now)


def call(call_id: str, tool: str, tool_input: dict[str, Any], at: datetime) -> PendingCall:
    return PendingCall(call_id, tool, tool_input, at)


def request(tool: str, detail: str, at: datetime, **fields: Any) -> dict[str, Any]:
    line = {
        "at": at.isoformat(timespec="seconds"),
        "event": "PermissionRequest",
        "kind": tool,
        "session": SESSION,
    }
    if detail:
        line["detail"] = detail
    return {**line, **fields}


def notification(kind: str, detail: str, at: datetime) -> dict[str, Any]:
    return {
        "at": at.isoformat(timespec="seconds"),
        "event": "Notification",
        "kind": kind,
        "session": SESSION,
        "detail": detail,
    }


def question_input(labels: Sequence[str], multi: bool = False) -> dict[str, Any]:
    options = [
        {"label": label, "description": f"Writes {label.split()[0] if label.split() else 'it'}"}
        for label in labels
    ]
    question = {
        "question": "Which export format?",
        "header": "Format",
        "options": options,
        "multiSelect": multi,
    }
    return {"questions": [question]}


T0 = datetime(2026, 12, 4, 9, 15, tzinfo=UTC)


def ms(at: datetime) -> int:
    return int(at.timestamp() * 1000)


def perm_digit() -> tuple[list[PendingCall], list[dict[str, Any]], datetime]:
    """perm-digit as the prompt showed: its call in the transcript, its request and the permission_prompt
    Notification that followed 6 s later, and the record's statusUpdatedAt."""
    record = json.loads((PAYLOADS / "perm-digit--session-record-shown.json").read_text())
    since = datetime.fromtimestamp(record["statusUpdatedAt"] / 1000, UTC)
    return unresolved_calls(transcript("perm-digit")), recorded_signals("perm-digit", keep=2), since


class TestPermission(unittest.TestCase):
    def test_bash_permission_from_recorded_payload(self) -> None:
        unresolved, lines, since = perm_digit()
        ask = ask_of(unresolved, lines, since)
        assert ask is not None
        self.assertEqual(ask.kind, "permission")
        self.assertEqual(ask.key, "toolu_010000000000000000000024")
        self.assertEqual(ask.title, "acme-api wants to run a command")
        self.assertEqual(ask.body, "touch probe-digit")
        self.assertEqual(ask.effect, "Runs this command in acme-api's folder, once.")
        self.assertEqual((ask.yes, ask.no, ask.options), ("Yes", "No", ()))
        self.assertTrue(ask.takes_text)
        self.assertIsNone(ask.recommended)
        self.assertEqual((ask.tool, ask.started), ("Bash", since))

    def test_permission_needs_the_newest_signal_to_be_the_request(self) -> None:
        unresolved, lines, since = perm_digit()
        later = signal_at(lines[-1]) + timedelta(seconds=2)
        ask = ask_of(unresolved, [*lines, notification("elicitation_dialog", "Pick one", later)], since)
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")
        self.assertEqual(ask.body, "Pick one")

    def test_permission_prompt_notification_alone_is_a_dialog(self) -> None:
        unresolved, lines, since = perm_digit()
        ask = ask_of(unresolved, lines[1:], since)  # the Notification without its request
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")
        self.assertEqual(ask.key, "toolu_010000000000000000000024")
        self.assertEqual(ask.body, "Claude needs your permission")

    def test_request_from_an_earlier_turn_is_not_taken(self) -> None:
        unresolved, lines, since = perm_digit()
        stop = {"at": lines[-1]["at"], "event": "Stop", "kind": "", "session": SESSION, "running": []}
        ask = ask_of(unresolved, [*lines, stop], since)
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")

    def test_request_long_before_the_wait_is_not_taken(self) -> None:
        unresolved, lines, since = perm_digit()
        ask = ask_of(unresolved, lines, since + timedelta(seconds=31))
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")

    def test_no_signals_is_a_dialog(self) -> None:
        unresolved, _lines, since = perm_digit()
        ask = read_ask(WINDOW, unresolved, signals.Signals(()), since, since + timedelta(seconds=20))
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")
        self.assertEqual(ask.key, "toolu_010000000000000000000024")
        self.assertEqual(ask.title, "acme-api needs you at the Mac")
        self.assertEqual(
            (ask.options, ask.yes, ask.no, ask.takes_text, ask.effect), ((), None, None, False, "")
        )

    def test_subagent_prompt_is_a_dialog(self) -> None:
        lines = recorded_signals("subagent", keep=2)  # the Stop of the main turn, then the subagent's request
        shown = unresolved_calls(transcript("subagent"))
        self.assertEqual(shown, [])  # backgrounded: nothing unresolved in the main transcript
        since = signal_at(lines[-1])
        ask = ask_of(shown, lines, since)
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")
        self.assertEqual(ask.key, f"wait-{ms(since)}")
        # A call of the window's own with the same tool and input: an agent's request is still no permission.
        own = call("toolu_main", "Bash", {"command": "touch probe-subagent"}, since)
        ask = ask_of([own], lines, since)
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("dialog", "toolu_main"))

    def test_newest_unresolved_call_checked_by_tool_and_input(self) -> None:
        both = unresolved_calls([use_entry("perm-digit"), use_entry("perm-enter")])
        self.assertEqual(
            [c.id for c in both], ["toolu_010000000000000000000024", "toolu_010000000000000000000013"]
        )
        at = received("perm-enter", "PermissionRequest")
        ask = ask_of(both, [request("Bash", "touch probe-enter", at)], at)
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("permission", "toolu_010000000000000000000013"))
        # A request for the older call's input: the newest is the one that waits, and it does not match.
        ask = ask_of(both, [request("Bash", "touch probe-digit", at)], at)
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("dialog", "toolu_010000000000000000000013"))
        ask = ask_of(both, [request("Edit", "touch probe-enter", at)], at)
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")

    def test_request_naming_its_call_takes_that_call(self) -> None:
        both = unresolved_calls([use_entry("perm-digit"), use_entry("perm-enter")])
        at = received("perm-enter", "PermissionRequest")
        named = request("Bash", "touch probe-digit", at, tool_use_id="toolu_010000000000000000000024")
        ask = ask_of(both, [named], at)
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("permission", "toolu_010000000000000000000024"))
        missing = request("Bash", "touch probe-digit", at, tool_use_id="toolu_not_in_the_transcript")
        ask = ask_of(both, [missing], at)
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")

    def test_earlier_call_with_same_input_is_not_taken(self) -> None:
        entries = [use_entry("q-digit"), result_entry("q-digit"), use_entry("q-arrows")]
        lines = [*recorded_signals("q-digit"), *recorded_signals("q-arrows", keep=1)]
        self.assertEqual(
            [line["event"] for line in lines], ["PermissionRequest", "Stop", "PermissionRequest"]
        )
        since = signal_at(lines[-1])
        ask = ask_of(unresolved_calls(entries), lines, since)
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("question", "toolu_010000000000000000000029"))

    def test_two_prompts_in_a_row_get_different_ids(self) -> None:
        first_lines = recorded_signals("perm-digit", keep=2)
        first = ask_of(unresolved_calls([use_entry("perm-digit")]), first_lines, signal_at(first_lines[0]))
        entries = [use_entry("perm-digit"), result_entry("perm-digit"), use_entry("perm-enter")]
        lines = [*recorded_signals("perm-digit"), *recorded_signals("perm-enter", keep=1)]
        second = ask_of(unresolved_calls(entries), lines, signal_at(lines[-1]))
        assert first is not None and second is not None
        self.assertEqual((first.kind, second.kind), ("permission", "permission"))
        self.assertNotEqual(first.key, second.key)
        self.assertEqual(second.key, "toolu_010000000000000000000013")

    def test_titles_and_effects_by_tool(self) -> None:
        at = T0
        cases = [
            (
                "Edit",
                {"file_path": "src/export.py"},
                "acme-api wants to change a file",
                "Changes src/export.py, once.",
            ),
            (
                "Write",
                {"file_path": "README.md"},
                "acme-api wants to change a file",
                "Changes README.md, once.",
            ),
            (
                "WebFetch",
                {"url": "https://example.com/doc", "prompt": "summarize"},
                "acme-api wants to fetch a page",
                "Fetches https://example.com/doc, once.",
            ),
            (
                "mcp__acme-tracker__create_issue",
                {"description": "a ticket"},
                "acme-api wants to use acme-tracker",
                "Calls create_issue on acme-tracker, once.",
            ),
            ("NotebookEdit", {"notebook_path": "a.ipynb"}, "acme-api wants to change a notebook", ""),
            ("Read", {"file_path": "/Users/me/notes.md"}, "acme-api wants to read a file", ""),
            ("acme_tool", {}, "acme-api wants to use acme_tool", ""),
        ]
        for tool, tool_input, title, effect in cases:
            with self.subTest(tool=tool):
                pending = call("toolu_x", tool, tool_input, at)
                ask = ask_of([pending], [request(tool, signals.asked(tool_input), at)], at)
                assert ask is not None
                self.assertEqual((ask.kind, ask.title, ask.effect), ("permission", title, effect))

    def test_a_title_says_outside_its_folder_only_when_known(self) -> None:
        folder = "/Users/me/acme/phone"
        cases = [
            ("Read", {"file_path": "/Users/me/.claude/uploads/s/shot.png"}, None, " outside its folder"),
            ("Read", {"file_path": "/Users/me/acme/phone/src/a.py"}, None, ""),
            (
                "Read",
                {"file_path": "/Users/me/acme/phone.worktrees/fix/a.py"},
                None,
                "",
            ),  # its worktrees folder
            ("Read", {"file_path": "/Users/me/acme/phone/../secrets.txt"}, None, " outside its folder"),
            ("Read", {"file_path": "/Users/me/acme/phone-old/a.py"}, None, " outside its folder"),
            ("Read", {"file_path": "src/a.py"}, None, ""),  # relative: nothing either way
            ("Read", {}, "/Users/me/elsewhere/a.py", ""),  # a hook's short line: never judged
            ("Grep", {"pattern": "TODO", "path": "/Users/me/other"}, None, " outside its folder"),
            ("Edit", {"file_path": "/Users/me/acme.txt"}, None, " outside its folder"),
        ]
        for tool, tool_input, detail, where in cases:
            with self.subTest(tool=tool, tool_input=tool_input):
                pending = PendingCall("toolu_x", tool, tool_input, T0, detail)
                self.assertEqual(claude_prompts.file_where(pending, folder), where)
        self.assertEqual(claude_prompts.file_where(call("t", "Read", {"file_path": "/x"}, T0), ""), "")
        ask = claude_prompts.permission_ask(
            "phone", call("t", "Read", {"file_path": "/Users/me/.claude/uploads/s/shot.png"}, T0), T0, folder
        )
        self.assertEqual(ask.title, "phone wants to read a file outside its folder")
        self.assertEqual(ask.body, "/Users/me/.claude/uploads/s/shot.png")

    def test_why_at_mac_says_why_by_the_tests_that_decided_it(self) -> None:
        reader = claude_state.PROFILE.asks
        assert reader is not None and reader.why_at_mac is claude_prompts.why_at_mac
        cases = [
            ("Bash", {"command": "touch probe"}, None),  # answerable: no reason
            ("Read", {"file_path": "/Users/me/a.png"}, claude_prompts.WHY_TOOL.format(tool="Read")),
            ("Edit", {"file_path": "a.py"}, claude_prompts.WHY_TOOL.format(tool="Edit")),
            ("Bash", {"command": "echo " + "x" * 2000}, claude_prompts.WHY_LONG_COMMAND),
            ("Bash", {"command": "echo " + "x" * 20_000}, claude_prompts.WHY_COMMAND),  # cut, too long whole
            (
                "Bash",
                {"command": "curl -H 'Authorization: Bearer " + "a" * 40 + "'"},
                claude_prompts.WHY_COMMAND,
            ),
        ]
        for tool, tool_input, why in cases:
            with self.subTest(tool=tool, why=why):
                ask = claude_prompts.permission_ask(WINDOW, call("t", tool, tool_input, T0), T0)
                answerable = reader.answerable(ask)  # no hook waits
                self.assertEqual(answerable, why is None)
                if why is not None:
                    self.assertEqual(claude_prompts.why_at_mac(ask), why)
                    self.assertLessEqual(len(why), claude_prompts.EFFECT_CHARS)
                    self.assertIn("Claude Code asks your permission", why)
        dialog = claude_prompts.dialog_ask(WINDOW, "wait-1", "a setup screen", T0)
        self.assertEqual(claude_prompts.why_at_mac(dialog), claude_prompts.WHY_DIALOG)
        long_tool = "mcp__" + "acme_ledger_exporter_" * 20 + "export_invoices"
        ask = claude_prompts.permission_ask(WINDOW, call("t", long_tool, {"q": "x"}, T0), T0)
        self.assertLessEqual(len(claude_prompts.why_at_mac(ask)), claude_prompts.EFFECT_CHARS)

    def test_body_is_redacted_and_cut(self) -> None:
        command = "curl -H 'Authorization: Bearer " + "acme" * 8 + "' " + "x" * 900
        pending = call("toolu_x", "Bash", {"command": command}, T0)
        ask = ask_of([pending], [request("Bash", signals.asked({"command": command}), T0)], T0)
        assert ask is not None
        self.assertEqual(ask.kind, "permission")
        self.assertNotIn("acme" * 8, ask.body)
        self.assertIn("Bearer <token>", ask.body)
        self.assertEqual(len(ask.body), 600)
        self.assertTrue(ask.body.endswith("…"))

    def test_effect_is_at_most_300(self) -> None:
        path = "/Users/me/acme/" + "a" * 400
        pending = call("toolu_x", "Write", {"file_path": path}, T0)
        ask = ask_of([pending], [request("Write", signals.asked({"file_path": path}), T0)], T0)
        assert ask is not None
        self.assertEqual(len(ask.effect), 300)
        self.assertEqual(ask.effect, ("Changes " + path)[:299] + "…")


class TestQuestion(unittest.TestCase):
    def ask(self, tool_input: dict[str, Any], lines: Sequence[dict[str, Any]] | None = None) -> Ask | None:
        pending = call("toolu_q", "AskUserQuestion", tool_input, T0)
        given = [request("AskUserQuestion", "", T0)] if lines is None else lines
        return read_ask(WINDOW, [pending], signals_of(*given), T0, T0 + timedelta(seconds=20))

    def test_question_three_options_recommended(self) -> None:
        ask = self.ask(question_input(["CSV", "JSON (Recommended)", "Parquet"]))
        assert ask is not None
        self.assertEqual(ask.kind, "question")
        self.assertEqual(ask.key, "toolu_q")
        self.assertEqual(ask.options, ("CSV", "JSON", "Parquet"))
        self.assertEqual(ask.recommended, 2)
        self.assertEqual(ask.title, "Which export format?")
        self.assertEqual(ask.body, "Writes CSV\nWrites JSON\nWrites Parquet")
        self.assertEqual(ask.effect, "Answers acme-api's question.")
        self.assertEqual((ask.yes, ask.no, ask.takes_text), (None, None, False))

    def test_recorded_question(self) -> None:
        unresolved = unresolved_calls([use_entry("q-arrows")])
        lines = recorded_signals("q-arrows", keep=1)
        ask = ask_of(unresolved, lines, signal_at(lines[0]))
        assert ask is not None
        self.assertEqual(
            (ask.kind, ask.options, ask.recommended), ("question", ("Apple", "Banana", "Cherry"), 2)
        )
        self.assertEqual(ask.title, "Which fruit should the probe use?")

    def test_question_without_a_signal(self) -> None:
        ask = self.ask(question_input(["CSV", "JSON"]), lines=[])
        assert ask is not None
        self.assertEqual((ask.kind, ask.recommended), ("question", None))

    def test_no_recommended_when_several(self) -> None:
        ask = self.ask(question_input(["CSV (Recommended)", "JSON (Recommended)"]))
        assert ask is not None
        self.assertEqual((ask.kind, ask.options, ask.recommended), ("question", ("CSV", "JSON"), None))

    def test_question_blank_option_is_a_dialog(self) -> None:
        for labels in (["CSV", "  "], ["CSV", "(Recommended)"], ["CSV", ""]):
            with self.subTest(labels=labels):
                ask = self.ask(question_input(labels))
                assert ask is not None
                self.assertEqual((ask.kind, ask.key), ("dialog", "toolu_q"))

    def test_labels_are_redacted(self) -> None:
        ask = self.ask(question_input(["Mail ops@example.com", "Skip"]))
        assert ask is not None
        self.assertEqual((ask.kind, ask.options), ("question", ("Mail <email>", "Skip")))

    def test_question_same_label_twice_is_a_dialog(self) -> None:
        ask = self.ask(question_input(["CSV", "CSV (Recommended)"]))
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")

    def test_transcript_lagging_the_prompt(self) -> None:
        """q-arrows: the call is not in the transcript as the prompt shows (left out while the wait is fresh),
        and is there a moment later, in the snapshot after the first key."""
        lines = recorded_signals("q-arrows", keep=1)
        since = signal_at(lines[0])
        lagging = unresolved_calls(transcript("q-arrows"))
        self.assertEqual(lagging, [])
        self.assertIsNone(ask_of(lagging, lines, since, timedelta(seconds=1)))
        caught_up = unresolved_calls(transcript("q-arrows", "after-down1"))
        ask = ask_of(caught_up, lines, since, timedelta(seconds=2))
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("question", "toolu_010000000000000000000029"))
        # With the PreToolUse hook's line: still left out while fresh, as the hook has no options to show.
        hooked = [hook_line("q-arrows", "PreToolUse"), *lines]
        found = signals_of(*hooked)
        self.assertIsNone(
            read_ask(
                WINDOW,
                pending_calls(lagging_entries := transcript("q-arrows"), found),
                found,
                since,
                since + timedelta(seconds=1),
            )
        )
        ask = read_ask(
            WINDOW, pending_calls(lagging_entries, found), found, since, since + timedelta(seconds=6)
        )
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("dialog", "toolu_010000000000000000000029"))
        ask = read_ask(
            WINDOW,
            pending_calls(transcript("q-arrows", "after-down1"), found),
            found,
            since,
            since + timedelta(seconds=7),
        )
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("question", "toolu_010000000000000000000029"))

    def test_question_seven_options_is_a_dialog(self) -> None:
        ask = self.ask(question_input([f"Format {n}" for n in range(1, 8)]))
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")
        ask = self.ask(question_input(["CSV"]))
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")

    def test_multiselect_is_a_dialog(self) -> None:
        ask = self.ask(question_input(["CSV", "JSON"], multi=True))
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")

    def test_two_questions_are_a_dialog(self) -> None:
        unresolved = unresolved_calls([use_entry("q-multi")])
        lines = recorded_signals("q-multi", keep=1)
        ask = ask_of(unresolved, lines, signal_at(lines[0]))
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")

    def test_question_is_never_a_permission(self) -> None:
        ask = self.ask({"questions": "not a list"})
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")


class TestDialog(unittest.TestCase):
    def test_dialog_key_without_call_is_wait_ms(self) -> None:
        line = notification("permission_prompt", "Claude needs your permission", T0 + timedelta(seconds=1))
        ask = ask_of([], [line], T0)
        assert ask is not None
        self.assertEqual((ask.kind, ask.key, ask.started), ("dialog", f"wait-{ms(T0)}", T0))
        self.assertEqual(ask.title, "acme-api needs you at the Mac")
        # With no record time, the first asking signal of the wait.
        later = notification("elicitation_dialog", "Pick one", T0 + timedelta(seconds=4))
        ask = read_ask(WINDOW, [], signals_of(line, later), None, T0 + timedelta(seconds=30))
        assert ask is not None
        self.assertEqual((ask.key, ask.body), (f"wait-{ms(T0 + timedelta(seconds=1))}", "Pick one"))

    def test_one_prompt_keeps_its_id(self) -> None:
        unresolved, lines, since = perm_digit()
        dialog_line = notification("permission_prompt", "Claude needs your permission", T0)
        cases: list[tuple[list[PendingCall], list[dict[str, Any]], datetime]] = [
            (unresolved, lines, since),
            ([], [dialog_line], T0),
        ]
        for calls, given, began in cases:
            keys = set()
            for after in (timedelta(seconds=6), timedelta(seconds=60), timedelta(minutes=10)):
                ask = ask_of(calls, given, began, after)
                assert ask is not None
                keys.add(ask.key)
            self.assertEqual(len(keys), 1)

    def test_own_dialog_is_a_dialog_whatever_is_pending(self) -> None:
        """A record waiting at Claude Code's own dialog (waitingFor "dialog open"): its turn's pending call
        and its PermissionRequest are no answer to this screen, and nothing of the screen is copied."""
        unresolved, lines, since = perm_digit()
        after = since + timedelta(seconds=20)
        ask = read_ask(
            WINDOW,
            unresolved,
            signals_of(*lines),
            since,
            after,
            claude_prompts.Record(own_screen=agent_files.OWN_DIALOG),
        )
        assert ask is not None
        self.assertEqual((ask.kind, ask.key, ask.started), ("dialog", f"wait-{ms(since)}", since))
        self.assertEqual((ask.options, ask.yes, ask.no, ask.takes_text), ((), None, None, False))
        self.assertEqual(ask.body, claude_prompts.OWN_SCREEN_BODIES[agent_files.OWN_DIALOG])
        self.assertFalse(claude_prompts.ask_verifiable(ask))
        # Under 5 s it waits like any other dialog with no call.
        self.assertIsNone(
            read_ask(
                WINDOW,
                unresolved,
                signals_of(*lines),
                since,
                since,
                claude_prompts.Record(own_screen=agent_files.OWN_DIALOG),
            )
        )

    def test_fresh_wait_without_call_is_left_out(self) -> None:
        line = notification("permission_prompt", "Claude needs your permission", T0)
        self.assertIsNone(ask_of([], [line], T0, timedelta(seconds=3)))
        self.assertIsNone(read_ask(WINDOW, [], signals.Signals(()), T0, T0 + timedelta(seconds=3)))
        self.assertIsNone(read_ask(WINDOW, [], signals.Signals(()), None, T0 + timedelta(minutes=5)))
        self.assertIsNotNone(ask_of([], [line], T0, timedelta(seconds=5)))


class TestUnresolvedCalls(unittest.TestCase):
    def test_recorded_transcripts(self) -> None:
        """Every recorded turn ends with its calls resolved; as the prompt showed, a call is there exactly
        when the record says it was."""
        for experiment, seen in FACTS["observations"].items():
            if "call_in_transcript_at_show" not in seen:
                continue
            with self.subTest(experiment=experiment):
                self.assertEqual(
                    unresolved_calls(transcript(experiment, "shown")) != [],
                    seen["call_in_transcript_at_show"],
                )
                final = json.loads((PAYLOADS / f"{experiment}--transcript.json").read_text())
                self.assertEqual(unresolved_calls(final), [])

    def test_sidechain_and_results(self) -> None:
        main = use_entry("perm-digit")
        side = {**use_entry("perm-enter"), "isSidechain": True}
        self.assertEqual([c.id for c in unresolved_calls([main, side])], ["toolu_010000000000000000000024"])
        self.assertEqual(unresolved_calls([main, result_entry("perm-digit")]), [])
        found = unresolved_calls([main])[0]
        self.assertEqual((found.tool, found.input["command"]), ("Bash", "touch probe-digit"))
        self.assertEqual(found.at, datetime.fromisoformat(main["timestamp"]))


def signal_at_received(path: Path) -> dict[str, Any]:
    """The signal line for a recorded payload file, at the time it came."""
    nanoseconds = int(path.name.split("--")[1].split("-")[0])
    line = signals.signal_from(json.loads(path.read_text()), datetime.fromtimestamp(nanoseconds / 1e9, UTC))
    assert line is not None
    return line


def hook_line(experiment: str, event: str) -> dict[str, Any]:
    """The signal line bosun's hook records for the experiment's payload, at the time it came."""
    line = signals.signal_from(payload(experiment, event), received(experiment, event))
    assert line is not None
    return line


class TestPreToolUse(unittest.TestCase):
    """The call a prompt is about, from the async PreToolUse hook's lines while the transcript lags."""

    def test_call_from_pre_tool_use_when_transcript_lags(self) -> None:
        lagging = transcript("perm-enter")
        self.assertEqual(unresolved_calls(lagging), [])  # the record: not there as the prompt showed
        lines = [hook_line("perm-enter", "PreToolUse"), hook_line("perm-enter", "PermissionRequest")]
        found = signals_of(*lines)
        calls = pending_calls(lagging, found)
        self.assertEqual([c.id for c in calls], ["toolu_010000000000000000000013"])
        since = signal_at(lines[-1])
        for after in (timedelta(seconds=1), timedelta(seconds=6), timedelta(minutes=2)):
            with self.subTest(after=after):
                ask = read_ask(WINDOW, calls, found, since, since + after)
                assert ask is not None
                self.assertEqual((ask.kind, ask.key), ("permission", "toolu_010000000000000000000013"))
                self.assertEqual(
                    (ask.title, ask.body), ("acme-api wants to run a command", "touch probe-enter")
                )
        # Once the transcript has caught up, the same call and key, with its input from the transcript.
        caught_up = pending_calls([use_entry("perm-enter")], found)
        self.assertEqual([(c.id, c.detail) for c in caught_up], [("toolu_010000000000000000000013", None)])
        ask = read_ask(WINDOW, caught_up, found, since, since + timedelta(seconds=20))
        assert ask is not None
        self.assertEqual(ask.key, "toolu_010000000000000000000013")

    def test_newest_pre_tool_use_not_an_earlier_equal_one(self) -> None:
        pre = hook_line("perm-enter", "PreToolUse")
        later = signal_at(pre) + timedelta(milliseconds=400)
        newer = {**pre, "tool_use_id": "toolu_newer", "at": later.isoformat(timespec="milliseconds")}
        request = {**hook_line("perm-enter", "PermissionRequest"), "at": later.isoformat(timespec="seconds")}
        found = signals_of(pre, newer, request)
        calls = pending_calls([], found)
        self.assertEqual([c.id for c in calls], ["toolu_010000000000000000000013", "toolu_newer"])
        ask = read_ask(WINDOW, calls, found, later, later + timedelta(seconds=20))
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("permission", "toolu_newer"))

    def test_newest_unresolved_transcript_call_not_an_earlier_equal_one(self) -> None:
        older = use_entry("perm-enter")
        newer = use_entry("perm-enter")
        newer["message"]["content"][0]["id"] = "toolu_newer"
        newer["timestamp"] = stamp(datetime.fromisoformat(older["timestamp"]) + timedelta(seconds=1))
        calls = unresolved_calls([older, newer])
        at = received("perm-enter", "PermissionRequest") + timedelta(seconds=1)
        ask = ask_of(calls, [request("Bash", "touch probe-enter", at)], at)
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("permission", "toolu_newer"))

    def test_a_refused_call_ends_in_the_transcript(self) -> None:
        """perm-esc: Esc refuses the call; no PostToolUse comes, but the transcript has its result."""
        found = signals_of(hook_line("perm-esc", "PreToolUse"))
        self.assertEqual([c.id for c in pending_calls([], found)], ["toolu_010000000000000000000011"])
        self.assertEqual(pending_calls(transcript("perm-esc", "after-escape"), found), [])

    def test_a_post_tool_use_ends_a_call_the_transcript_still_lists(self) -> None:
        found = signals_of(hook_line("perm-enter", "PreToolUse"), hook_line("perm-enter", "PostToolUse"))
        self.assertEqual(pending_calls([use_entry("perm-enter")], found), [])

    def test_a_subagents_call_is_never_the_windows(self) -> None:
        """subagent: its Bash call (agent_id) is not the window's; the same line without agent_id is."""
        hooked = [signal_at_received(path) for path in sorted(PAYLOADS.glob("subagent--*-PreToolUse.json"))]
        subagents = [line for line in hooked if line.get("agent")]
        self.assertEqual([line["kind"] for line in subagents], ["Bash"])  # a tool the hook's matcher has
        self.assertEqual(pending_calls([], signals_of(*subagents)), [])
        own = {k: v for k, v in subagents[0].items() if k != "agent"}
        self.assertEqual([c.tool for c in pending_calls([], signals_of(own))], ["Bash"])

    def test_a_post_tool_use_line_before_its_pre_tool_use(self) -> None:
        """The hooks are async: a fast call's PostToolUse line can land first."""
        found = signals_of(hook_line("perm-enter", "PostToolUse"), hook_line("perm-enter", "PreToolUse"))
        self.assertEqual(pending_calls([], found), [])

    def test_an_earlier_turns_call_is_left_out(self) -> None:
        stop = {"at": "2026-12-04T18:38:45+00:00", "event": "Stop", "kind": "", "session": SESSION}
        self.assertEqual(pending_calls([], signals_of(hook_line("perm-enter", "PreToolUse"), stop)), [])

    def test_a_write_only_the_hook_told_of(self) -> None:
        path = "/Users/me/acme/notes.md"
        pre = {"at": T0.isoformat(timespec="milliseconds"), "event": "PreToolUse", "kind": "Write"}
        pre |= {"session": SESSION, "tool_use_id": "toolu_w", "detail": path}
        found = signals_of(pre, request("Write", path, T0))
        ask = read_ask(WINDOW, pending_calls([], found), found, T0, T0 + timedelta(seconds=20))
        assert ask is not None
        self.assertEqual((ask.kind, ask.key, ask.body), ("permission", "toolu_w", path))
        self.assertEqual(ask.effect, f"Changes {path}, once.")

    def test_a_question_only_the_hook_told_of_is_a_dialog_with_its_id(self) -> None:
        found = signals_of(hook_line("q-arrows", "PreToolUse"), hook_line("q-arrows", "PermissionRequest"))
        since = received("q-arrows", "PermissionRequest")
        ask = read_ask(WINDOW, pending_calls([], found), found, since, since + timedelta(seconds=20))
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("dialog", "toolu_010000000000000000000029"))
        caught_up = pending_calls([use_entry("q-arrows")], found)
        ask = read_ask(WINDOW, caught_up, found, since, since + timedelta(seconds=20))
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("question", "toolu_010000000000000000000029"))


class TestRecordedFacts(unittest.TestCase):
    def test_permission_labels_and_text_from_the_record(self) -> None:
        markers = FACTS["permission"]["markers"]
        yes_digit = FACTS["permission"]["keys"]["yes"][0]
        self.assertIn(f"{yes_digit}. {claude_prompts.PERMISSION_YES_LABEL}", markers)
        no_row = FACTS["observations"]["perm-text"]["no_row"]
        self.assertEqual(no_row, f"4. {claude_prompts.PERMISSION_NO_LABEL}")
        self.assertIn(f"4. {claude_prompts.PERMISSION_NO_LABEL}", markers)
        self.assertEqual(claude_prompts.PERMISSION_TAKES_TEXT, bool(FACTS["permission"]["keys"].get("text")))

    def test_keys_match_recorded_facts(self) -> None:
        keys = FACTS["permission"]["keys"]
        self.assertEqual(claude_prompts.PERMISSION_YES, tuple(keys["yes"]))
        self.assertEqual(claude_prompts.PERMISSION_NO, tuple(keys["no"]))
        self.assertEqual(claude_prompts.PERMISSION_TEXT, tuple(keys["text"]["pick"]))
        # The text's own Enter is the new prompt's, not a key inside the dialog (the record's note).
        self.assertEqual(keys["text"]["submit"], ["Enter"])
        self.assertIn("then the text sent as a new prompt with Enter", " ".join(FACTS["notes"]))
        self.assertEqual(
            FACTS["observations"]["perm-text"]["no_row_digit"], claude_prompts.PERMISSION_TEXT[0]
        )
        self.assertEqual(FACTS["question"]["pick"], "digit")
        self.assertEqual(claude_prompts.question_keys(2), ("2",))
        self.assertEqual(
            claude_prompts.question_keys(claude_prompts.MAX_OPTIONS), (str(claude_prompts.MAX_OPTIONS),)
        )
        for position in (0, claude_prompts.MAX_OPTIONS + 1):
            with self.subTest(position=position), self.assertRaises(ValueError):
                claude_prompts.question_keys(position)

    def test_profile_answers_with_these_keys(self) -> None:
        reader = claude_state.PROFILE.asks
        assert reader is not None and reader.keys is not None
        self.assertEqual((reader.keys.yes, reader.keys.no), (("1",), ("Escape",)))
        self.assertEqual((reader.keys.text_pick, reader.keys.text_submit), (("4",), ()))
        self.assertTrue(reader.keys.text_as_prompt)
        self.assertIs(reader.keys.question, claude_prompts.question_keys)
        self.assertIs(reader.shows, claude_prompts.screen_shows)


def screen(name: str) -> str:
    return (SCREENS / f"{name}.txt").read_text()


def permission(command: str) -> Ask:
    asked = call("toolu_x", "Bash", {"command": command}, T0)
    return claude_prompts.permission_ask(WINDOW, asked, T0)


DASHES = "╌" * 40  # the rules around a permission's command


def probe_command(screen_name: str) -> str:
    """The command a perm-* or subagent experiment asked to run: touch probe-<its name's last part>."""
    experiment = screen_name.split("-after-", maxsplit=1)[0].removesuffix("-shown")
    return f"touch probe-{experiment.split('-')[-1]}"


def fruit_question() -> Ask:
    """The question the q-* experiments asked, from q-digit's recorded call."""
    recorded = use_entry("q-digit")["message"]["content"][0]
    asked = call(recorded["id"], "AskUserQuestion", recorded["input"], T0)
    ask = claude_prompts.question_ask(WINDOW, asked, T0)
    assert ask is not None
    return ask


class TestVerifiable(unittest.TestCase):
    """ask_verifiable: what screen_shows can ever tell; the rest is answered at the Mac."""

    def test_a_whole_bash_permission_and_a_question_are_verifiable(self) -> None:
        self.assertTrue(claude_prompts.ask_verifiable(permission("touch probe-digit")))
        self.assertTrue(claude_prompts.ask_verifiable(fruit_question()))

    def test_other_tools_and_cut_redacted_or_empty_bodies_are_not(self) -> None:
        bash = permission("touch probe-digit")
        for ask in (
            replace(bash, tool="Edit"),
            replace(bash, tool="Write"),
            replace(bash, tool="WebFetch"),
            replace(bash, tool="mcp__acme__search"),
            replace(bash, body="touch probe-di" + claude_prompts.ELLIPSIS),
            replace(bash, body="touch <token>"),
            replace(bash, body="  "),
            replace(bash, kind="dialog"),
        ):
            with self.subTest(tool=ask.tool, body=ask.body, kind=ask.kind):
                self.assertFalse(claude_prompts.ask_verifiable(ask))


class TestWholeCommand(unittest.TestCase):
    """A Bash command too long for its body, kept whole for the phone (whole_command), and the scope that only
    the agent's hook answers (ask_decidable)."""

    LONG = "npm run export -- " + "--customer acme-" * 60

    def whole(self, tool: str = "Bash", command: str = LONG, detail: str | None = None) -> str:
        return claude_prompts.whole_command(PendingCall("toolu_x", tool, {"command": command}, T0, detail))

    def test_a_long_command_from_the_transcript_is_kept_whole(self) -> None:
        self.assertGreater(len(self.LONG), claude_prompts.BODY_CHARS)
        self.assertEqual(self.whole(), self.LONG)
        ask = claude_prompts.permission_ask(
            WINDOW, PendingCall("toolu_x", "Bash", {"command": self.LONG}, T0), T0
        )
        self.assertEqual((ask.command, len(ask.body)), (self.LONG, claude_prompts.BODY_CHARS))
        self.assertTrue(claude_prompts.ask_decidable(ask))
        self.assertFalse(claude_prompts.ask_verifiable(ask))  # never by keys

    def test_nothing_kept_when_it_is_not_whole_or_not_needed(self) -> None:
        secret = "curl -H 'Authorization: Bearer " + "acme" * 8 + "' " + "x" * 900
        for why, kept in (
            ("short: the body holds it", self.whole(command="touch probe-digit")),
            ("only a hook's short line", self.whole(detail=self.LONG[:200])),
            ("something in it redacted", self.whole(command=secret)),
            ("longer than the phone shows", self.whole(command="x" * (claude_prompts.COMMAND_CHARS + 1))),
            ("another tool", self.whole(tool="Edit")),
        ):
            with self.subTest(why=why):
                self.assertEqual(kept, "")
        self.assertEqual(
            len(self.whole(command="x" * claude_prompts.COMMAND_CHARS)), claude_prompts.COMMAND_CHARS
        )

    def test_decidable_needs_a_bash_permission_with_its_command(self) -> None:
        ask = replace(permission("touch probe-digit"), command=self.LONG)
        self.assertTrue(claude_prompts.ask_decidable(ask))
        for other in (replace(ask, command=""), replace(ask, tool="Edit"), replace(ask, kind="dialog")):
            with self.subTest(tool=other.tool, kind=other.kind, command=bool(other.command)):
                self.assertFalse(claude_prompts.ask_decidable(other))

    def test_the_reader_asks_the_hook_only_for_a_decidable_ask(self) -> None:
        reader = claude_state.PROFILE.asks
        assert reader is not None
        looked: list[bool] = []

        def waits(answer: bool) -> Callable[[], bool]:
            def hook_waits() -> bool:
                looked.append(answer)
                return answer

            return hook_waits

        long_ask = replace(permission("touch probe-digit"), command=self.LONG, body=self.LONG[:599] + "…")
        self.assertTrue(reader.answerable(permission("touch probe-digit"), waits(False)))
        self.assertEqual(looked, [])  # verifiable by keys: the hook is never asked
        self.assertTrue(reader.answerable(long_ask, waits(True)))
        self.assertFalse(reader.answerable(long_ask, waits(False)))
        self.assertFalse(reader.answerable(long_ask))  # by default no hook waits
        self.assertFalse(replace(reader, decide=None).answerable(long_ask, waits(True)))


class TestScreenShows(unittest.TestCase):
    """screen_shows: the recorded markers on the pane, never Claude Code's version."""

    def test_screen_shows_recorded_permission(self) -> None:
        for experiment in ("perm-digit", "perm-enter", "perm-esc", "perm-text", "subagent"):
            with self.subTest(experiment=experiment):
                ask = permission(probe_command(experiment))
                self.assertTrue(claude_prompts.screen_shows(ask, screen(f"{experiment}-shown")))

    def test_another_commands_dialog_is_not_shown(self) -> None:
        """The whole line: "touch probe" is not perm-digit's "touch probe-digit"."""
        for command in ("touch probe", "touch probe-digi", "touch probe-text", "rm probe-digit"):
            with self.subTest(command=command):
                self.assertFalse(claude_prompts.screen_shows(permission(command), screen("perm-digit-shown")))

    def test_a_cut_or_redacted_command_is_not_shown(self) -> None:
        shown = screen("perm-digit-shown")
        asked = permission("touch probe-digit")
        for body in ("touch probe-di" + claude_prompts.ELLIPSIS, "touch probe-di...", ""):
            with self.subTest(body=body):
                self.assertFalse(claude_prompts.screen_shows(replace(asked, body=body), shown))
        redacted = shown.replace("touch probe-digit", "touch <token>")
        self.assertFalse(claude_prompts.screen_shows(permission("touch <token>"), redacted))

    def test_a_multi_line_command_is_shown_whole(self) -> None:
        """Every line of it, not its first alone."""
        ask = permission("touch probe-digit\necho done")
        self.assertFalse(claude_prompts.screen_shows(ask, screen("perm-digit-shown")))
        both = screen("perm-digit-shown").replace(
            " touch probe-digit\n", " touch probe-digit\n echo done\n", 1
        )
        self.assertTrue(claude_prompts.screen_shows(ask, both))

    def test_a_long_command_wrapped_in_the_box_is_shown(self) -> None:
        """A 100-character command, wrapped at a word in the recorded 80-column box (as 2.1.332 wraps the
        prompt and row 2 on the same screen), matches; another command in its place still does not."""
        command = "touch " + " ".join(f"probe-{n:02d}" for n in range(9)) + " probe-extra"
        command = command + "x" * (100 - len(command))
        self.assertEqual(len(command), 100)
        rows = textwrap.wrap(command, 78)
        self.assertGreater(len(rows), 1)
        wrapped = screen("perm-digit-shown").replace(
            " touch probe-digit\n", "".join(f" {row}\n" for row in rows), 1
        )
        self.assertTrue(claude_prompts.screen_shows(permission(command), wrapped))
        self.assertFalse(
            claude_prompts.screen_shows(permission(command.replace("probe-05", "probe-55")), wrapped)
        )
        self.assertFalse(claude_prompts.screen_shows(permission(rows[0]), wrapped))  # its first row is not it

    def test_the_command_is_the_first_line_in_the_dashed_box(self) -> None:
        """Not any line of the dialog: a later line of the command, or the description, is not it."""
        rows = "Do you want to proceed?\n 1. Yes\n 2. Yes, always\n 3. Yes, auto\n 4. No\n"
        two_lines = f"{'─' * 40}\n Bash command\n Run tests\n{DASHES}\n cd sub\n npm test\n{DASHES}\n{rows}"
        self.assertFalse(claude_prompts.screen_shows(permission("npm test"), two_lines))
        self.assertTrue(claude_prompts.screen_shows(permission("cd sub\nnpm test"), two_lines))
        described = f"{'─' * 40}\n Bash command\n npm test\n{DASHES}\n make check\n{DASHES}\n{rows}"
        self.assertFalse(claude_prompts.screen_shows(permission("npm test"), described))
        self.assertTrue(claude_prompts.screen_shows(permission("make check"), described))
        undashed = f"{'─' * 40}\n Bash command\n npm test\n{rows}"
        self.assertFalse(claude_prompts.screen_shows(permission("npm test"), undashed))

    def test_a_yes_no_question_is_not_a_permission(self) -> None:
        """A question laid out as Yes ... No, with its Type something. row after: never a permission's."""
        rows = "Do you want to proceed?\n 1. Yes\n 2. Maybe\n 3. Later\n 4. No\n"
        text = f"{'─' * 40}\n Deploy\n{DASHES}\n touch probe\n{DASHES}\n{rows}"
        self.assertTrue(claude_prompts.screen_shows(permission("touch probe"), text))
        with_other = text + " 5. Type something.\n"
        self.assertFalse(claude_prompts.screen_shows(permission("touch probe"), with_other))

    def test_screen_shows_recorded_question(self) -> None:
        for name in ("q-digit-shown", "q-arrows-shown", "q-other-shown", "q-arrows-after-down1"):
            with self.subTest(name=name):
                self.assertTrue(claude_prompts.screen_shows(fruit_question(), screen(name)))

    def test_screen_shows_refuses_after_answer(self) -> None:
        for name in (
            "perm-digit-after-1",
            "perm-enter-after-enter",
            "perm-esc-after-escape",
            "perm-text-after-pick",
            "perm-text-after-submit",
            "subagent-after-enter",
        ):
            with self.subTest(name=name):
                ask = permission(probe_command(name))
                self.assertFalse(claude_prompts.screen_shows(ask, screen(name)))
        for name in ("q-digit-after-2", "q-arrows-after-enter", "q-other-after-submit"):
            with self.subTest(name=name):
                self.assertFalse(claude_prompts.screen_shows(fruit_question(), screen(name)))

    def test_unknown_screen_is_not_shown(self) -> None:
        for text in (
            "",
            "$ ls\nREADME.md\n",
            "Do you want to make this edit to notes.md?\n 1. Yes\n 3. No\n",
            # Three rows: 4 would pick nothing, so no key is sent.
            "Do you want to proceed?\n 1. Yes\n 2. Yes, and don't ask again\n 3. No\n",
        ):
            with self.subTest(text=text):
                self.assertFalse(claude_prompts.screen_shows(permission("touch probe"), text))
                self.assertFalse(claude_prompts.screen_shows(fruit_question(), text))

    def test_a_question_is_not_another_questions_screen(self) -> None:
        other = call("toolu_o", "AskUserQuestion", question_input(["Pear", "Plum"]), T0)
        ask = claude_prompts.question_ask(WINDOW, other, T0)
        assert ask is not None
        self.assertFalse(claude_prompts.screen_shows(ask, screen("q-digit-shown")))
        # A permission's screen is no question's, nor the other way round.
        self.assertFalse(claude_prompts.screen_shows(fruit_question(), screen("perm-digit-shown")))
        self.assertFalse(claude_prompts.screen_shows(permission("touch probe"), screen("q-digit-shown")))

    def test_a_dialog_is_never_shown(self) -> None:
        dialog = claude_prompts.dialog_ask(WINDOW, "wait-1", "", T0)
        self.assertFalse(claude_prompts.screen_shows(dialog, screen("perm-digit-shown")))


SCREENS_337 = RECORD.parent / "2.1.337" / "screens"
PHONE_QA = (
    "Phone QA test from the orchestrator: did this question reach your phone? Answer from the phone if it is "
    "there (any answer is fine; nothing happens either way)."
)


def asked_question(title: str, options: Sequence[str]) -> Ask:
    labels = [{"label": label, "description": ""} for label in options]
    tool_input = {"questions": [{"question": title, "options": labels}]}
    ask = claude_prompts.question_ask(WINDOW, call("toolu_q", "AskUserQuestion", tool_input, T0), T0)
    assert ask is not None
    return ask


class TestWrappedQuestions(unittest.TestCase):
    """A question's title as the dialog draws it: wrapped at a word, after a bar on 2.1.337 (the relay's
    question that was refused as gone on 2.1.337, tests/fixtures/claude/prompts/2.1.337/screens/)."""

    WRAPPED = (SCREENS_337 / "q-wrapped-shown.txt").read_text()
    OPTIONS = ("Seen on phone", "Not on phone")

    def test_a_wrapped_title_after_a_bar_is_shown(self) -> None:
        self.assertTrue(claude_prompts.screen_shows(asked_question(PHONE_QA, self.OPTIONS), self.WRAPPED))

    def test_the_short_question_of_2_1_337_is_shown(self) -> None:
        shown = (SCREENS_337 / "q-short-shown.txt").read_text()
        self.assertTrue(claude_prompts.screen_shows(fruit_question(), shown))

    def test_a_title_wrapped_without_a_bar_is_shown(self) -> None:
        unbarred = self.WRAPPED.replace("\u2502 ", "  ")
        self.assertTrue(claude_prompts.screen_shows(asked_question(PHONE_QA, self.OPTIONS), unbarred))

    def test_a_cut_or_redacted_title_is_shown_by_what_it_keeps(self) -> None:
        for title in (
            PHONE_QA[:80] + claude_prompts.ELLIPSIS,
            PHONE_QA.replace("orchestrator", "<redacted>"),
            PHONE_QA.replace("phone if", "<email> if"),
        ):
            with self.subTest(title=title[:40]):
                ask = replace(asked_question(PHONE_QA, self.OPTIONS), title=title)
                self.assertTrue(claude_prompts.screen_shows(ask, self.WRAPPED))

    def test_too_little_kept_is_never_shown(self) -> None:
        for title in ("<token> did this reach you?", "Phone" + claude_prompts.ELLIPSIS, "<redacted>"):
            with self.subTest(title=title):
                ask = replace(asked_question(PHONE_QA, self.OPTIONS), title=title)
                self.assertFalse(claude_prompts.screen_shows(ask, self.WRAPPED))

    def test_another_title_or_options_are_not_shown(self) -> None:
        for title, options in (
            (PHONE_QA + " Really?", self.OPTIONS),
            (PHONE_QA.replace("your phone", "your laptop"), self.OPTIONS),
            (PHONE_QA, ("Seen on phone", "Not on laptop")),
            (PHONE_QA, ("Not on phone", "Seen on phone")),
        ):
            with self.subTest(title=title[-20:], options=options):
                self.assertFalse(claude_prompts.screen_shows(asked_question(title, options), self.WRAPPED))

    def test_the_title_lines_are_one_block(self) -> None:
        """A blank line inside what would be the title breaks it: two paragraphs are not one title."""
        split = self.WRAPPED.replace("phone if\n", "phone if\n\n", 1)
        self.assertFalse(claude_prompts.screen_shows(asked_question(PHONE_QA, self.OPTIONS), split))

    def test_every_recorded_question_screen_still_reads_as_before(self) -> None:
        for name in ("q-digit-shown", "q-arrows-shown", "q-other-shown"):
            with self.subTest(name=name):
                self.assertTrue(claude_prompts.screen_shows(fruit_question(), screen(name)))


class TestReader(unittest.TestCase):
    """PROFILE.asks: the window's transcript tail and signals, read for a `sessions --json` agent entry."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.state = self.tmp / "state"
        lines = recorded_signals("perm-digit", keep=2)
        for line in lines:
            signals.append(self.state, WINDOW, line, 1 << 20)
        self.transcript = self.tmp / f"{SESSION}.jsonl"
        self.transcript.write_text("".join(json.dumps(e) + "\n" for e in transcript("perm-digit")))
        record = json.loads((PAYLOADS / "perm-digit--session-record-shown.json").read_text())
        self.agent = {
            "harness": "x",
            "pid": record["pid"],
            "sessionId": SESSION,
            "status": "waiting",
            "statusUpdatedAt": record["statusUpdatedAt"],
            "transcript": str(self.transcript),
        }
        self.now = datetime.fromtimestamp(record["statusUpdatedAt"] / 1000, UTC) + timedelta(seconds=20)

    def test_reads_a_waiting_window(self) -> None:
        reader = claude_state.PROFILE.asks
        assert reader is not None
        self.assertIs(reader.read, claude_state.read_ask)
        ask = claude_state.read_ask(self.agent, self.state, WINDOW, self.now)
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("permission", "toolu_010000000000000000000024"))

    def test_a_window_that_does_not_wait_asks_nothing(self) -> None:
        reader = claude_state.PROFILE.asks
        assert reader is not None
        self.assertIsNone(
            claude_state.read_ask({**self.agent, "status": "busy"}, self.state, WINDOW, self.now)
        )

    def test_own_dialog_reads_as_a_dialog(self) -> None:
        agent = {**self.agent, "waitingFor": agent_files.OWN_DIALOG}
        ask = claude_state.read_ask(agent, self.state, WINDOW, self.now)
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("dialog", f"wait-{self.agent['statusUpdatedAt']}"))
        # A tool's permission prompt (Claude Code's default waitingFor) reads as before.
        agent = {**self.agent, "waitingFor": "permission prompt"}
        ask = claude_state.read_ask(agent, self.state, WINDOW, self.now)
        assert ask is not None
        self.assertEqual(ask.kind, "permission")

    def test_a_start_screen_stand_in_reads_as_a_dialog(self) -> None:
        """What `bosun sessions` lists for an agent with no record yet: no session, transcript or folder."""
        started = int(self.now.timestamp()) - 60
        agent = agent_files.start_screen("claude", 41, started, self.now.timestamp())
        assert agent is not None
        ask = claude_state.read_ask(agent, self.state, WINDOW, self.now)
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("dialog", f"wait-{started * 1000}"))
        self.assertEqual(ask.body, claude_prompts.OWN_SCREEN_BODIES[agent_files.START_SCREEN])

    def test_no_transcript_yet(self) -> None:
        reader = claude_state.PROFILE.asks
        assert reader is not None
        ask = claude_state.read_ask({**self.agent, "transcript": None}, self.state, WINDOW, self.now)
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")
        self.assertEqual(ask.key, f"wait-{self.agent['statusUpdatedAt']}")

    def test_reads_the_call_from_the_hook_when_the_transcript_lags(self) -> None:
        """perm-enter: the transcript on disk lacks the call; the PreToolUse line names it."""
        self.transcript.write_text("".join(json.dumps(e) + "\n" for e in transcript("perm-enter")))
        self.state = self.tmp / "state-enter"
        for line in (hook_line("perm-enter", "PreToolUse"), hook_line("perm-enter", "PermissionRequest")):
            signals.append(self.state, WINDOW, line, 1 << 20)
        since = received("perm-enter", "PermissionRequest")
        agent = {**self.agent, "statusUpdatedAt": int(since.timestamp() * 1000)}
        ask = claude_state.read_ask(agent, self.state, WINDOW, since + timedelta(seconds=1))
        assert ask is not None
        self.assertEqual((ask.kind, ask.key), ("permission", "toolu_010000000000000000000013"))

    def test_tail_keeps_the_newest_entry_however_large(self) -> None:
        big = {
            "type": "assistant",
            "timestamp": "2026-12-04T18:38:02.903Z",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_big",
                        "name": "Write",
                        "input": {"file_path": "a", "content": "x" * 300},
                    }
                ]
            },
        }
        self.transcript.write_text(json.dumps({"type": "user"}) + "\n" + json.dumps(big) + "\n")
        tail = claude_state.transcript_tail(self.transcript, limit=100)
        self.assertEqual([c.id for c in unresolved_calls(tail)], ["toolu_big"])
        self.assertEqual(len(tail), 1)

    def test_watch(self) -> None:
        reader = claude_state.PROFILE.asks
        assert reader is not None
        with mock.patch.object(claude_state, "LIVE_SESSIONS_DIR", self.tmp / "sessions"):
            self.assertEqual(
                reader.watch(self.state),
                (self.state / "signals", self.tmp / "sessions", self.state / "decide"),
            )
            (self.state / "decide" / "acme-api").mkdir(parents=True)
            (self.state / "decide" / "acme-api.taken").touch()  # a file there is no folder to watch
            self.assertEqual(
                reader.watch(self.state)[2:], (self.state / "decide", self.state / "decide" / "acme-api")
            )


if __name__ == "__main__":
    unittest.main()
