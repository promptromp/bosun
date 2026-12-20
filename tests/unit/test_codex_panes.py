"""Codex's panes side by side (lib/codex_panes.py) and the phone's readers with a sidebar open
(lib/codex_asks.py). A live 0.179.0 draws its approval dialog over the whole screen, the sidebar hidden, and
the dialog takes the keys whatever the focus (approval-sidebar-open-0.179.0.ansi, from the live part
codex-asks). Anything drawn beside the sidebar is read in its own pane and answered only while the sidebar
says at its foot that it does not have the keys: built here from 0.178.0's dialog and questions beside
0.179.0's sidebar showing a file (tests/unit/test_pane_input.py's), its foot unfocused or focused."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import codex_asks
import codex_panes
import phone_answer
from agent_files import Ask
from test_codex_asks import (
    APPROVAL,
    APPROVAL_ANSI,
    SECOND,
    SECOND_SCREEN,
    card as command_card,
    rollout,
    screen,
)
from test_codex_questions import ASIDE, ASIDE_ANSWERED, ASIDE_OPEN, PLAN, PLAN_ANSWERED, card as question_card
from test_pane_input import DIM_BAR, FOCUSED, SIDEBAR, pad
from test_phone_answer import ID, FakePorts


CANCELLED = screen("approval-cancelled-0.178.0.txt")
SIDEBAR_OPEN = screen("approval-sidebar-open-0.179.0.ansi")  # the dialog with the sidebar open, hidden
BESIDE = "touch /Users/admin/cx-beside"
UNKNOWN_FOOT = [*SIDEBAR[:-1], "Command Center"]  # a pane whose foot says nothing of the keys


def beside(conversation: str, sidebar: list[str]) -> str:
    """<conversation> (a screen) with <sidebar> to its right behind 0.179's divider, its foot last."""
    rows = conversation.rstrip("\n").splitlines()
    width = max(len(codex_asks.plain(row)) for row in rows) + 2
    side = ([""] * len(rows) + sidebar)[-len(rows) :]
    return (
        "\n".join(f"{pad(row, width)}{DIM_BAR} {text}" for row, text in zip(rows, side, strict=True)) + "\n"
    )


class KeysTest(unittest.TestCase):
    def test_one_pane_has_the_keys(self) -> None:
        self.assertTrue(codex_panes.shown_with_keys(APPROVAL, lambda pane: "Would you like" in pane))

    def test_the_conversation_has_them_beside_a_sidebar_that_says_it_does_not(self) -> None:
        def shows(pane: str) -> bool:
            return "Would you like" in pane

        self.assertTrue(codex_panes.shown_with_keys(beside(APPROVAL, SIDEBAR), shows))
        self.assertFalse(codex_panes.shown_with_keys(beside(APPROVAL, FOCUSED), shows))
        self.assertFalse(codex_panes.shown_with_keys(beside(APPROVAL, UNKNOWN_FOOT), shows))

    def test_nothing_shown_has_no_keys(self) -> None:
        self.assertFalse(codex_panes.shown_with_keys(beside(APPROVAL, SIDEBAR), lambda pane: False))

    def test_each_pane_is_a_screen_of_its_own(self) -> None:
        conversation, sidebar = codex_panes.pane_screens(beside(APPROVAL, SIDEBAR))
        self.assertIn("Would you like to run the following command?", conversation)
        self.assertNotIn("Spread", conversation)
        self.assertIn("focus sidebar", sidebar)
        self.assertEqual(codex_panes.pane_screens(APPROVAL), [APPROVAL.rstrip("\n")])


class LiveDialogTest(unittest.TestCase):
    """0.179.0's dialog with the sidebar open: one pane, read and answered as 0.178.0's."""

    def test_it_is_one_pane_that_names_its_command(self) -> None:
        self.assertEqual(len(codex_panes.pane_screens(SIDEBAR_OPEN)), 1)
        turn = codex_asks.Turn(pending=(codex_asks.Pending("call_1", 1, (BESIDE,)),))
        self.assertEqual(codex_asks.asked_fields(SIDEBAR_OPEN, turn)["askedCommand"], BESIDE)

    def test_the_phone_answers_it(self) -> None:
        self.assertTrue(codex_asks.screen_shows(command_card(BESIDE), SIDEBAR_OPEN))
        ports = FakePorts(command_card(BESIDE), [SIDEBAR_OPEN, CANCELLED], reader_=codex_asks.READER)
        ports.reads = [(ID, ports.ask), None]
        self.assertEqual(phone_answer.answer(ID, "Allow", None, ports).exit, 0)
        self.assertEqual(ports.pressed(), ["Enter"])


