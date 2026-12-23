"""Unit tests for a report of no CI (`ledger report --ci none`) under a pre-approval: when a PR gets no checks
at all (lib/no_ci.py), how the guard reads that from GitHub (pr_wait.read_pr_checks), and the guard letting a
pre-approved merge or ready through on it, and nothing else."""

from __future__ import annotations

import json
import sys
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import approvals
import guard
import ledger
import no_ci
import pr_wait
import queue_watch
from test_approvals import PR, PR_URL, run
from test_pre_approvals import MERGE, YES, PreApprovalTestCase


NOW = datetime(2026, 1, 5, 10, 0, tzinfo=UTC)
OLD, FRESH = "2026-01-05T09:55:00+00:00", "2026-01-05T09:55:01+00:00"
NONE = no_ci.PrChecks(PR_URL, none=True, mergeable="MERGEABLE", head_at="2026-01-05T09:00:00Z")


class RuleTest(unittest.TestCase):
    def problem(self, seen: no_ci.PrChecks | None = NONE, reported_at: str = OLD) -> str:
        return no_ci.problem(seen, PR_URL, reported_at, NOW) or ""

    def test_none_listed_mergeable_and_five_minutes_on_gets_no_checks(self) -> None:
        self.assertEqual(self.problem(), "")

    def test_what_does_not_bear_it_out(self) -> None:
        cases: list[tuple[no_ci.PrChecks | None, str]] = [
            (None, "did not read"),
            (replace(NONE, url=PR_URL + "0"), "did not read"),
            (replace(NONE, error="gh pr view failed: HTTP 502"), "could not read .* HTTP 502"),
            (replace(NONE, none=False), "GitHub lists checks on it"),
            (replace(NONE, mergeable="CONFLICTING"), "conflicts with its base"),
            (replace(NONE, mergeable="UNKNOWN"), "has not said yet"),
            (replace(NONE, mergeable=""), "has not said yet"),
        ]
        for seen, said in cases:
            with self.subTest(said=said):
                self.assertRegex(self.problem(seen), said)

    def test_a_report_or_a_commit_too_recent_may_still_get_checks(self) -> None:
        for seen, reported_at in [
            (NONE, FRESH),
            (replace(NONE, head_at=FRESH), OLD),
            (replace(NONE, head_at=""), OLD),
            (NONE, "not a time"),
        ]:
            with self.subTest(seen=seen, reported_at=reported_at):
                said = self.problem(seen, reported_at)
                self.assertIn(f"bosun pr-wait {PR_URL} --until ready", said)


class ReadTest(unittest.TestCase):
    def read(self, answer: Any) -> no_ci.PrChecks:
        self.calls: list[tuple[list[str], float]] = []

        def gh(args: list[str], seconds: float) -> str:
            self.calls.append((args, seconds))
            if isinstance(answer, Exception):
                raise answer
            return json.dumps(answer)

        return pr_wait.read_pr_checks(PR_URL, gh)

    def test_it_reads_the_checks_whether_it_merges_and_its_newest_commit(self) -> None:
        commits = [{"committedDate": "2026-01-04T09:00:00Z"}, {"committedDate": "2026-01-05T09:00:00Z"}]
        view = {"statusCheckRollup": [], "mergeable": "MERGEABLE", "commits": commits}
        self.assertEqual(self.read(view), NONE)
        ((args, seconds),) = self.calls
        self.assertEqual(args[:3], ["pr", "view", PR_URL])
        self.assertLessEqual(seconds, queue_watch.GUARD_SECONDS)
        passed = {**view, "statusCheckRollup": [{"name": "test", "conclusion": "SUCCESS"}]}
        self.assertFalse(self.read(passed).none)

    def test_what_it_cannot_read_is_never_no_checks(self) -> None:
        answers: tuple[Any, ...] = (
            queue_watch.QueueWatchError("gh pr view failed: HTTP 502"),
            [],
            {"mergeable": "MERGEABLE"},
            {"statusCheckRollup": None},
        )
        for answer in answers:
            with self.subTest(answer=answer):
                seen = self.read(answer)
                self.assertTrue(seen.error)
                self.assertFalse(seen.none)


