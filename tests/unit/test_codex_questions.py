"""Codex's questions, answered from the phone or the orchestrator's chat (lib/codex_questions.py, through
lib/codex_asks.py's reader and lib/codex_state.py's record): Plan mode's question, a pending call answered by
its digit, and the default mode's, asked aside and opened with shift-left before its digit, over the screens
and session files Codex 0.178.0 wrote (tests/sandbox/live.sh's adopt-facts, its questions probe)."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import codex_asks
import codex_questions
import codex_state
import phone_answer
from agent_files import Ask
from codex_asks import Turn
from codex_questions import Question
from test_codex_asks import WINDOW, rollout, screen
from test_phone_answer import ID, FakePorts


TITLE = "Which colour should the acme invoice header use?"
OPTIONS = ("Teal", "Amber")
PLAN = screen("question-plan-0.178.0.txt")
PLAN_ANSWERED = screen("question-plan-answered-0.178.0.txt")
ASIDE = screen("question-aside-0.178.0.txt")
ASIDE_OPEN = screen("question-aside-open-0.178.0.txt")
ASIDE_ANSWERED = screen("question-aside-answered-0.178.0.txt")
PLAN_CODE = (
    'text(await tools.message_user__request_user_input({questions:[{header:"Colour",id:"c",'
    'question:"Pick?",options:[{label:"Teal",description:"Cool."},{label:"Amber",description:"Warm."}]}]}))'
)


def lines(shown: str) -> list[str]:
    return codex_questions.screen_lines(shown, codex_asks.plain)


def question(aside: bool) -> Question:
    return Question("call_1", 1_700_000_005_000, TITLE, OPTIONS, aside=aside)


def record(aside: bool) -> dict[str, Any]:
    found = codex_asks.question_fields(question(aside))
    return {"status": "waiting", "sessionId": "s-1", "statusUpdatedAt": 1_700_000_005_000, **found}


def card(aside: bool) -> Ask:
    ask = codex_asks.read_ask(record(aside), Path("/nonexistent"), WINDOW)
    assert ask is not None
    return ask


class PlanCallTest(unittest.TestCase):
    def test_the_recorded_call_asks_one_question(self) -> None:
        (call,) = codex_asks.unanswered(rollout("question-plan-0.178.0.jsonl"))
        assert call.question is not None
        self.assertEqual((call.question.title, call.question.options), (TITLE, OPTIONS))
        self.assertEqual(len(call.question.details), 2)
        self.assertFalse(call.question.aside)

    def test_its_labels_and_descriptions(self) -> None:
        self.assertEqual(codex_questions.plan_question(PLAN_CODE), ("Pick?", OPTIONS, ("Cool.", "Warm.")))

    def test_anything_but_one_plain_question_is_none(self) -> None:
        two = PLAN_CODE.replace("}]}))", '},{question:"And?",options:[{label:"A"}]}]}))')
        built = PLAN_CODE.replace('label:"Amber"', "label:name")
        quoted = PLAN_CODE.replace('question:"Pick?"', "question:'Pick?'")
        for code in (two, built, quoted, "text(1)", PLAN_CODE + PLAN_CODE):
            with self.subTest(code=code[-40:]):
                self.assertIsNone(codex_questions.plan_question(code))

    def test_questions_is_no_question_key(self) -> None:
        self.assertEqual(codex_questions.js_strings('{questions:[], question:"a"}', "question"), (1, ("a",)))


class AsideCallTest(unittest.TestCase):
    def test_the_recorded_question_waits_until_its_reply(self) -> None:
        turn = codex_asks.read_turn(rollout("question-aside-0.178.0.jsonl"))
        self.assertEqual(turn.pending, ())  # answered at once: no call waits for its output
        (asked,) = turn.questions
        self.assertEqual((asked.title, asked.options, asked.aside), (TITLE, OPTIONS, True))
        self.assertEqual(codex_asks.read_turn(rollout("question-aside-answered-0.178.0.jsonl")).questions, ())

    def test_anything_but_one_question_of_plain_options_is_none(self) -> None:
        for arguments in (
            '{"questions": [{"title": "a", "options": ["x"]}, {"title": "b", "options": ["y"]}]}',
            '{"questions": [{"title": "a", "options": [{"label": "x"}]}]}',
            '{"questions": [{"title": "a", "options": []}]}',
            "not json",
        ):
            with self.subTest(arguments=arguments):
                payload = {
                    "type": "function_call",
                    "name": codex_questions.ASIDE_CALL,
                    "arguments": arguments,
                }
                self.assertIsNone(codex_questions.aside_call(payload, "call_1", None))

    def test_a_reply_naming_another_call_leaves_it_open(self) -> None:
        call = {
            "type": "function_call",
            "name": codex_questions.ASIDE_CALL,
            "call_id": "call_1",
            "arguments": '{"questions": [{"title": "a", "options": ["x", "y"]}]}',
        }
        text = f"<{codex_questions.REPLY_TAG}>[call_9]"
        reply = {"type": "message", "content": [{"type": "input_text", "text": text}]}
        self.assertEqual(len(codex_questions.asked_aside([(reply, None), (call, None)])), 1)
        replied = {**reply, "content": [{"type": "input_text", "text": text.replace("9", "1")}]}
        self.assertEqual(codex_questions.asked_aside([(replied, None), (call, None)]), ())


class ScreenTest(unittest.TestCase):
    def test_plan_mode_s_panel(self) -> None:
        self.assertTrue(codex_questions.panel_shows(lines(PLAN), TITLE, OPTIONS, aside=False))
        self.assertFalse(codex_questions.panel_shows(lines(PLAN), TITLE, OPTIONS, aside=True))
        self.assertFalse(codex_questions.panel_shows(lines(PLAN_ANSWERED), TITLE, OPTIONS, aside=False))

    def test_the_panel_must_show_this_question_and_its_labels_in_order(self) -> None:
        shown = lines(PLAN)
        self.assertFalse(codex_questions.panel_shows(shown, "Which font?", OPTIONS, aside=False))
        self.assertFalse(codex_questions.panel_shows(shown, TITLE, ("Amber", "Teal"), aside=False))
        self.assertFalse(codex_questions.panel_shows(shown, TITLE, ("Teal",), aside=False))

    def test_the_aside_question_closed_then_open(self) -> None:
        self.assertTrue(codex_questions.closed_shows(lines(ASIDE), TITLE, OPTIONS))
        self.assertFalse(codex_questions.panel_shows(lines(ASIDE), TITLE, OPTIONS, aside=True))
        self.assertTrue(codex_questions.panel_shows(lines(ASIDE_OPEN), TITLE, OPTIONS, aside=True))
        self.assertTrue(
            codex_questions.panel_shows(
                lines(screen("question-aside-open-0.178.0.ansi")), TITLE, OPTIONS, aside=True
            )
        )
        self.assertFalse(codex_questions.closed_shows(lines(ASIDE_OPEN), TITLE, OPTIONS))
        for gone in (ASIDE_ANSWERED, PLAN):
            self.assertFalse(codex_questions.closed_shows(lines(gone), TITLE, OPTIONS))

    def test_words_typed_in_the_box_keep_it_closed_to_shift_left(self) -> None:
        typed = ASIDE.replace("Ask Codex to do anything", "use teal")
        self.assertFalse(codex_questions.closed_shows(lines(typed), TITLE, OPTIONS))

    def test_a_long_question_wraps(self) -> None:
        wrapped = PLAN.replace(TITLE, "Which colour should the acme\n  invoice header use?")
        self.assertTrue(codex_questions.panel_shows(lines(wrapped), TITLE, OPTIONS, aside=False))

    def test_only_nine_options_have_keys(self) -> None:
        self.assertEqual(codex_questions.digit_keys(2), ("2",))
        for position in (0, 10):
            with self.subTest(position=position), self.assertRaises(ValueError):
                codex_questions.digit_keys(position)


class RecordTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        environment = mock.patch.dict(os.environ, {"BOSUN_STATE_DIR": temp.name})
        environment.start()
        self.addCleanup(environment.stop)

    def asking(self, shown: str, name: str) -> dict[str, Any]:
        with mock.patch.object(codex_state, "window_screen", return_value=shown):
            return codex_state.asking(rollout(name), WINDOW)

    def test_each_question_reads_waiting_and_names_it(self) -> None:
        for shown, name, aside in (
            (PLAN, "question-plan-0.178.0.jsonl", False),
            (ASIDE, "question-aside-0.178.0.jsonl", True),
            (ASIDE_OPEN, "question-aside-0.178.0.jsonl", True),
        ):
            with self.subTest(name=name, aside=aside):
                found = self.asking(shown, name)
                self.assertEqual(found["status"], "waiting")
                self.assertEqual(found["askedQuestion"]["options"], list(OPTIONS))
                self.assertIs(found["askedQuestion"]["aside"], aside)
                self.assertIsNotNone(found["statusUpdatedAt"])

    def test_an_answered_question_reads_nothing(self) -> None:
        self.assertEqual(self.asking(ASIDE_ANSWERED, "question-aside-answered-0.178.0.jsonl"), {})
        self.assertEqual(self.asking(PLAN_ANSWERED, "question-plan-answered-0.178.0.jsonl"), {})

    def test_the_panels_are_questions_to_send(self) -> None:
        self.assertTrue(codex_state.codex_question(PLAN))
        self.assertTrue(codex_state.codex_question(ASIDE_OPEN))


class CardTest(unittest.TestCase):
    def test_a_question_the_phone_answers(self) -> None:
        for aside in (False, True):
            with self.subTest(aside=aside):
                ask = card(aside)
                self.assertEqual((ask.kind, ask.title, ask.options), ("question", TITLE, OPTIONS))
                self.assertTrue(codex_asks.READER.answerable(ask))

    def test_words_the_phone_would_show_changed_go_to_the_mac(self) -> None:
        redacted = replace(card(False), title="mail someone@example.com the invoice?")
        self.assertFalse(codex_asks.READER.answerable(redacted))
        many = replace(card(False), options=tuple(str(n) for n in range(10)))
        self.assertFalse(codex_asks.READER.answerable(many))

    def test_a_record_with_a_broken_question_is_a_dialog(self) -> None:
        broken = {**record(False), "askedQuestion": {"title": TITLE, "options": "Teal", "details": []}}
        ask = codex_asks.read_ask(broken, Path("/nonexistent"), WINDOW)
        assert ask is not None
        self.assertEqual(ask.kind, "dialog")


@dataclass
class SlowPanel(FakePorts):
    """The aside question's panel drawn <late> looks after shift-left."""

    late: int = 0

    def screen(self, window: str) -> str:
        if not self.pressed():
            return ASIDE
        if self.late > 0:
            self.late -= 1
            return ASIDE
        return ASIDE_OPEN if len(self.pressed()) == 1 else ASIDE_ANSWERED


