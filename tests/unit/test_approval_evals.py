"""The approval eval set (evals/approvals/cases.jsonl) stays readable for a runner, and every reply in it
passes the code's own check as my words: what each approves is the orchestrator's to judge, never refused
before it can."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Any

import approval_words


CASES = Path(__file__).resolve().parents[2] / "evals" / "approvals" / "cases.jsonl"
ANSWERS = {"yes", "no", "ask"}
SOURCES = {"real", "made"}


def cases() -> list[dict[str, Any]]:
    return [json.loads(line) for line in CASES.read_text().splitlines() if line.strip()]


class EvalSetTest(unittest.TestCase):
    def test_every_case_is_complete(self) -> None:
        ids = [case["id"] for case in cases()]
        self.assertEqual(len(ids), len(set(ids)), "ids repeat")
        for case in cases():
            with self.subTest(case=case["id"]):
                self.assertEqual(set(case), {"id", "plan", "reply", "expect", "source", "note"})
                numbers = {str(item["n"]) for item in case["plan"]}
                self.assertEqual(set(case["expect"]), numbers)
                self.assertLessEqual(set(case["expect"].values()), ANSWERS)
                self.assertIn(case["source"], SOURCES)
                for item in case["plan"]:
                    self.assertEqual(set(item), {"n", "item", "action"})

    def test_the_real_refused_replies_and_the_negatives_are_there(self) -> None:
        replies = {case["reply"] for case in cases()}
        for wanted in ("Proved.", "1 yes 2 no", "wait on 2", "yes?", "should I approve?"):
            self.assertIn(wanted, replies)

    def test_every_reply_counts_as_my_words(self) -> None:
        for case in cases():
            with self.subTest(case=case["id"]):
                self.assertTrue(approval_words.approval_quote_in(case["reply"], [case["reply"]]))


if __name__ == "__main__":
    unittest.main()
