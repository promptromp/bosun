"""What the code checks of my approval since 2026-12-05 (lib/approval_words.py): only that the quote is my
own words, all of a prompt or at least MIN_QUOTE_CHARS of its whole words, outside quotation marks. Whether
they say yes is the orchestrator's judgment (orchestrator/policy.md), measured by evals/approvals/."""

from __future__ import annotations

import unittest

import approval_words


# The replies refused on 2026-12-05 before this change (evals/approvals/cases.jsonl has them with the plan).
REFUSED_BEFORE = [
    ("Proved.", "Proved."),
    ("Approved.", "Approved. By the way, I don't see these 2 items in the phone app, why?"),
    ("Approved.", "Approved. By the way the second card, it's not clear what it does"),
    ("Approved both? Go ahead.", "Approved both? Go ahead. I still can't approve it from the iPhone app"),
]


class Case(unittest.TestCase):
    def check(self, cases: list[tuple[str, str]], wanted: bool) -> None:
        for quote, prompt in cases:
            with self.subTest(quote=quote, prompt=prompt):
                self.assertEqual(approval_words.approval_quote_in(quote, [prompt]), wanted)


class MyWordsTest(Case):
    def test_my_words_count_whatever_else_the_prompt_says(self) -> None:
        self.check(REFUSED_BEFORE, True)

    def test_all_of_a_short_prompt_or_enough_whole_words_of_a_longer_one(self) -> None:
        self.check(
            [
                ("ok", "ok"),
                ("Yes!", "yes"),
                ("1 and 3", "1 and 3"),
                ("go ahead", "Go ahead, and thanks for the summary"),
                ("1. approved", "1. approved 2. no 3. approved"),
            ],
            True,
        )

    def test_a_short_part_a_part_word_or_words_i_did_not_type_do_not(self) -> None:
        self.check(
            [
                ("ok", "ok, and what about the other one?"),  # a part under MIN_QUOTE_CHARS
                ("es, sta", "yes, staging"),  # inside words
                ("go ahead and send", "go ahead"),  # not in the prompt
                ("send it now", 'Bob wrote "send it now", what do you think'),  # someone else's words
                ("", "yes"),
                ("...", "yes ..."),
            ],
            False,
        )

    def test_compared_as_typed(self) -> None:
        self.check(
            [
                ("Approved", "\uff21pproved"),  # fullwidth A, folded
                ("don't merge yet", "Don\u2019t merge yet"),  # typographic apostrophe
                ("go\u200b ahead", "go ahead"),  # zero-width space taken out
            ],
            True,
        )


class StatementTest(Case):
    def test_words_in_needs_only_whole_words(self) -> None:
        self.assertTrue(approval_words.words_in("ask Dana", ["for merges ask Dana first"]))
        self.assertFalse(approval_words.words_in("sk Dan", ["for merges ask Dana first"]))


if __name__ == "__main__":
    unittest.main()
