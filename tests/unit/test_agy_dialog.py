"""agy's own permission dialog answered by keys (lib/agy_asks.py, lib/agy_state.py): the command its hook left
to agy, put in the record only while the screen shows the dialog about it; the card; the screen check before
each key; and the answer through phone_answer's own path, where a command bosun's hook holds never falls to
keys."""

from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agent_files
import agy_asks
import agy_state
import phone_answer
from agent_files import Ask
from test_phone_answer import ID, FakePorts


SCREEN = (Path(__file__).resolve().parents[2] / "tests/fixtures/agy/screens/dialog.ansi").read_text()
COMMAND = "ls -a"  # what the recorded dialog asks about
ASKED_AT = 1_700_000_005_000
WINDOW = "repo"
REDACTED = "mail someone@example.com < notes.txt"  # redaction changes it


def agent(command: str | None = COMMAND, since: int = ASKED_AT) -> dict[str, Any]:
    found: dict[str, Any] = {"status": "waiting", "sessionId": "s-1", "statusUpdatedAt": since}
    return {**found, "askedCommand": command} if command is not None else found


def dialog(command: str = COMMAND) -> Ask:
    with tempfile.TemporaryDirectory() as state:
        ask = agy_asks.read_ask(agent(command), Path(state), WINDOW)
    assert ask is not None
    return ask


def hold(command: str = COMMAND) -> Ask:
    return replace(dialog(command), key="call_10971969990992817912")


def screen_with(command_lines: list[str], yes_row: str = "> 1. Yes, run command") -> str:
    head = SCREEN[: SCREEN.rindex("Requesting permission for:")]
    rows = [
        "Requesting permission for:",
        *command_lines,
        "",
        "Run this command?",
        yes_row,
        "  2. Yes, and always allow in this conversation for commands that start with 'ls'",
        "  4. No, cancel",
        "",
        "  ↑/↓ Navigate · tab Amend · ctrl+g edit/expand command",
        "esc to cancel",
    ]
    return head + "\n".join(rows) + "\n"


class CardTest(unittest.TestCase):
    def test_the_dialog_about_a_recorded_command_is_a_permission(self) -> None:
        ask = dialog()
        self.assertEqual(
            (ask.key, ask.kind, ask.tool, ask.body, ask.yes, ask.no, ask.command),
            (f"wait-{ASKED_AT}", "permission", "run_command", COMMAND, "Allow", "Deny", ""),
        )
        self.assertEqual(ask.started, datetime.fromtimestamp(ASKED_AT / 1000, UTC))
        self.assertEqual(ask.effect, agy_asks.DIALOG_EFFECT)
        self.assertLessEqual(len(ask.effect), 300)
        self.assertTrue(agy_asks.READER.answerable(ask))
        self.assertFalse(agy_asks.decidable(ask))

    def test_git_and_gh_are_answered_too(self) -> None:
        ask = dialog("git push -u origin work && gh pr create --fill")
        self.assertEqual(ask.kind, "permission")
        self.assertTrue(agy_asks.READER.answerable(ask))

    def test_no_recorded_command_is_a_dialog_at_the_mac(self) -> None:
        with tempfile.TemporaryDirectory() as state:
            ask = agy_asks.read_ask(agent(None), Path(state), WINDOW)
        assert ask is not None
        self.assertEqual((ask.kind, ask.yes, ask.body), ("dialog", None, agy_asks.DIALOG_BODY))

    def test_an_agy_typed_in_the_shell_says_so_on_its_card(self) -> None:
        """What `bosun sessions` lists for an agy bosun's launch did not start (task:2026-12-21/srf21m)."""
        started = agent_files.start_screen("agy", 41, 1_800_000_000.0, 1_800_000_001.0, outside=True)
        assert started is not None
        with tempfile.TemporaryDirectory() as state:
            ask = agy_asks.read_ask(started, Path(state), WINDOW)
        assert ask is not None
        self.assertEqual((ask.kind, ask.yes, ask.body), ("dialog", None, agent_files.STARTED_OUTSIDE_BODY))

    def test_a_command_too_long_or_with_a_secret_stays_at_the_mac(self) -> None:
        for command in ("echo " + "x" * agy_asks.BODY_CHARS, REDACTED):
            with self.subTest(command=command[:20]):
                ask = dialog(command)
                self.assertEqual((ask.kind, ask.yes, ask.effect), ("dialog", None, agy_asks.AT_THE_MAC))
                self.assertFalse(agy_asks.READER.answerable(ask))

    def test_a_command_bosuns_hook_holds_is_never_answered_by_keys(self) -> None:
        ask = hold()
        self.assertFalse(agy_asks.verifiable(ask))
        self.assertFalse(agy_asks.screen_shows(ask, SCREEN))
        self.assertTrue(agy_asks.decidable(ask))


