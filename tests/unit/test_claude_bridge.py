"""Claude Code's decision bridge (lib/claude_bridge.py): binding a PermissionRequest to its call, the decision
it prints, and the hook end to end over Claude Code 2.1.337's recorded payloads
(tests/fixtures/claude/prompts/2.1.337/payloads/)."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import claude_bridge
import prompt_bridge
import signals
from agent_files import Decision


PAYLOADS = Path(__file__).resolve().parents[2] / "tests/fixtures/claude/prompts/2.1.337/payloads"
WINDOW = "acme-prompts"
T0 = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


def payload(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((PAYLOADS / f"{name}.json").read_text())
    return data


def line(data: Mapping[str, Any], seconds: int = 0) -> dict[str, Any]:
    made = signals.signal_from(data, T0 + timedelta(seconds=seconds))
    assert made is not None
    return made


QUESTION_CALL = payload("q-1-PreToolUse")
QUESTION_REQUEST = payload("q-2-PermissionRequest")
CALL_ID = str(QUESTION_CALL["tool_use_id"])


def bash(event: str, command: str, call: str | None = None) -> dict[str, Any]:
    data = {
        **QUESTION_REQUEST,
        "hook_event_name": event,
        "tool_name": "Bash",
        "tool_input": {"command": command},
    }
    if call:
        data["tool_use_id"] = call
    return data


class Scope(unittest.TestCase):
    def test_the_windows_own_question_and_bash(self) -> None:
        self.assertTrue(claude_bridge.in_scope(QUESTION_REQUEST))
        self.assertTrue(claude_bridge.in_scope(bash("PermissionRequest", "touch x")))

    def test_anything_else_stays_at_the_mac(self) -> None:
        for data in (
            {**QUESTION_REQUEST, "agent_id": "a1"},  # a subagent's prompt
            {**QUESTION_REQUEST, "tool_name": "Edit"},
            {**QUESTION_REQUEST, "hook_event_name": "PreToolUse"},
            {**QUESTION_REQUEST, "tool_input": None},
            {**QUESTION_REQUEST, "session_id": ""},
        ):
            with self.subTest(data={k: data.get(k) for k in ("agent_id", "tool_name", "hook_event_name")}):
                self.assertFalse(claude_bridge.in_scope(data))


class Bind(unittest.TestCase):
    def test_the_recorded_request_binds_to_its_call(self) -> None:
        self.assertEqual(QUESTION_CALL["tool_input"], QUESTION_REQUEST["tool_input"])
        self.assertEqual(claude_bridge.bind(QUESTION_REQUEST, [line(QUESTION_CALL)]), CALL_ID)

    def test_the_second_recorded_question_binds_to_the_second_call(self) -> None:
        entries = [line(payload("q-4-PreToolUse"), 9), line(QUESTION_CALL)]  # newest first
        self.assertEqual(
            claude_bridge.bind(payload("q-5-PermissionRequest"), entries),
            payload("q-4-PreToolUse")["tool_use_id"],
        )

    def test_no_call_or_two_like_it_binds_nothing(self) -> None:
        self.assertIsNone(claude_bridge.bind(QUESTION_REQUEST, []))
        twin = {**QUESTION_CALL, "tool_use_id": "toolu_twin"}
        self.assertIsNone(claude_bridge.bind(QUESTION_REQUEST, [line(twin, 1), line(QUESTION_CALL)]))

    def test_an_ended_call_another_input_a_subagent_or_an_earlier_turn_binds_nothing(self) -> None:
        ended = {**QUESTION_CALL, "hook_event_name": "PostToolUse"}
        self.assertIsNone(claude_bridge.bind(QUESTION_REQUEST, [line(ended, 1), line(QUESTION_CALL)]))
        other = bash("PreToolUse", "touch y", "toolu_y")
        self.assertIsNone(claude_bridge.bind(bash("PermissionRequest", "touch x"), [line(other)]))
        sub = {**bash("PreToolUse", "touch x", "toolu_x"), "agent_id": "a1"}
        self.assertIsNone(claude_bridge.bind(bash("PermissionRequest", "touch x"), [line(sub)]))
        stop = {**QUESTION_REQUEST, "hook_event_name": "Stop"}
        self.assertIsNone(claude_bridge.bind(QUESTION_REQUEST, [line(stop, 1), line(QUESTION_CALL)]))

    def test_the_input_digest_never_holds_the_input(self) -> None:
        recorded = line(bash("PreToolUse", "export TOKEN=abc", "toolu_t"))
        self.assertNotIn("TOKEN=abc", recorded["input_sha"])
        self.assertEqual(len(recorded["input_sha"]), 32)


class Output(unittest.TestCase):
    def test_a_question_by_position_with_its_own_label(self) -> None:
        printed = claude_bridge.output(QUESTION_REQUEST, Decision("option", 2))
        assert printed is not None
        decision = printed["hookSpecificOutput"]["decision"]
        self.assertEqual(printed["hookSpecificOutput"]["hookEventName"], "PermissionRequest")
        self.assertEqual(decision["behavior"], "allow")
        updated = decision["updatedInput"]
        self.assertEqual(updated["questions"], QUESTION_REQUEST["tool_input"]["questions"])
        self.assertEqual(updated["answers"], {"Which fruit should the probe use?": "Banana (Recommended)"})

    def test_bash_yes_and_no(self) -> None:
        request = bash("PermissionRequest", "touch x")
        self.assertEqual(
            claude_bridge.output(request, Decision("yes")),
            {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}},
        )
        denied = claude_bridge.output(request, Decision("no"))
        assert denied is not None
        decision = denied["hookSpecificOutput"]["decision"]
        self.assertEqual((decision["behavior"], decision["message"]), ("deny", "Declined from the phone."))

    def test_an_answer_that_does_not_fit_decides_nothing(self) -> None:
        for request, decision in (
            (QUESTION_REQUEST, Decision("yes")),
            (QUESTION_REQUEST, Decision("option", 4)),
            (QUESTION_REQUEST, Decision("option", None)),
            (bash("PermissionRequest", "touch x"), Decision("option", 1)),
        ):
            with self.subTest(decision=decision):
                self.assertIsNone(claude_bridge.output(request, decision))


class Hook(unittest.TestCase):
    """The hook end to end, its live ports' Claude Code reads replaced; a request bound by its signals."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name)
        signals.append(self.state, WINDOW, line(QUESTION_CALL), 1 << 20)
        self.addCleanup(self.tmp.cleanup)

    def run_hook(self, answer: Decision | None, ended: bool = False) -> str:
        state = self.state

        class Live(claude_bridge.Live):
            def ended(self) -> bool:
                return ended

            def claim(self) -> Decision | None:
                if answer is not None:
                    self.claim = super().claim  # type: ignore[method-assign]
                    prompt_bridge.hand(state, WINDOW, CALL_ID, self.session, answer)
                    return super().claim()
                return None

        with (
            mock.patch.object(claude_bridge, "Live", Live),
            mock.patch.object(claude_bridge, "DEADLINE_SECONDS", 0),
        ):
            said = claude_bridge.hook(WINDOW, QUESTION_REQUEST, self.state)
        self.assertEqual(list(prompt_bridge.window_dir(self.state, WINDOW).iterdir()), [])  # cleared
        return said

    def test_prints_the_handed_answer(self) -> None:
        said = json.loads(self.run_hook(Decision("option", 3)))
        self.assertEqual(
            said["hookSpecificOutput"]["decision"]["updatedInput"]["answers"],
            {"Which fruit should the probe use?": "Cherry"},
        )

    def test_prints_nothing_without_an_answer_or_once_the_call_ended(self) -> None:
        self.assertEqual(self.run_hook(None), "")
        self.assertEqual(self.run_hook(Decision("option", 1), ended=True), "")

    def test_prints_nothing_for_a_request_it_cannot_bind(self) -> None:
        with mock.patch.object(claude_bridge, "BIND_SECONDS", 0):
            other = {**QUESTION_REQUEST, "tool_input": {"questions": []}}
            self.assertEqual(claude_bridge.hook(WINDOW, other, self.state), "")

    def test_main_never_fails_and_prints_only_the_decision(self) -> None:
        stdout, stdin = io.StringIO(), io.StringIO("not json")
        with mock.patch.object(sys, "stdout", stdout), mock.patch.object(sys, "stdin", stdin):
            code = claude_bridge.main(["hook", "--window", WINDOW], {"BOSUN_STATE_DIR": str(self.state)})
        self.assertEqual((code, stdout.getvalue()), (0, ""))
        logs = Path(self.tmp.name) / "logs"
        stdin = io.StringIO(json.dumps(QUESTION_REQUEST))
        with (
            mock.patch.object(sys, "stdout", stdout),
            mock.patch.object(sys, "stdin", stdin),
            mock.patch.object(claude_bridge, "hook", side_effect=RuntimeError("boom")),
        ):
            env = {"BOSUN_STATE_DIR": str(self.state), "BOSUN_LOG_DIR": str(logs)}
            self.assertEqual(claude_bridge.main(["hook", "--window", WINDOW], env), 0)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("ERROR", "".join(p.read_text() for p in logs.glob("hook-*.log")))


if __name__ == "__main__":
    unittest.main()
