"""Codex's approval of a command, answered from the phone or the orchestrator's chat (lib/codex_asks.py, and
lib/codex_state.py's record): the unanswered call in the session file, the command the dialog shows, the
record that reads waiting and names it, the card, and the answer through phone_answer's own path over the
screens Codex 0.178.0 drew (tests/sandbox/live.sh's adopt-facts, its question probe)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import codex_asks
import codex_state
import phone_answer
from agent_files import Ask
from codex_asks import Pending
from test_phone_answer import ID, FakePorts


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/codex"
WINDOW = "api"
FIRST = "touch /Users/admin/fx-question"
SECOND = "touch /Users/admin/fx-question-3"  # the second of a turn's two asks: the first answered
LONG = "echo " + "acme" * 60 + " > /Users/admin/fx-question-long"
SECOND_CALL = "call_4943b2f965794d37a5980edc51d055cc"
LONG_CALL = "call_335f6950e8f54bdb81cb8a6f8892f710"
ASKED_AT = 1_700_000_005_000
MARK = "\u203a"  # Codex's mark before the highlighted choice
SOCKET = "/private/var/bosun-test.sock"  # never opened: tmux is a mock here
REDACTED = "mail someone@example.com < notes.txt"  # redaction changes it


def screen(name: str) -> str:
    return (FIXTURES / "screens" / name).read_text()


def rollout(name: str) -> Path:
    return FIXTURES / "rollouts" / name


APPROVAL = screen("approval-0.178.0.txt")
APPROVAL_ANSI = screen("approval-0.178.0.ansi")
SECOND_SCREEN = screen("approval-second-0.178.0.txt")
LONG_SCREEN = screen("approval-long-0.178.0.txt")


def pending(*commands: str, call_id: str = "call_1") -> Pending:
    return Pending(call_id, ASKED_AT, commands)


def agent(command: str | None = FIRST, key: str = "codex-0123456789ab") -> dict[str, Any]:
    found: dict[str, Any] = {"status": "waiting", "sessionId": "s-1", "statusUpdatedAt": ASKED_AT}
    return {**found, "askedCommand": command, "askedKey": key} if command is not None else found


def card(command: str | None = FIRST) -> Ask:
    ask = codex_asks.read_ask(agent(command), Path("/nonexistent"), WINDOW)
    assert ask is not None
    return ask


def dialog(command: str, reason: str = "Allow it?", yes_row: str = MARK + " 1. Yes, proceed (y)") -> str:
    """A screen with Codex's dialog about <command>, as 0.178.0 draws it."""
    return "\n".join(
        [
            "• I'll request approval.",
            "  Would you like to run the following command?",
            "  Environment: local",
            f"  Reason: {reason}",
            f"  $ {command}",
            yes_row,
            f"  2. Yes, and don't ask again for commands that start with `{command}` (p)",
            "  3. No, and tell Codex what to do differently (esc)",
            "  Press enter to confirm or esc to cancel",
            "",
        ]
    )


