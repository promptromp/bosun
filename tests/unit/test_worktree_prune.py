"""lib/worktree_prune.py: which worktrees may go, the offer's words and what an answer means."""

from __future__ import annotations

import unittest
from dataclasses import replace

import decisions
import ledger
import worktree_prune as wp


RULES = wp.Rules(("testflight-*", "tf-*"), 2.0)
PR = wp.PullRequest(42, wp.MERGED, "a" * 40)
DONE = wp.Worktree(
    "/w/acme.worktrees/fix-vat", "/w/acme", "a" * 40, "fix-vat", changed=0, pr=PR, past_pr=False
)
BUILD = wp.Worktree(
    "/w/acme.worktrees/testflight-1a2b3c4",
    "/w/acme",
    "b" * 40,
    None,
    changed=0,
    on_remote=True,
    idle_days=3.5,
)


class JudgeTest(unittest.TestCase):
    def verdict(self, worktree: wp.Worktree) -> tuple[bool, str]:
        found = wp.judge(worktree, RULES)
        return found.removable, found.why

    def test_a_merged_clean_worktree_at_its_pull_requests_push_may_go(self) -> None:
        self.assertEqual(self.verdict(DONE), (True, "pull request #42 merged"))
        closed = replace(DONE, pr=replace(PR, state=wp.CLOSED))
        self.assertEqual(self.verdict(closed), (True, "pull request #42 closed"))

    def test_each_keep_rule_keeps_it_and_says_why(self) -> None:
        cases = {
            "locked (git worktree lock)": replace(DONE, locked=True),
            "a process runs in it": replace(DONE, busy="a process runs in it"),
            "its status could not be read": replace(DONE, changed=None),
            "1 uncommitted or untracked file": replace(DONE, changed=1),
            "3 uncommitted or untracked files": replace(DONE, changed=3),
            "the pull requests could not be read": replace(DONE, prs_read=False, pr=None),
            "no pull request": replace(DONE, pr=None),
            "open pull request #42": replace(DONE, pr=replace(PR, state=wp.OPEN)),
            "commits beyond pull request #42's last push": replace(DONE, past_pr=True),
            "whether it has commits beyond #42's last push is unknown": replace(DONE, past_pr=None),
        }
        for why, worktree in cases.items():
            with self.subTest(why):
                self.assertEqual(self.verdict(worktree), (False, why))

    def test_a_detached_build_untouched_for_days_with_its_commit_pushed_may_go(self) -> None:
        self.assertEqual(self.verdict(BUILD), (True, "detached, untouched for 4 days, its commit pushed"))
        self.assertTrue(self.verdict(replace(BUILD, path="/w/acme.worktrees/tf-198-66b6fe8"))[0])

    def test_a_detached_worktree_stays_when_any_of_its_rules_fails(self) -> None:
        cases = {
            "detached, not named like BOSUN_WORKTREE_PRUNE_DETACHED": replace(
                BUILD, path="/w/acme.worktrees/base-1"
            ),
            "detached, touched 1.0 days ago": replace(BUILD, idle_days=1.0),
            "detached, its age could not be read": replace(BUILD, idle_days=None),
            "detached, its commit is on no remote branch": replace(BUILD, on_remote=False),
            "1 uncommitted or untracked file": replace(BUILD, changed=1),
            "a process runs in it": replace(BUILD, busy="a process runs in it"),
        }
        for why, worktree in cases.items():
            with self.subTest(why):
                self.assertEqual(self.verdict(worktree), (False, why))
        self.assertEqual(self.verdict(replace(BUILD, on_remote=None))[0], False)

    def test_a_star_takes_every_detached_worktree(self) -> None:
        anything = wp.Rules(("*",), 2.0)
        self.assertTrue(wp.judge(replace(BUILD, path="/w/acme.worktrees/base-1"), anything).removable)

    def test_the_plan_lists_what_may_go_first(self) -> None:
        kept = replace(DONE, path="/w/acme.worktrees/a-first", changed=2)
        verdicts = wp.plan([kept, DONE], RULES)
        self.assertEqual([v.removable for v in verdicts], [True, False])
        self.assertEqual(
            wp.listing(verdicts),
            "may go (1):\n  acme.worktrees/fix-vat: pull request #42 merged\n"
            "stays (1):\n  acme.worktrees/a-first: 2 uncommitted or untracked files",
        )

    def test_settings_with_a_bad_day_count_fall_back_to_two_days(self) -> None:
        self.assertEqual(wp.Rules.from_settings("tf-* x-*", "soon"), wp.Rules(("tf-*", "x-*"), 2.0))
        self.assertEqual(wp.Rules.from_settings("", "5"), wp.Rules((), 5.0))