class RecordTest(unittest.TestCase):
    """What the window's record names is read in the conversation's pane, whichever pane has the keys."""

    def test_the_dialog_beside_a_sidebar_names_its_command(self) -> None:
        turn = codex_asks.read_turn(rollout("approval-second-0.178.0.jsonl"))
        alone = codex_asks.asked_fields(SECOND_SCREEN, turn)
        self.assertEqual(alone["askedCommand"], SECOND)
        for sidebar in (SIDEBAR, FOCUSED):
            with self.subTest(foot=sidebar[-1]):
                self.assertEqual(codex_asks.asked_fields(beside(SECOND_SCREEN, sidebar), turn), alone)

    def test_a_question_beside_a_sidebar_is_named(self) -> None:
        for shown, name in ((PLAN, "question-plan-0.178.0.jsonl"), (ASIDE, "question-aside-0.178.0.jsonl")):
            turn = codex_asks.read_turn(rollout(name))
            with self.subTest(name=name):
                alone = codex_asks.asked_fields(shown, turn)
                self.assertIn("askedQuestion", alone)
                self.assertEqual(codex_asks.asked_fields(beside(shown, SIDEBAR), turn), alone)


class ShowsTest(unittest.TestCase):
    def test_the_dialog_shows_beside_a_sidebar_without_the_keys(self) -> None:
        for shown in (APPROVAL, APPROVAL_ANSI):
            with self.subTest(escapes="\x1b" in shown):
                self.assertTrue(codex_asks.screen_shows(command_card(), beside(shown, SIDEBAR)))
                self.assertFalse(codex_asks.screen_shows(command_card(), beside(shown, FOCUSED)))
                self.assertFalse(codex_asks.screen_shows(command_card(), beside(shown, UNKNOWN_FOOT)))

    def test_a_question_is_ready_for_its_keys_only_while_the_sidebar_lacks_them(self) -> None:
        aside = question_card(True)
        self.assertTrue(codex_asks.ready_for(aside, beside(ASIDE, SIDEBAR), "S-Left"))
        self.assertFalse(codex_asks.ready_for(aside, beside(ASIDE, FOCUSED), "S-Left"))
        self.assertTrue(codex_asks.ready_for(aside, beside(ASIDE_OPEN, SIDEBAR), "1"))
        self.assertFalse(codex_asks.ready_for(aside, beside(ASIDE_OPEN, FOCUSED), "1"))
        self.assertTrue(codex_asks.ready_for(question_card(False), beside(PLAN, SIDEBAR), "1"))


class AnswerTest(unittest.TestCase):
    """phone_answer's own path over fake ports, beside a sidebar."""

    def ports(self, ask: Ask, screens: list[str]) -> FakePorts:
        return FakePorts(ask, screens, reader_=codex_asks.READER, reads=[(ID, ask), None])

    def test_allow_beside_a_sidebar_without_the_keys(self) -> None:
        ports = self.ports(command_card(), [beside(APPROVAL, SIDEBAR), beside(CANCELLED, SIDEBAR)])
        outcome = phone_answer.answer(ID, "Allow", None, ports)
        self.assertEqual((outcome.exit, outcome.confirmed), (0, True))
        self.assertEqual(ports.pressed(), ["Enter"])

    def test_a_sidebar_with_the_keys_gets_none(self) -> None:
        for answer in ("Allow", "Deny"):
            with self.subTest(answer=answer):
                ports = self.ports(command_card(), [beside(APPROVAL, FOCUSED)])
                outcome = phone_answer.answer(ID, answer, None, ports)
                self.assertEqual((outcome.exit, outcome.partial), (3, False))
                self.assertEqual(ports.pressed(), [])

    def test_the_aside_question_beside_a_sidebar(self) -> None:
        screens = [beside(ASIDE, SIDEBAR), beside(ASIDE_OPEN, SIDEBAR), beside(ASIDE_ANSWERED, SIDEBAR)]
        ports = self.ports(question_card(True), screens)
        outcome = phone_answer.answer(ID, "Teal", None, ports)
        self.assertEqual((outcome.exit, outcome.confirmed), (0, True))
        self.assertEqual(ports.pressed(), ["S-Left", "1"])

    def test_a_sidebar_that_takes_the_keys_between_two_stops_the_digit(self) -> None:
        ports = self.ports(question_card(True), [beside(ASIDE, SIDEBAR), beside(ASIDE_OPEN, FOCUSED)])
        outcome = phone_answer.answer(ID, "Amber", None, ports)
        self.assertEqual((outcome.exit, outcome.reason, outcome.partial), (3, "changed", True))
        self.assertEqual(ports.pressed(), ["S-Left"])

    def test_plan_mode_s_question_beside_a_sidebar(self) -> None:
        ports = self.ports(question_card(False), [beside(PLAN, SIDEBAR), beside(PLAN_ANSWERED, SIDEBAR)])
        self.assertEqual(phone_answer.answer(ID, "Amber", None, ports).exit, 0)
        self.assertEqual(ports.pressed(), ["2"])


if __name__ == "__main__":
    unittest.main()
