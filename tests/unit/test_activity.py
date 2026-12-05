"""Unit tests for who said a prompt (lib/activity.py, lib/approvals.py): what I typed, what I sent from the
phone through the relay (mine, marked as the phone's, never genuine) and what bosun pasted (never mine).
Fictional data: acme's invoice exporter."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import activity
import approvals


PHONE_TEXT = "go with option b for the exporter"


class TestWhoSaid(unittest.TestCase):
    def test_phone_message_is_mine_but_not_genuine(self) -> None:
        phone = {activity.prompt_hash(PHONE_TEXT)}
        self.assertEqual(activity.who_said(PHONE_TEXT, phone=phone), "phone")
        self.assertTrue(activity.is_mine(PHONE_TEXT, phone=phone))
        self.assertFalse(approvals.is_genuine(PHONE_TEXT, approvals.Speaker(phone=frozenset(phone))))
        # wrapped as a long paste, or with other white space, it is still the phone's
        wrapped = f"<pasted_content id='1'>{PHONE_TEXT.replace(' ', '  ')}</pasted_content id='1'>"
        self.assertEqual(activity.who_said(wrapped, phone=phone), "phone")
        self.assertFalse(approvals.is_genuine(wrapped, approvals.Speaker(phone=frozenset(phone))))

    def test_answer_text_is_bosuns_paste(self) -> None:
        """On both lists (the answer path notes what it types as bosun's paste), the paste wins: bosun's
        own typing is never "you" nor "phone"."""
        both = {activity.prompt_hash(PHONE_TEXT)}
        self.assertIsNone(activity.who_said(PHONE_TEXT, pasted=both, phone=both))
        self.assertFalse(activity.is_mine(PHONE_TEXT, both, phone=both))
        speaker = approvals.Speaker(pasted=frozenset(both), phone=frozenset(both))
        self.assertFalse(approvals.is_genuine(PHONE_TEXT, speaker))

    def test_a_typed_prompt_stays_mine_and_genuine(self) -> None:
        """A prompt typed at the desk or sent by Remote Control (an ordinary user turn) is "you", with an
        empty phone list or one that holds something else."""
        for phone in (set(), {activity.prompt_hash("something else")}):
            self.assertEqual(activity.who_said(PHONE_TEXT, phone=phone), "you")
            self.assertTrue(activity.is_mine(PHONE_TEXT, (), "", phone))
            self.assertTrue(approvals.is_genuine(PHONE_TEXT, approvals.Speaker(phone=frozenset(phone))))

    def test_what_is_never_mine_stays_so_with_a_phone_list(self) -> None:
        drain = "Bosun resumed this session."
        for text in ("/model opus", "[bosun] check-in", drain, "", "  "):
            phone = {activity.prompt_hash(text)}
            self.assertIsNone(activity.who_said(text, phone=phone, drain_prompt=drain), text)
            self.assertFalse(activity.is_mine(text, (), drain, phone), text)

    def test_the_drain_prompt_is_still_the_third_argument(self) -> None:
        """is_mine's positional callers pass the drain prompt third: the phone list comes after it."""
        drain = "Bosun resumed this session."
        self.assertFalse(activity.is_mine(drain, (), drain))
        self.assertFalse(approvals.is_genuine(drain, approvals.Speaker(frozenset(), drain)))


class TestPhoneMessageProblem(unittest.TestCase):
    def test_phone_message_problem_refuses_slash_bang_and_hash_after_space(self) -> None:
        refused = ("/model opus", "  /clear", "\n\t/effort high", "!ls", "  ! rm -r x", " #note", "#remember")
        for text in refused:
            with self.subTest(text=text):
                self.assertIn("/, ! or #", activity.phone_message_problem(text) or "")
        for text in ("", "   \n"):
            with self.subTest(text=text):
                self.assertIn("empty", activity.phone_message_problem(text) or "")
        self.assertIsNone(activity.phone_message_problem("go with b, not /model! #2 please"))

    def test_phone_message_problem_counts_code_points(self) -> None:
        self.assertIsNone(activity.phone_message_problem("é" * activity.PHONE_MESSAGE_MAX))
        self.assertEqual(activity.PHONE_MESSAGE_MAX, 2000)
        self.assertIn("2,000", activity.phone_message_problem("é" * 2001) or "")


if __name__ == "__main__":
    unittest.main()