class OfferTest(unittest.TestCase):
    def test_the_details_start_with_the_count_and_size_and_end_with_what_each_answer_does(self) -> None:
        text = wp.details([wp.judge(DONE, RULES)], "about 2.4 GB")
        lines = text.splitlines()
        self.assertEqual(lines[0], "1 worktree is done (about 2.4 GB): remove them to free the space?")
        self.assertIn("- acme.worktrees/fix-vat: pull request #42 merged", lines)
        self.assertTrue(lines[-1].startswith(f"{wp.KEEP}: nothing is removed, and no offer for 7 days"))

    def test_a_long_list_is_cut_to_fit_the_ledger_and_says_how_many_more(self) -> None:
        many = [
            wp.judge(replace(DONE, path=f"/w/acme.worktrees/branch-with-a-long-name-{n:03}"), RULES)
            for n in range(200)
        ]
        text = wp.details(many, "")
        self.assertLessEqual(len(text), ledger.MAX_DETAILS_LENGTH)
        self.assertRegex(text, r"- and \d+ more \(bosun worktrees lists them\)")
        self.assertTrue(text.startswith("200 worktrees are done: "))

    def test_the_options_are_ones_the_phone_shows(self) -> None:
        self.assertIsNone(decisions.option_problem([wp.REMOVE, wp.KEEP]))
        self.assertIsNone(decisions.recommended_problem([wp.REMOVE, wp.KEEP], wp.REMOVE))

    def test_what_an_answer_means(self) -> None:
        self.assertEqual(wp.answer_action(decisions.OPEN, ""), wp.WAIT)
        self.assertEqual(wp.answer_action(decisions.DECIDED, wp.REMOVE), wp.DO_REMOVE)
        self.assertEqual(wp.answer_action(decisions.APPLIED, wp.REMOVE), wp.DO_REMOVE)
        self.assertEqual(wp.answer_action(decisions.DECIDED, wp.KEEP), wp.DO_KEEP)
        self.assertEqual(wp.answer_action(decisions.DECIDED, "only the phone ones"), wp.FORGET)
        # sdrmtt: an answer recorded with the list's mark, before `ledger decided` took the option itself
        self.assertEqual(wp.answer_action(decisions.DECIDED, "Remove them (recommended)"), wp.DO_REMOVE)
        self.assertEqual(wp.answer_action(decisions.DECIDED, "keep them for now"), wp.DO_KEEP)
        self.assertEqual(wp.answer_action(decisions.DROPPED, ""), wp.FORGET)

    def test_an_offered_worktree_goes_only_unchanged_and_still_removable(self) -> None:
        entry = wp.offered([wp.judge(DONE, RULES)])[0]
        self.assertIsNone(wp.still_removable(entry, wp.judge(DONE, RULES)))
        self.assertEqual(wp.still_removable(entry, None), "no longer there")
        moved = wp.judge(replace(DONE, head="c" * 40), RULES)
        self.assertEqual(wp.still_removable(entry, moved), "its HEAD moved since the offer")
        dirty = wp.judge(replace(DONE, changed=1), RULES)
        self.assertEqual(wp.still_removable(entry, dirty), "1 uncommitted or untracked file")


if __name__ == "__main__":
    unittest.main()
