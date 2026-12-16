"""lib/phone_words_live.py: `bosun phone allow|deny|pick` answers a window's ask only from the orchestrator's
own session, on my words in its transcript, one prompt for one ask; nothing is typed otherwise."""

from __future__ import annotations

import json
import tempfile
import unittest
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock

import agent_state
import phone_answer
import phone_words
import phone_words_live
from agent_files import Ask


ASK_ID = "toolu_01:5151:session-1"
OTHER_ID = "toolu_02:5152:session-2"
COMMAND = "cp /etc/hosts bosunphone.txt"
OTHER = "rm -rf build"
YES = "yes, allow the cp"
ORCHESTRATOR_PID = 4242


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def typed(text: str, moment: datetime) -> dict[str, Any]:
    return {
        "type": "user",
        "timestamp": stamp(moment),
        "origin": {"kind": "human"},
        "promptSource": "typed",
        "message": {"role": "user", "content": text},
    }


def reply(text: str, moment: datetime) -> dict[str, Any]:
    return {
        "type": "assistant",
        "timestamp": stamp(moment),
        "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
    }


def permission(command: str, started: datetime, kind: str = "permission") -> Ask:
    return Ask(
        key="toolu",
        kind=kind,
        tool="run_command",
        title="exporter wants to run a command",
        body=command,
        options=(),
        yes="Allow" if kind == "permission" else None,
        no="Deny" if kind == "permission" else None,
        recommended=None,
        takes_text=False,
        effect="",
        started=started,
    )


class FakePorts(phone_words_live.WordPorts):
    """The windows: the orchestrator's session and the asks a test gives."""

    def __init__(self, env: dict[str, str], asks: dict[str, tuple[str, Ask]]) -> None:
        super().__init__(env)
        self.waiting = asks

    def lock(self, timeout: float) -> bool:
        self.held = self.held or 1
        return True

    def entries(self) -> list[Mapping[str, Any]]:
        return [
            {"name": "orchestrator", "agent": {"pid": ORCHESTRATOR_PID}},
            {"name": "exporter", "agent": {"pid": 5151}},
        ]

    def asks(self) -> dict[str, tuple[str, Ask]]:
        return self.waiting