class ScreenTest(unittest.TestCase):
    def test_the_recorded_dialog_shows(self) -> None:
        self.assertTrue(agy_asks.screen_shows(dialog(), SCREEN))
        self.assertTrue(agy_asks.dialog_on_screen(SCREEN, COMMAND))

    def test_another_command_does_not(self) -> None:
        for command in ("ls -al", "ls", "rm -a"):
            with self.subTest(command=command):
                self.assertFalse(agy_asks.screen_shows(dialog(command), SCREEN))

    def test_a_wrapped_command_shows(self) -> None:
        command = "git push -u origin work && gh pr create --fill --base main"
        wrapped = screen_with(["   git push -u origin work && gh pr cre", "   ate --fill --base main"])
        self.assertTrue(agy_asks.screen_shows(dialog(command), wrapped))

    def test_the_cursor_off_yes_or_no_footer_does_not(self) -> None:
        moved = screen_with(["   ls -a"], yes_row="  1. Yes, run command")
        self.assertFalse(agy_asks.screen_shows(dialog(), moved))
        amended = screen_with(["   ls -a"]).replace("esc to cancel", "")
        self.assertFalse(agy_asks.screen_shows(dialog(), amended))
        self.assertFalse(agy_asks.screen_shows(dialog(), SCREEN.replace("Run this command?", "Edit it")))

    def test_only_the_last_dialog_counts(self) -> None:
        older = screen_with(["   ls -a"])
        newer = older + screen_with(["   rm -rf build"])[len(SCREEN[: SCREEN.rindex("Requesting")]) :]
        self.assertFalse(agy_asks.screen_shows(dialog(), newer))
        self.assertTrue(agy_asks.screen_shows(dialog("rm -rf build"), newer))


class RecordTest(unittest.TestCase):
    status: ClassVar[dict[str, Any]] = {
        "askedAt": ASKED_AT,
        "askedCommand": COMMAND,
        "pane": "%1",
        "socket": "s",
    }

    def command(self, screen: str | None, status: dict[str, Any] | None = None, **kw: Any) -> str | None:
        shown, since = kw.get("shown", agy_state.WAITING), kw.get("since", ASKED_AT)
        with mock.patch.object(agy_state, "screen_of", return_value=screen):
            return agy_state.dialog_command(status or self.status, shown, since)

    def test_named_while_the_screen_shows_its_dialog(self) -> None:
        self.assertEqual(self.command(SCREEN), COMMAND)

    def test_otherwise_not(self) -> None:
        self.assertIsNone(self.command(None))
        self.assertIsNone(self.command(SCREEN.replace("ls -a", "ls -l")))
        self.assertIsNone(self.command(SCREEN, since=ASKED_AT + 1))  # a later wait: not that command's
        self.assertIsNone(self.command(SCREEN, shown=agy_state.BUSY))
        secret = {**self.status, "askedCommand": REDACTED}
        self.assertIsNone(self.command(SCREEN, secret))

    def test_a_launch_forgets_it(self) -> None:
        self.assertIn("askedCommand", agy_state.RUN_FIELDS)


class AnswerTest(unittest.TestCase):
    """phone_answer's own path, over fake ports with agy's reader and the recorded screen."""

    def ports(self, ask: Ask, screens: list[str], **kw: Any) -> FakePorts:
        return FakePorts(ask, screens, reader_=agy_asks.READER, reads=[(ID, ask), None], **kw)

    def test_allow_is_enter_on_the_highlighted_yes(self) -> None:
        ports = self.ports(dialog(), [SCREEN, "after"])
        outcome = phone_answer.answer(ID, "Allow", None, ports)
        self.assertEqual((outcome.exit, outcome.confirmed), (0, True))
        self.assertEqual(ports.pressed(), ["Enter"])

    def test_deny_is_escape(self) -> None:
        ports = self.ports(dialog(), [SCREEN, "after"])
        self.assertEqual(phone_answer.answer(ID, "Deny", None, ports).exit, 0)
        self.assertEqual(ports.pressed(), ["Escape"])

    def test_a_changed_screen_presses_nothing(self) -> None:
        ports = self.ports(dialog(), [SCREEN.replace("ls -a", "ls -l")])
        outcome = phone_answer.answer(ID, "Allow", None, ports)
        self.assertEqual((outcome.exit, outcome.reason, ports.pressed()), (3, "unverifiable", []))

    def test_text_is_refused(self) -> None:
        ports = self.ports(dialog(), [SCREEN])
        self.assertEqual(phone_answer.answer(ID, None, "use -l", ports).exit, 4)
        self.assertEqual(ports.pressed(), [])

    def test_a_held_command_whose_hook_is_gone_never_falls_to_keys(self) -> None:
        ports = FakePorts(hold(), [SCREEN], reader_=agy_asks.READER)
        outcome = phone_answer.answer(ID, "Allow", None, ports)
        self.assertEqual((outcome.exit, ports.pressed()), (3, []))

    def test_a_held_command_is_handed_to_its_hook(self) -> None:
        ports = FakePorts(hold(), [SCREEN], reader_=agy_asks.READER, hook="takes")
        self.assertEqual(phone_answer.answer(ID, "Allow", None, ports).exit, 0)
        self.assertEqual((ports.pressed(), [d.choice for d in ports.handed]), ([], ["yes"]))


if __name__ == "__main__":
    unittest.main()