class SessionFileTest(unittest.TestCase):
    def test_the_call_that_asks_is_the_one_with_no_output(self) -> None:
        calls = codex_asks.unanswered(rollout("approval-second-0.178.0.jsonl"))
        self.assertEqual([(call.call_id, call.commands) for call in calls], [(SECOND_CALL, (SECOND,))])
        self.assertIsNotNone(calls[0].at)

    def test_a_long_command_is_read_whole(self) -> None:
        calls = codex_asks.unanswered(rollout("approval-long-0.178.0.jsonl"))
        self.assertEqual([(call.call_id, call.commands) for call in calls], [(LONG_CALL, (LONG,))])

    def test_only_the_running_turn_is_read(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rollout.jsonl"
            call = {"type": "response_item", "payload": {"type": "function_call", "call_id": "c1"}}
            started = {"type": "event_msg", "payload": {"type": "task_started"}}
            path.write_text("".join(json.dumps(entry) + "\n" for entry in (call, started)))
            self.assertEqual(codex_asks.unanswered(path), ())
            self.assertEqual(codex_asks.unanswered(Path(folder) / "none.jsonl"), ())

    def test_code_mode_commands_are_json_strings_only(self) -> None:
        code = 'await tools.exec_command({cmd:"printf \\"a\\\\n\\"", x:1}); tools.exec_command({"cmd": "ls"})'
        self.assertEqual(codex_asks.js_commands(code), ('printf "a\\n"', "ls"))
        self.assertEqual(codex_asks.js_commands("tools.exec_command({cmd:'ls'})"), ())
        self.assertEqual(codex_asks.js_commands('tools.exec_command({cmd:"touch " + name})'), ("touch ",))
        self.assertEqual(codex_asks.js_commands('tools.exec_command({cmd:"\\x41"})'), ())  # no JSON escape

    def test_a_function_call_names_its_cmd(self) -> None:
        self.assertEqual(codex_asks.json_commands('{"cmd": "ls -a"}'), ("ls -a",))
        self.assertEqual(codex_asks.json_commands('{"command": "ls"}'), ("ls",))
        self.assertEqual(codex_asks.json_commands('{"command": ["bash", "-lc", "ls"]}'), ())
        self.assertEqual(codex_asks.json_commands("not json"), ())


class ScreenTest(unittest.TestCase):
    def test_the_recorded_dialogs_ask_about_their_commands(self) -> None:
        for shown, command in (
            (APPROVAL, FIRST),
            (APPROVAL_ANSI, FIRST),
            (SECOND_SCREEN, SECOND),
            (screen("approval-second-0.178.0.ansi"), SECOND),
            (LONG_SCREEN, LONG),
        ):
            with self.subTest(command=command[:30]):
                found = codex_asks.asked(shown, [pending(command, "other")])
                self.assertEqual(found and found[1], command)

    def test_no_other_screen_asks_about_a_command(self) -> None:
        for name in (
            "approval-cancelled-0.178.0.txt",
            "trust-0.174.0.txt",
            "open-elsewhere-0.174.0.txt",
            "paste-in-box-0.174.0.txt",
            "idle-0.174.0.ansi",
        ):
            with self.subTest(name=name):
                self.assertIsNone(codex_asks.shown_command(screen(name)))

    def test_the_command_is_the_dialog_s_last(self) -> None:
        injected = dialog("touch b", reason="fine\n  $ touch a")  # a reason drawn as if it were a command
        found = codex_asks.asked(injected, [pending("touch a", "touch b")])
        self.assertEqual(found and found[1], "touch b")
        self.assertIsNone(codex_asks.asked(injected, [pending("touch a")]))

    def test_two_commands_it_could_be_answer_nothing(self) -> None:
        shown = dialog("echo $ touch y")
        self.assertIsNone(codex_asks.asked(shown, [pending("echo $ touch y", "touch y")]))
        self.assertIsNone(codex_asks.asked(shown, [pending("echo $ touch y"), pending("touch y")]))

    def test_a_command_of_no_unanswered_call_is_none(self) -> None:
        self.assertIsNone(codex_asks.asked(APPROVAL, [pending("touch /Users/admin/other")]))
        self.assertIsNone(codex_asks.asked(APPROVAL, []))

    def test_the_cursor_off_yes_or_no_footer_is_no_dialog(self) -> None:
        self.assertIsNotNone(codex_asks.shown_command(dialog("ls")))
        self.assertIsNone(codex_asks.shown_command(dialog("ls", yes_row="  1. Yes, proceed (y)")))
        self.assertIsNone(codex_asks.shown_command(dialog("ls").replace("Press enter to confirm", "")))
        self.assertIsNone(codex_asks.shown_command(dialog("ls").replace("3. No,", "3. Maybe,")))
        self.assertIsNone(codex_asks.shown_command(dialog("ls") + MARK + " typed below\n"))

    def test_a_key_is_the_call_and_command(self) -> None:
        key = codex_asks.ask_key("call_1", "ls")
        self.assertEqual(key, codex_asks.ask_key("call_1", "ls"))
        self.assertNotEqual(key, codex_asks.ask_key("call_2", "ls"))
        self.assertNotEqual(key, codex_asks.ask_key("call_1", "ls -a"))
        self.assertTrue(key.startswith(codex_asks.KEY_PREFIX))


class CardTest(unittest.TestCase):
    def test_a_named_command_is_a_permission_the_phone_answers(self) -> None:
        ask = card()
        expected = ("permission", "Codex", FIRST, "Allow", "Deny")
        self.assertEqual((ask.kind, ask.tool, ask.body, ask.yes, ask.no), expected)
        self.assertEqual(ask.title, f"{WINDOW} asks to run a command")
        self.assertTrue(codex_asks.READER.answerable(ask))

    def test_no_named_command_or_one_the_phone_cannot_show_is_a_dialog(self) -> None:
        for command in (None, REDACTED, "echo " + "x" * codex_asks.BODY_CHARS):
            with self.subTest(command=str(command)[:20]):
                ask = card(command)
                self.assertEqual((ask.kind, ask.yes, ask.effect), ("dialog", None, codex_asks.AT_THE_MAC))
                self.assertFalse(codex_asks.READER.answerable(ask))

    def test_a_window_that_does_not_wait_asks_nothing(self) -> None:
        self.assertIsNone(codex_asks.read_ask({**agent(), "status": "busy"}, Path("/nonexistent"), WINDOW))

    def test_the_screen_shows_its_command_only(self) -> None:
        self.assertTrue(codex_asks.screen_shows(card(), APPROVAL))
        self.assertTrue(codex_asks.screen_shows(card(LONG), LONG_SCREEN))
        self.assertFalse(codex_asks.screen_shows(card(SECOND), APPROVAL))
        self.assertFalse(codex_asks.screen_shows(card(), screen("approval-cancelled-0.178.0.txt")))
        self.assertFalse(codex_asks.screen_shows(card(None), APPROVAL))


class RecordTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        environment = mock.patch.dict(os.environ, {"BOSUN_STATE_DIR": str(self.state)})
        environment.start()
        self.addCleanup(environment.stop)

    def asking(self, shown: str | None, name: str = "approval-second-0.178.0.jsonl") -> dict[str, Any]:
        with mock.patch.object(codex_state, "window_screen", return_value=shown) as looked:
            found = codex_state.asking(rollout(name), WINDOW)
        self.looked = looked.called
        return found

    def test_the_dialog_about_the_unanswered_call_reads_waiting_and_names_it(self) -> None:
        found = self.asking(SECOND_SCREEN)
        self.assertEqual(found["status"], "waiting")
        self.assertEqual(found["askedCommand"], SECOND)
        self.assertEqual(found["askedKey"], codex_asks.ask_key(SECOND_CALL, SECOND))
        self.assertEqual(found["statusUpdatedAt"], codex_asks.epoch_ms("2026-12-16T15:56:43.495Z"))

    def test_another_question_reads_waiting_with_no_command(self) -> None:
        found = self.asking(APPROVAL)  # a dialog about another command than the call's
        self.assertEqual(found["status"], "waiting")
        self.assertNotIn("askedCommand", found)

    def test_no_question_or_no_screen_adds_nothing(self) -> None:
        self.assertEqual(self.asking(screen("approval-cancelled-0.178.0.txt")), {})
        self.assertEqual(self.asking(None), {})

    def test_no_unanswered_call_never_looks_at_the_screen(self) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl") as empty:
            with mock.patch.object(codex_state, "window_screen") as looked:
                self.assertEqual(codex_state.asking(Path(empty.name), WINDOW), {})
            self.assertFalse(looked.called)

    def test_a_launch_records_its_pane_and_the_screen_is_read_there(self) -> None:
        codex_state.launched(WINDOW, "%3", SOCKET)
        recorded = json.loads(codex_state.pane_path(WINDOW).read_text())
        self.assertEqual(recorded, {"pane": "%3", "socket": SOCKET})
        done = subprocess.CompletedProcess([], 0, "screen", "")
        with mock.patch("subprocess.run", return_value=done) as run:
            self.assertEqual(codex_state.window_screen(WINDOW), "screen")
        self.assertEqual(run.call_args.args[0], ["tmux", "-S", SOCKET, "capture-pane", "-p", "-t", "%3"])
        codex_state.launched(WINDOW, "", "")  # outside tmux: the last pane goes
        with mock.patch("subprocess.run") as run:
            self.assertIsNone(codex_state.window_screen(WINDOW))
        self.assertFalse(run.called)

    def test_a_window_name_is_no_path(self) -> None:
        for name in ("", "..", "a/b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                codex_state.launched(name, "%1", SOCKET)
        self.assertIsNone(codex_state.window_screen("a/b"))

    def test_a_busy_record_names_what_it_asks(self) -> None:
        notify = '-c notify=["/bin/bosun","hook","turn-end","--window","api","--conversation","api-2"]'
        path = rollout("approval-second-0.178.0.jsonl")
        with (
            mock.patch.object(codex_state, "session_meta", return_value={"id": "s-1"}),
            mock.patch.object(codex_state, "command_line", return_value=f"codex {notify}"),
            mock.patch.object(codex_state, "window_screen", return_value=SECOND_SCREEN) as looked,
        ):
            record = codex_state.build_record(41, path, None)
        looked.assert_called_once_with(WINDOW)
        self.assertEqual((record["status"], record["askedCommand"]), ("waiting", SECOND))
        ask = codex_asks.read_ask(record, self.state, WINDOW)
        assert ask is not None
        self.assertTrue(codex_asks.READER.answerable(ask))
        self.assertTrue(codex_asks.screen_shows(ask, SECOND_SCREEN))

    def test_the_profile_reads_and_answers_its_asks(self) -> None:
        self.assertIs(codex_state.PROFILE.asks, codex_asks.READER)
        self.assertIn("waiting", codex_state.PROFILE.statuses)
        self.assertIn(codex_state.PANES_DIR, codex_state.PROFILE.state_files)


class AnswerTest(unittest.TestCase):
    """phone_answer's own path (the phone's Allow, and `bosun phone allow|deny` on the owner's words in the
    orchestrator's chat), over fake ports with Codex's reader and the recorded screen."""

    def ports(self, ask: Ask, screens: list[str], **kw: Any) -> FakePorts:
        return FakePorts(ask, screens, reader_=codex_asks.READER, reads=[(ID, ask), None], **kw)

    def test_allow_is_enter_on_the_highlighted_yes(self) -> None:
        ports = self.ports(card(), [APPROVAL, screen("approval-cancelled-0.178.0.txt")])
        outcome = phone_answer.answer(ID, "Allow", None, ports)
        self.assertEqual((outcome.exit, outcome.confirmed), (0, True))
        self.assertEqual(ports.pressed(), ["Enter"])

    def test_deny_is_escape(self) -> None:
        ports = self.ports(card(), [APPROVAL, screen("approval-cancelled-0.178.0.txt")])
        self.assertEqual(phone_answer.answer(ID, "Deny", None, ports).exit, 0)
        self.assertEqual(ports.pressed(), ["Escape"])

    def test_a_changed_screen_presses_nothing(self) -> None:
        for shown in (SECOND_SCREEN, screen("approval-cancelled-0.178.0.txt")):
            with self.subTest(shown=shown[-60:]):
                ports = self.ports(card(), [shown])
                outcome = phone_answer.answer(ID, "Allow", None, ports)
                self.assertEqual((outcome.exit, outcome.reason, ports.pressed()), (3, "unverifiable", []))

    def test_text_is_refused(self) -> None:
        ports = self.ports(card(), [APPROVAL])
        self.assertEqual(phone_answer.answer(ID, None, "use -l", ports).exit, 4)
        self.assertEqual(ports.pressed(), [])

    def test_a_dialog_at_the_mac_is_never_answered(self) -> None:
        ports = self.ports(replace(card(None)), [APPROVAL])
        outcome = phone_answer.answer(ID, "Allow", None, ports)
        self.assertNotEqual(outcome.exit, 0)
        self.assertEqual(ports.pressed(), [])


if __name__ == "__main__":
    unittest.main()
