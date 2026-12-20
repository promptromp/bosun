"""Codex's panes side by side (lib/codex_panes.py) and the phone's readers with a sidebar open
(lib/codex_asks.py). What the live part codex-asks showed of a 0.179.0: its approval dialog and Plan mode's
question panel are drawn over the whole screen, the sidebar hidden, and the dialog takes the keys whatever the
focus (approval-sidebar-open-0.179.0.ansi, question-plan-sidebar-0.179.0.ansi); the default mode's question
stays beside the sidebar, and with its panel open the sidebar's hints are gone
(question-aside-sidebar-0.179.0.ansi, question-aside-open-sidebar-0.179.0.ansi). Anything drawn beside the
sidebar is read in its own pane and answered only while the sidebar lacks the keys: built here too from
0.178.0's dialog and questions beside 0.179.0's sidebar showing a file (tests/unit/test_pane_input.py's), its
foot unfocused, focused, blank or unknown."""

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
# A live 0.179.0's default-mode question with a file in the sidebar: closed beside it (the sidebar's foot says
# the conversation has the keys), then its panel open, the sidebar's hints gone.
CLOSED_BESIDE = screen("question-aside-sidebar-0.179.0.ansi")
OPEN_BESIDE = screen("question-aside-open-sidebar-0.179.0.ansi")
PLAN_SIDEBAR_OPEN = screen("question-plan-sidebar-0.179.0.ansi")  # Plan mode's panel: the sidebar hidden
# The same with a file longer than the screen (the next live run): with the panel open, the file's rows and
# its scroll mark take the hint's place.
CLOSED_LONG = screen("question-aside-long-sidebar-0.179.0.ansi")
OPEN_LONG = screen("question-aside-open-long-sidebar-0.179.0.ansi")


def never_modal(pane: str) -> bool:
    return False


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
        self.assertTrue(
            codex_panes.shown_with_keys(APPROVAL, lambda pane: "Would you like" in pane, never_modal)
        )

    def test_the_conversation_has_them_beside_a_sidebar_that_says_it_does_not(self) -> None:
        def shows(pane: str) -> bool:
            return "Would you like" in pane

        self.assertTrue(codex_panes.shown_with_keys(beside(APPROVAL, SIDEBAR), shows, never_modal))
        self.assertFalse(codex_panes.shown_with_keys(beside(APPROVAL, FOCUSED), shows, never_modal))
        self.assertFalse(codex_panes.shown_with_keys(beside(APPROVAL, UNKNOWN_FOOT), shows, never_modal))

    def test_beside_codex_s_own_panel_a_pane_has_the_keys_only_if_it_names_its_own(self) -> None:
        def shows(pane: str) -> bool:
            return "Would you like" in pane

        def panel(pane: str) -> bool:
            return True

        for other in (UNKNOWN_FOOT, [*SIDEBAR[:-1], ""], SIDEBAR):
            with self.subTest(other=other[-1]):
                self.assertTrue(codex_panes.shown_with_keys(beside(APPROVAL, other), shows, panel))
        self.assertFalse(codex_panes.shown_with_keys(beside(APPROVAL, FOCUSED), shows, panel))
        self.assertFalse(codex_panes.shown_with_keys(beside(APPROVAL, UNKNOWN_FOOT), shows, never_modal))

    def test_nothing_shown_has_no_keys(self) -> None:
        self.assertFalse(
            codex_panes.shown_with_keys(beside(APPROVAL, SIDEBAR), lambda pane: False, never_modal)
        )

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


class LiveQuestionTest(unittest.TestCase):
    """0.179.0's question beside a sidebar: named, opened by shift-left, its panel ready for the digit."""

    def test_the_closed_question_beside_the_sidebar(self) -> None:
        self.assertEqual(len(codex_panes.pane_screens(CLOSED_BESIDE)), 2)
        turn = codex_asks.read_turn(rollout("question-aside-0.178.0.jsonl"))
        self.assertIn("askedQuestion", codex_asks.asked_fields(CLOSED_BESIDE, turn))
        self.assertTrue(codex_asks.ready_for(question_card(True), CLOSED_BESIDE, "S-Left"))

    def test_its_panel_beside_the_sidebar_without_hints(self) -> None:
        self.assertEqual(len(codex_panes.pane_screens(OPEN_BESIDE)), 2)
        self.assertTrue(codex_asks.ready_for(question_card(True), OPEN_BESIDE, "2"))
        self.assertTrue(codex_asks.aside_panel_open(codex_panes.pane_screens(OPEN_BESIDE)[0]))
        self.assertFalse(codex_asks.aside_panel_open(codex_panes.pane_screens(CLOSED_BESIDE)[0]))

    def test_beside_a_file_longer_than_the_screen(self) -> None:
        self.assertEqual(len(codex_panes.pane_screens(CLOSED_LONG)), 2)
        self.assertTrue(codex_asks.ready_for(question_card(True), CLOSED_LONG, "S-Left"))
        self.assertEqual(len(codex_panes.pane_screens(OPEN_LONG)), 2)
        self.assertTrue(codex_asks.ready_for(question_card(True), OPEN_LONG, "2"))

    def test_plan_mode_s_panel_hides_the_sidebar(self) -> None:
        self.assertEqual(len(codex_panes.pane_screens(PLAN_SIDEBAR_OPEN)), 1)
        self.assertTrue(codex_asks.ready_for(question_card(False), PLAN_SIDEBAR_OPEN, "2"))

    def test_the_phone_answers_it(self) -> None:
        ask = question_card(True)
        ports = FakePorts(ask, [CLOSED_BESIDE, OPEN_BESIDE, ASIDE_ANSWERED], reader_=codex_asks.READER)
        ports.reads = [(ID, ask), None]
        outcome = phone_answer.answer(ID, "Amber", None, ports)
        self.assertEqual((outcome.exit, outcome.confirmed), (0, True))
        self.assertEqual(ports.pressed(), ["S-Left", "2"])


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
        # No live run saw this (0.179 keeps the keys with the open panel, ⌃x s too): the rule's guard, should
        # a later Codex let the sidebar say it has them there.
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