class GuardTest(PreApprovalTestCase):
    """A pre-approved merge on a PR whose window reported no CI, six minutes ago."""

    def setUp(self) -> None:
        super().setUp()
        self.now = datetime.now(UTC)
        self.seen = replace(NONE, head_at=(self.now - timedelta(hours=1)).isoformat())
        self.reader = mock.Mock(side_effect=lambda _url: self.seen)
        patcher = mock.patch.object(guard, "READ_CHECKS", self.reader)
        patcher.start()
        self.addCleanup(patcher.stop)

    def reported(self, ci: str = "none", open_points: str = "", minutes: int = 6) -> None:
        at = (self.now - timedelta(minutes=minutes)).isoformat(timespec="seconds")
        with mock.patch.object(ledger, "now", return_value=at):
            self.hand_over()
            self.report(open_points, ci)

    def waiting(self, *grant: str, command: str = MERGE) -> dict[str, Any]:
        self.grant(*grant)
        run("propose", PR, "--run", command)
        return self.merge_call(command)

    def test_goes_through_once_github_shows_no_checks(self) -> None:
        self.reported()
        call = self.waiting()
        self.assertIsNone(self.denial(call))
        self.assertTrue(self.allowed(call))
        self.assertEqual(self.item(PR)["history"][-1]["note"], approvals.PRE_APPROVAL)
        self.assertFalse(self.allowed(call))  # once

    def test_a_pre_approved_ready_goes_the_same_way(self) -> None:
        self.reported()
        self.assertTrue(self.allowed(self.waiting("--action", "ready", command=f"gh pr ready {PR_URL}")))

    def test_refused_while_github_does_not_bear_it_out(self) -> None:
        self.reported()
        call = self.waiting()
        for seen, said in [
            (replace(self.seen, none=False), "GitHub lists checks on it"),
            (replace(self.seen, mergeable="CONFLICTING"), "conflicts with its base"),
            (replace(self.seen, head_at=self.now.isoformat()), "bosun pr-wait"),
            (no_ci.PrChecks(PR_URL, error="gh took more than 8s"), "could not read"),
        ]:
            with self.subTest(said=said):
                self.seen = seen
                self.assertIn(said, self.denial(call) or "")
                self.assertFalse(self.allowed(call))

    def test_refused_right_after_the_report(self) -> None:
        self.reported(minutes=4)
        self.assertIn("bosun pr-wait", self.denial(self.waiting()) or "")

    def test_refused_with_something_open_or_a_newer_hand_over(self) -> None:
        self.reported(open_points="which rounding?")
        call = self.waiting()
        self.assertIn("with nothing open", self.denial(call) or "")
        self.reported()
        self.hand_over()
        self.assertIn("with nothing open", self.denial(call) or "")
        self.reader.assert_not_called()

    def test_refused_without_a_pre_approval(self) -> None:
        self.reported()
        run("propose", PR, "--run", MERGE)
        self.assertIsNotNone(self.denial(self.merge_call()))
        self.reader.assert_not_called()

    def test_github_is_read_only_for_a_report_of_no_ci(self) -> None:
        self.reported(ci="green")
        self.assertTrue(self.allowed(self.waiting()))
        self.reader.assert_not_called()

    def test_standing_approvals_still_need_green(self) -> None:
        self.reported()
        items = self.items()
        self.assertFalse(approvals.pr_ready(items[PR], items))
        self.assertEqual(queue_watch.green_report(items[PR], items), "")
        ready = f"gh pr ready {PR_URL}"
        run("propose", PR, "--run", ready)
        said = self.denial(self.merge_call(ready)) or ""  # pr-housekeeping is on
        self.assertIn("CI-green report", said)
        standing = approvals.Standing(classes=frozenset({approvals.CI_INFRA_RETRY}))
        self.assertIn(
            "CI-green report",
            approvals.infra_requeue_problem(items[PR], items, MERGE, standing, self.now) or "",
        )
        self.reader.assert_not_called()

    def test_a_second_merge_needs_the_first_to_fail_and_a_new_report(self) -> None:
        self.reported()
        call = self.waiting()
        self.assertTrue(self.allowed(call))
        with ledger.locked_ledger(write=True) as book:
            ledger.record(book["items"][PR], approvals.APPROVAL_FAILED, "gh: not mergeable")
        run("propose", PR, "--run", MERGE)
        self.assertIn("since its last merge run", self.denial(call) or "")
        later = self.now + timedelta(minutes=10)
        self.now = later
        self.reported(minutes=6)
        with mock.patch.object(approvals, "clock", return_value=later):
            self.assertTrue(self.allowed(call))
        self.assertIn(YES, json.dumps(self.item(PR)["history"]))


if __name__ == "__main__":
    unittest.main()