class WordsCase(unittest.TestCase):
    """A scratch state, the orchestrator's transcript, the asks, and phone_answer's typing mocked."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "state"
        self.state.mkdir()
        self.transcript = Path(tmp.name) / "orchestrator.jsonl"
        self.env = {"BOSUN_STATE_DIR": str(self.state), "BOSUN_ORCHESTRATOR": "orchestrator"}
        self.start = datetime.now(UTC) - timedelta(minutes=5)
        self.asks = {
            ASK_ID: ("exporter", permission(COMMAND, self.start)),
            OTHER_ID: ("renderer", permission(OTHER, self.start)),
        }
        self.session: agent_state.CallingSession | None = agent_state.CallingSession(
            "claude", ORCHESTRATOR_PID, self.transcript, True
        )
        typed_answer = mock.patch.object(
            phone_answer, "answer", return_value=phone_answer.Outcome(phone_answer.OK, window="exporter")
        )
        self.typed = typed_answer.start()
        self.addCleanup(typed_answer.stop)

    def say(self, *entries: dict[str, Any]) -> None:
        self.transcript.write_text("".join(json.dumps(e) + "\n" for e in entries))

    def shown_then(self, words: str, shown: str | None = None) -> None:
        shown = shown or f"Waiting on you:\n- {ASK_ID}: `{COMMAND}`\n- {OTHER_ID}: `{OTHER}`\nAllow?"
        self.say(
            reply(shown, self.start + timedelta(seconds=30)), typed(words, self.start + timedelta(seconds=60))
        )

    def answer(
        self, ask_id: str = ASK_ID, quote: str = YES, answer: str = phone_words.ALLOW
    ) -> phone_answer.Outcome:
        asked = phone_words_live.Asked(answer, ask_id, quote)
        return phone_words_live.answer(self.env, asked, FakePorts(self.env, self.asks), lambda: self.session)


class AnswerTest(WordsCase):
    def test_my_words_after_it_was_shown_answer_it_as_the_phone_would(self) -> None:
        self.shown_then(YES)
        self.assertEqual(self.answer().exit, phone_answer.OK)
        self.typed.assert_called_once()
        self.assertEqual(self.typed.call_args.args[:3], (ASK_ID, "Allow", None))
        spent = phone_words_live.read_spent(self.state)
        self.assertEqual([(e["ask"], e["answer"], e["quote"]) for e in spent], [(ASK_ID, "allow", YES)])

    def test_deny_gives_the_asks_no(self) -> None:
        self.shown_then("no, deny it")
        self.assertEqual(self.answer(quote="no, deny it", answer=phone_words.DENY).exit, phone_answer.OK)
        self.assertEqual(self.typed.call_args.args[1], "Deny")

    def test_one_prompt_answers_one_ask(self) -> None:
        self.shown_then("yes to both")
        self.assertEqual(self.answer(quote="yes to both").exit, phone_answer.OK)
        second = self.answer(OTHER_ID, quote="yes to both")
        self.assertEqual((second.exit, second.error), (phone_answer.REFUSED, phone_words.SPENT))
        self.typed.assert_called_once()

    def test_words_that_are_not_mine_type_nothing(self) -> None:
        self.shown_then("what is that command?")
        outcome = self.answer()
        self.assertEqual((outcome.exit, outcome.error), (phone_answer.REFUSED, phone_words.NOT_MINE))
        self.typed.assert_not_called()
        self.assertFalse((self.state / phone_words_live.WORDS_FILE).exists())

    def test_never_shown_types_nothing(self) -> None:
        self.say(typed(YES, self.start + timedelta(seconds=60)))
        self.assertEqual(self.answer().error, phone_words.NOT_SHOWN)
        self.typed.assert_not_called()

    def test_only_the_orchestrators_own_session(self) -> None:
        self.shown_then(YES)
        for session in (
            None,  # a terminal, launchd, a detached process
            agent_state.CallingSession("claude", 9999, self.transcript, True),  # another window
            agent_state.CallingSession("agy", ORCHESTRATOR_PID, None, False),  # words bosun cannot read
        ):
            with self.subTest(session=session):
                self.session = session
                outcome = self.answer()
                self.assertEqual(outcome.exit, phone_answer.REFUSED)
                self.assertIn("only the orchestrator", outcome.error or "")
        self.typed.assert_not_called()

    def test_no_orchestrator_configured(self) -> None:
        self.shown_then(YES)
        self.env["BOSUN_ORCHESTRATOR"] = ""
        self.assertEqual(self.answer().exit, phone_answer.REFUSED)
        self.typed.assert_not_called()

    def test_an_ask_gone_or_not_a_permission(self) -> None:
        self.shown_then(YES)
        self.assertEqual(self.answer("toolu_09:1:x").exit, phone_answer.GONE)
        self.asks[ASK_ID] = ("exporter", permission(COMMAND, self.start, kind="question"))
        self.assertEqual(self.answer().error, phone_words_live.NOT_ANSWERED_SO)
        self.typed.assert_not_called()

    def test_an_unreadable_spent_list_types_nothing(self) -> None:
        self.shown_then(YES)
        (self.state / phone_words_live.WORDS_FILE).write_text("{not json")
        outcome = self.answer()
        self.assertEqual(outcome.exit, phone_answer.REFUSED)
        self.assertIn("cannot be read", outcome.error or "")
        self.typed.assert_not_called()

    def test_an_empty_or_long_quote(self) -> None:
        self.shown_then(YES)
        for quote in ("", "x" * (phone_words_live.MAX_QUOTE + 1)):
            with self.subTest(length=len(quote)):
                self.assertEqual(self.answer(quote=quote).exit, phone_answer.REFUSED)
        self.typed.assert_not_called()


QUESTION = "Which colour should the acme invoice header use?"


def question(started: datetime, options: tuple[str, ...] = ("Teal", "Amber")) -> Ask:
    return Ask(
        key="codex-q",
        kind="question",
        tool="Codex question aside",
        title=QUESTION,
        body="",
        options=options,
        yes=None,
        no=None,
        recommended=None,
        takes_text=False,
        effect="",
        started=started,
    )


class PickTest(WordsCase):
    """pick: a question's option, on my words after a reply that showed the question and every option."""

    def setUp(self) -> None:
        super().setUp()
        self.asks[ASK_ID] = ("exporter", question(self.start))
        self.shown = f"exporter asks (id {ASK_ID}): {QUESTION}\n- Teal\n- Amber\nWhich?"

    def pick(self, option: str, quote: str = "amber please", ask_id: str = ASK_ID) -> phone_answer.Outcome:
        asked = phone_words_live.Asked(phone_words.PICK, ask_id, quote, option)
        return phone_words_live.answer(self.env, asked, FakePorts(self.env, self.asks), lambda: self.session)

    def test_my_words_pick_the_option_as_the_phone_would(self) -> None:
        self.shown_then("amber please", self.shown)
        self.assertEqual(self.pick("Amber").exit, phone_answer.OK)
        self.assertEqual(self.typed.call_args.args[:3], (ASK_ID, "Amber", None))
        spent = phone_words_live.read_spent(self.state)
        self.assertEqual([(e["answer"], e["option"]) for e in spent], [("pick", "Amber")])

    def test_an_option_that_is_not_the_questions_types_nothing(self) -> None:
        self.shown_then("amber please", self.shown)
        for option in ("amber", "Other", "Magenta"):
            with self.subTest(option=option):
                self.assertEqual(self.pick(option).error, phone_words_live.NOT_AN_OPTION)
        self.typed.assert_not_called()
        self.assertFalse((self.state / phone_words_live.WORDS_FILE).exists())

    def test_a_reply_that_did_not_show_every_option_types_nothing(self) -> None:
        self.shown_then("amber please", f"exporter asks (id {ASK_ID}): {QUESTION} Amber?")
        self.assertEqual(self.pick("Amber").error, phone_words.NOT_SHOWN)
        self.typed.assert_not_called()

    def test_allow_never_answers_a_question_nor_pick_a_permission(self) -> None:
        self.shown_then("amber please", self.shown)
        self.assertEqual(self.answer(quote="amber please").error, phone_words_live.NOT_ANSWERED_SO)
        self.assertEqual(self.pick("Allow", ask_id=OTHER_ID).error, phone_words_live.NOT_ANSWERED_SO)
        self.typed.assert_not_called()

    def test_the_command_line(self) -> None:
        args = phone_words_live.build_parser().parse_args(
            ["pick", ASK_ID, "--option", "Teal", "--quote", "teal"]
        )
        self.assertEqual((args.command, args.id, args.option, args.quote), ("pick", ASK_ID, "Teal", "teal"))
        said = phone_words_live.said(
            phone_answer.Outcome(phone_answer.OK, window="exporter"),
            phone_words_live.Asked(phone_words.PICK, ASK_ID, "teal", "Teal"),
        )
        self.assertEqual(said, "ok: exporter's ask answered 'Teal' on your words ('teal')")


class PortsTest(unittest.TestCase):
    def test_the_lock_is_taken_once_and_the_answer_is_not_the_phones(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ports = phone_words_live.WordPorts({"BOSUN_STATE_DIR": tmp})
            self.assertTrue(ports.lock(1))
            self.assertTrue(
                ports.lock(1)
            )  # held: a second take within the same answer does not wait on itself
            ports.answered(ASK_ID)
            self.assertFalse((Path(tmp) / "phone-typed.json").exists())


if __name__ == "__main__":
    unittest.main()
