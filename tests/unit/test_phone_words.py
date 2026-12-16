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


class ListingTest(unittest.TestCase):
    def test_a_permission_with_its_id_and_command_and_the_rest_counted(self) -> None:
        question = ask(kind="question", yes=None, no=None, options=("a", "b"))
        printed = "\n".join(
            phone_words.lines({ASK_ID: ("exporter", ask()), OTHER_ID: ("renderer", question)})
        )
        self.assertIn(phone_words.LISTING_HEAD, printed)
        self.assertIn("- exporter waits since", printed)
        self.assertIn(f"  id: {ASK_ID}", printed)
        self.assertIn(f"  asks: {COMMAND}", printed)
        self.assertIn("  answers: allow (Allow) or deny (Deny): ", printed)
        self.assertNotIn("renderer", printed)
        self.assertIn("(1 other ask(s)", printed)

    def test_none_waiting(self) -> None:
        self.assertEqual(phone_words.lines({}), [phone_words.NONE_WAITING])

    def test_labels(self) -> None:
        self.assertEqual(phone_words.label(ask(), phone_words.ALLOW), "Allow")
        self.assertEqual(phone_words.label(ask(), phone_words.DENY), "Deny")
        self.assertFalse(phone_words.answerable(ask(kind="dialog")))


if __name__ == "__main__":
    unittest.main()