class AnswerTest(unittest.TestCase):
    """phone_answer's own path over fake ports with Codex's reader and the recorded screens."""

    def ports(self, ask: Ask, screens: list[str]) -> FakePorts:
        return FakePorts(ask, screens, reader_=codex_asks.READER, reads=[(ID, ask), None])

    def test_plan_mode_s_question_is_its_digit(self) -> None:
        ports = self.ports(card(False), [PLAN, PLAN_ANSWERED])
        outcome = phone_answer.answer(ID, "Amber", None, ports)
        self.assertEqual((outcome.exit, outcome.confirmed), (0, True))
        self.assertEqual(ports.pressed(), ["2"])

    def test_the_aside_question_opens_then_takes_its_digit(self) -> None:
        ports = self.ports(card(True), [ASIDE, ASIDE_OPEN, ASIDE_ANSWERED])
        outcome = phone_answer.answer(ID, "Teal", None, ports)
        self.assertEqual((outcome.exit, outcome.confirmed), (0, True))
        self.assertEqual(ports.pressed(), ["S-Left", "1"])

    def test_the_digit_waits_for_the_panel(self) -> None:
        ask = card(True)
        ports = SlowPanel(ask, [], reader_=codex_asks.READER, reads=[(ID, ask), None], late=3)
        self.assertEqual(phone_answer.answer(ID, "Amber", None, ports).exit, 0)
        self.assertEqual(ports.pressed(), ["S-Left", "2"])

    def test_a_panel_that_never_opens_gets_no_digit(self) -> None:
        ports = self.ports(card(True), [ASIDE])
        outcome = phone_answer.answer(ID, "Amber", None, ports)
        self.assertEqual((outcome.exit, outcome.reason, outcome.partial), (3, "changed", True))
        self.assertEqual(ports.pressed(), ["S-Left"])

    def test_a_screen_not_ready_presses_nothing(self) -> None:
        for ask, shown in ((card(False), ASIDE), (card(True), ASIDE_OPEN), (card(True), PLAN)):
            with self.subTest(tool=ask.tool, shown=shown[-50:]):
                ports = self.ports(ask, [shown])
                outcome = phone_answer.answer(ID, "Amber", None, ports)
                self.assertEqual((outcome.exit, outcome.reason, ports.pressed()), (3, "unverifiable", []))

    def test_an_option_it_does_not_have_or_text_is_refused(self) -> None:
        ports = self.ports(card(False), [PLAN])
        self.assertEqual(phone_answer.answer(ID, "Green", None, ports).exit, 4)
        self.assertEqual(phone_answer.answer(ID, None, "teal, please", ports).exit, 4)
        self.assertEqual(ports.pressed(), [])

    def test_the_reader_picks_each_ask_s_keys(self) -> None:
        self.assertEqual(codex_asks.READER.keys_of(card(True)), codex_asks.ASIDE_KEYS)
        self.assertEqual(codex_asks.READER.keys_of(card(False)), codex_asks.KEYS)
        self.assertEqual(codex_asks.ASIDE_KEYS.question(2), ("S-Left", "2"))

    def test_a_turn_with_two_questions_shown_names_neither(self) -> None:
        twice = Turn((), (question(False), replace(question(False), call_id="call_2")))
        self.assertEqual(codex_asks.asked_fields(PLAN, twice), {})


if __name__ == "__main__":
    unittest.main()
