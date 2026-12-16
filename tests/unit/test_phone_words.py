"""lib/phone_words.py: which prompt of mine answers a window's ask in the orchestrator's chat, and what
`bosun phone asks` prints."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta

import activity
import approvals
import phone_words
from agent_files import Ask
from claude_state import Prompt, Reply


START = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
ASK_ID = "toolu_01:4242:session-1"
OTHER_ID = "toolu_02:4243:session-2"
COMMAND = "cp /etc/hosts bosunphone.txt"
SHOWN = f"exporter waits at a command held for your phone:\n- id {ASK_ID}: `{COMMAND}`\nAllow it?"
YES = "yes, allow the cp"


def ask(body: str = COMMAND, started: datetime = START, **changes: object) -> Ask:
    fields: dict[str, object] = {
        "key": "toolu_01",
        "kind": "permission",
        "tool": "run_command",
        "title": "exporter wants to run a command",
        "body": body,
        "options": (),
        "yes": "Allow",
        "no": "Deny",
        "recommended": None,
        "takes_text": False,
        "effect": "",
        "started": started,
        **changes,
    }
    return Ask(**fields)  # type: ignore[arg-type]


def at(seconds: int) -> datetime:
    return START + timedelta(seconds=seconds)


def typed(text: str, seconds: int) -> Prompt:
    return Prompt(at(seconds), text, "typed")


def spoken(
    prompts: list[Prompt],
    replies: list[Reply],
    quote: str = YES,
    speaker: approvals.Speaker | None = None,
    spent: tuple[str, ...] = (),
    asked: Ask | None = None,
) -> phone_words.Spoken | str:
    return phone_words.spoken(
        ASK_ID, asked or ask(), quote, prompts, replies, speaker=speaker or approvals.Speaker(), spent=spent
    )


class SpokenTest(unittest.TestCase):
    def test_my_reply_after_the_ask_was_shown_answers_it(self) -> None:
        found = spoken([typed(YES, 30)], [Reply(at(20), SHOWN)])
        self.assertIsInstance(found, phone_words.Spoken)
        assert isinstance(found, phone_words.Spoken)
        self.assertEqual(found.at, at(30).isoformat())

    def test_no_reply_showed_it(self) -> None:
        self.assertEqual(spoken([typed(YES, 30)], []), phone_words.NOT_SHOWN)

    def test_a_reply_without_its_id_or_its_command_shows_nothing(self) -> None:
        for text in (f"`{COMMAND}`: allow it?", f"{ASK_ID}: a cp command, allow it?"):
            with self.subTest(text=text):
                self.assertEqual(spoken([typed(YES, 30)], [Reply(at(20), text)]), phone_words.NOT_SHOWN)

    def test_a_reply_before_the_ask_began_shows_nothing(self) -> None:
        self.assertEqual(spoken([typed(YES, 30)], [Reply(at(-5), SHOWN)]), phone_words.NOT_SHOWN)

    def test_words_typed_before_it_was_shown_do_not_count(self) -> None:
        self.assertEqual(spoken([typed(YES, 10)], [Reply(at(20), SHOWN)]), phone_words.NOT_MINE)

    def test_the_whole_command_when_its_body_was_cut(self) -> None:
        long = "make test && " + "x" * 300
        asked = ask(body=long[:100] + "…", command=long)
        shown = f"id {ASK_ID}: `{long}`"
        self.assertIsInstance(
            spoken([typed(YES, 30)], [Reply(at(20), shown)], asked=asked), phone_words.Spoken
        )
        cut_only = f"id {ASK_ID}: `{long[:100]}…`"
        self.assertEqual(
            spoken([typed(YES, 30)], [Reply(at(20), cut_only)], asked=asked), phone_words.NOT_SHOWN
        )

    def test_a_quote_not_in_my_words(self) -> None:
        self.assertEqual(
            spoken([typed("no, wait", 30)], [Reply(at(20), SHOWN)], quote=YES), phone_words.NOT_MINE
        )

    def test_a_short_quote_counts_only_as_a_whole_prompt(self) -> None:
        self.assertEqual(
            spoken([typed("yes, but not now", 30)], [Reply(at(20), SHOWN)], quote="yes"), phone_words.NOT_MINE
        )
        self.assertIsInstance(
            spoken([typed("Yes.", 30)], [Reply(at(20), SHOWN)], quote="yes"), phone_words.Spoken
        )

    def test_a_message_from_the_phone_is_never_my_words_here(self) -> None:
        speaker = approvals.Speaker(phone=frozenset({activity.prompt_hash(YES)}))
        self.assertEqual(
            spoken([typed(YES, 30)], [Reply(at(20), SHOWN)], speaker=speaker), phone_words.NOT_MINE
        )

    def test_bosuns_paste_and_an_events_line_are_never_my_words(self) -> None:
        pasted = approvals.Speaker(pasted=frozenset({activity.prompt_hash(YES)}))
        self.assertEqual(
            spoken([typed(YES, 30)], [Reply(at(20), SHOWN)], speaker=pasted), phone_words.NOT_MINE
        )
        events_line = f"[bosun events]\n- exporter: {YES}"
        self.assertEqual(spoken([typed(events_line, 30)], [Reply(at(20), SHOWN)]), phone_words.NOT_MINE)

    def test_words_older_than_bosun_can_tell_apart_do_not_count(self) -> None:
        speaker = approvals.Speaker(since=at(40))
        self.assertEqual(
            spoken([typed(YES, 30)], [Reply(at(20), SHOWN)], speaker=speaker), phone_words.NOT_MINE
        )

    def test_a_prompt_already_spent_answers_no_second_ask(self) -> None:
        prompt = typed(YES, 30)
        found = spoken([prompt], [Reply(at(20), SHOWN)])
        assert isinstance(found, phone_words.Spoken)
        self.assertEqual(spoken([prompt], [Reply(at(20), SHOWN)], spent=(found.digest,)), phone_words.SPENT)

    def test_the_latest_unspent_prompt_is_the_one(self) -> None:
        first, second = typed(YES, 30), typed(YES, 50)
        found = spoken([first, second], [Reply(at(20), SHOWN)], spent=(phone_words.digest(second),))
        assert isinstance(found, phone_words.Spoken)
        self.assertEqual(found.digest, phone_words.digest(first))


QUESTION = "Which colour should the acme invoice header use?"
OPTIONS = ("Teal", "Amber")
SHOWN_QUESTION = f"exporter asks (id {ASK_ID}): {QUESTION}\n- Teal\n- Amber\nWhich one?"


def question(body: str = "", **changes: object) -> Ask:
    kinds: dict[str, object] = {"kind": "question", "tool": "Codex question", "title": QUESTION, "yes": None}
    return ask(body, START, **{**kinds, "options": OPTIONS, "no": None, **changes})


class QuestionTest(unittest.TestCase):
    def test_my_reply_after_the_question_and_its_options_were_shown_answers_it(self) -> None:
        found = spoken([typed("Amber", 30)], [Reply(at(20), SHOWN_QUESTION)], quote="Amber", asked=question())
        self.assertIsInstance(found, phone_words.Spoken)

    def test_a_reply_that_left_an_option_out_showed_nothing(self) -> None:
        partial = f"exporter asks (id {ASK_ID}): {QUESTION}\n- Teal\nTeal?"
        found = spoken([typed("Teal", 30)], [Reply(at(20), partial)], quote="Teal", asked=question())
        self.assertEqual(found, phone_words.NOT_SHOWN)

    def test_a_reply_without_the_question_showed_nothing(self) -> None:
        options_only = f"id {ASK_ID}: Teal or Amber?"
        found = spoken([typed("Teal", 30)], [Reply(at(20), options_only)], quote="Teal", asked=question())
        self.assertEqual(found, phone_words.NOT_SHOWN)

    def test_pick_takes_one_of_its_own_options_exactly(self) -> None:
        self.assertEqual(phone_words.label(question(), phone_words.PICK, "Amber"), "Amber")
        for option in ("amber", "Amber ", "Other", None):
            with self.subTest(option=option):
                self.assertIsNone(phone_words.label(question(), phone_words.PICK, option))

    def test_allow_and_deny_never_answer_a_question_nor_pick_a_permission(self) -> None:
        self.assertIsNone(phone_words.label(question(), phone_words.ALLOW))
        self.assertIsNone(phone_words.label(question(), phone_words.DENY))
        self.assertIsNone(phone_words.label(ask(), phone_words.PICK, "Allow"))

    def test_a_question_without_options_is_not_answered_here(self) -> None:
        self.assertFalse(phone_words.answerable(question(options=())))
        self.assertIsNone(phone_words.label(question(options=()), phone_words.PICK, "Teal"))


class ListingTest(unittest.TestCase):
    def test_a_permission_with_its_id_and_command_and_the_rest_counted(self) -> None:
        dialog = ask(kind="dialog", yes=None, no=None)
        printed = "\n".join(phone_words.lines({ASK_ID: ("exporter", ask()), OTHER_ID: ("renderer", dialog)}))
        self.assertIn(phone_words.LISTING_HEAD, printed)
        self.assertIn("- exporter waits since", printed)
        self.assertIn(f"  id: {ASK_ID}", printed)
        self.assertIn(f"  asks: {COMMAND}", printed)
        self.assertIn("  answers: allow (Allow) or deny (Deny): ", printed)
        self.assertNotIn("renderer", printed)
        self.assertIn("(1 other ask(s): a dialog", printed)

    def test_a_question_with_its_id_question_and_every_option(self) -> None:
        printed = phone_words.lines({ASK_ID: ("exporter", question(body="the header's background"))})
        self.assertEqual(
            printed[1:],
            [
                f"- exporter waits since {START.astimezone().strftime('%H:%M')} with a question",
                f"  id: {ASK_ID}",
                f"  asks: {QUESTION}",
                "  details: the header's background",
                "  option: Teal",
                "  option: Amber",
                "  answers: pick one of its options (bosun phone pick)",
            ],
        )
        self.assertIn("bosun phone pick '<id>' --option", printed[0])

    def test_none_waiting(self) -> None:
        self.assertEqual(phone_words.lines({}), [phone_words.NONE_WAITING])

    def test_labels(self) -> None:
        self.assertEqual(phone_words.label(ask(), phone_words.ALLOW), "Allow")
        self.assertEqual(phone_words.label(ask(), phone_words.DENY), "Deny")
        self.assertFalse(phone_words.answerable(ask(kind="dialog")))


if __name__ == "__main__":
    unittest.main()
