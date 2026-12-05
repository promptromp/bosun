"""What else counts as my approval since 2026-12-05 (lib/approval_words.py): a request that asks for the
action, a one-edit typo of a long yes word, "approve" alone, and an itemized answer read item by item; each
with the no, wait, later or question about the same item that still approves nothing."""

from __future__ import annotations

import unittest

import approval_words


ITEMIZED = "re approvals - 1. approved 2. no slack i want to connect for now 3. approved"


class Case(unittest.TestCase):
    def check(self, cases: list[tuple[str, str]], wanted: bool) -> None:
        for quote, prompt in cases:
            with self.subTest(quote=quote, prompt=prompt):
                self.assertEqual(approval_words.approval_quote_in(quote, [prompt]), wanted)


class RequestTest(Case):
    def test_a_request_for_the_action_says_yes(self) -> None:
        self.check(
            [
                ("can you mark them all ready for me?", "can you mark them all ready for me?"),
                ("Could you please send it?", "could you please send it?"),
                ("can you go ahead and re-queue 126?", "can you go ahead and re-queue 126?"),
                ("would you do 1 and 3", "would you do 1 and 3"),
                ("1. can you post it?", "1. can you post it? 2. hold that one"),
            ],
            True,
        )

    def test_a_question_or_a_request_for_me_says_no_yes(self) -> None:
        self.check(
            [
                ("can you explain 2?", "can you explain 2?"),
                ("can you send me the link?", "can you send me the link?"),
                ("can you wait?", "can you wait?"),
                ("can you not post it?", "can you not post it?"),
                ("can you merge it?", "can you merge it?"),  # a merge asks again
                ("can you mark it ready? and what about 3?", "can you mark it ready? and what about 3?"),
                ("mark them all ready", "can you mark them all ready for me?"),  # without the request
                ("is it ready?", "is it ready?"),
                ("approved?", "approved?"),
            ],
            False,
        )


class TypoTest(Case):
    def test_a_one_edit_typo_of_a_long_yes_word_reads_as_the_word(self) -> None:
        self.check(
            [
                ("aprpoved", "aprpoved"),  # two letters swapped
                ("aproved", "aproved"),  # one missing
                ("approoved", "approoved"),  # one more
                ("confirmd", "confirmd"),
                ("approvd", "approvd"),
            ],
            True,
        )

    def test_a_typo_still_needs_no_negation_and_short_words_stay_as_they_are(self) -> None:
        self.check(
            [
                ("aprpoved", "aprpoved, not now"),
                ("aprpoved", "aprpoved?"),
                ("yet", "yet"),  # a letter from yes
                ("eyes", "eyes"),
                ("on", "on"),
                ("disapproved", "disapproved"),
                ("apporvde it", "apporvde it"),  # two edits
            ],
            False,
        )
        self.assertEqual(approval_words.one_edit_apart("aprpoved", "approved"), True)
        self.assertEqual(approval_words.one_edit_apart("apporvde", "approved"), False)


class ApproveAloneTest(Case):
    def test_approve_alone_or_as_an_items_answer_says_yes(self) -> None:
        self.check(
            [
                ("approve", "approve"),
                ("approve, please", "Approve, please"),
                ("re 1 - approve", "re 1 - approve, re 2 - hold for now"),
                ("1. approve", "1. approve\n2. no"),
            ],
            True,
        )

    def test_approve_in_a_sentence_or_without_its_item_number_says_no_yes(self) -> None:
        self.check(
            [
                ("approve", "who needs to approve this"),
                ("approve this one", "approve this one"),
                ("approve", "re 1 - approve, re 2 - hold"),  # which item it answers is lost
                (
                    "approve https://github.com/acme/exporter/pull/7",
                    "approve https://github.com/acme/exporter/pull/7",
                ),
            ],
            False,
        )


class ItemizedTest(Case):
    def test_a_no_in_one_item_holds_only_that_item(self) -> None:
        self.check(
            [
                ("1. approved", ITEMIZED),
                ("3. approved", ITEMIZED),
                ("1 and 3 yes", "1 and 3 yes, 2 later"),
                ("1 yes", "1 yes\n2 no"),
                ("2. approved", "1. no\n2. approved"),
                ("2) ok", "1) wait for CI 2) ok"),
                ("1. approved", "1. approved\n2. can you explain what it does?"),
                ("1. yes 2. yes", "1. yes 2. yes 3. no"),  # over several items, each a yes
                ("1 and 3 yes, 2 skip", "1 and 3 yes, 2 skip"),  # over several, none holds a no
            ],
            True,
        )

    def test_the_item_with_the_no_or_a_quote_over_it_approves_nothing(self) -> None:
        self.check(
            [
                ("2. no slack", ITEMIZED),
                (ITEMIZED, ITEMIZED),  # over the item that says no
                ("1 and 3 yes, 2 later", "1 and 3 yes, 2 later"),  # over the one put off
                ("2 no", "1 yes\n2 no"),
                ("1. yes", "no - 1. yes 2. yes"),  # a no before the first item holds them all
                ("1. yes", "wait. 1. yes 2. yes"),
                ("yes", "1. yes 2. yes"),  # an item's yes without its number
                ("2. can you explain what it does?", "1. approved\n2. can you explain what it does?"),
            ],
            False,
        )

    def test_numbers_in_a_sentence_start_no_items(self) -> None:
        self.check(
            [
                ("yes", "yes, version 2. no wait"),  # one item: a no anywhere still holds it
                ("go ahead", "go ahead, 10 minutes later"),
                ("ok", "ok #126 and #127 later"),
                ("yes to 2 of them", "yes to 2 of them, 3 more later"),
            ],
            False,
        )
        self.check([("approved", "approved\n1.5 is fine")], True)


if __name__ == "__main__":
    unittest.main()
