"""Unit tests for `bosun pr-wait` (lib/pr_wait.py): waiting for PRs to merge or turn ready over queue_watch's
reads and verdict, a line per change, the last line and its exit code (done, action, time limit), a queue run
from before the wait, unreadable PRs, and usage errors. GitHub is a fake runner; the clock is injected, so
nothing sleeps. Fictional data: acme's invoice exporter."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import no_ci
import pr_wait
import queue_watch


URL = "https://github.com/acme/exporter/pull/102"
OTHER = "https://github.com/acme/exporter/pull/103"
START = datetime(2026, 1, 5, 10, 0, tzinfo=UTC)
RUN_URL = "https://github.com/acme/exporter/actions/runs/1"
OTHER_RUN_URL = "https://github.com/acme/exporter/actions/runs/2"


def pr(
    number: int = 102,
    state: str = "OPEN",
    mergeable: str = "MERGEABLE",
    status: str = "BLOCKED",
    auto: bool = False,
) -> dict[str, Any]:
    return {
        "state": state,
        "mergeable": mergeable,
        "mergeStateStatus": status,
        "autoMergeRequest": {"enabledAt": "x"} if auto else None,
        "baseRefName": "main",
        "number": number,
    }


def group_run(
    number: int, minutes: int, status: str = "completed", conclusion: str = "success"
) -> dict[str, Any]:
    return {
        "headBranch": f"gh-readonly-queue/main/pr-{number}-{minutes:04d}",
        "status": status,
        "conclusion": conclusion,
        "createdAt": (START + timedelta(minutes=minutes)).isoformat(),
        "url": RUN_URL,
    }


def entry(added: str = "", queued: bool = False) -> str:
    """gh api's lines for the PR's merge-queue events (queue_watch.ENTRY_JQ): an earlier entry that left,
    then one added at <added>, still in the queue or left again; none without <added>."""
    if not added:
        return ""
    events = [
        ("added_to_merge_queue", "2026-01-01T00:00:00Z"),
        ("removed_from_merge_queue", "2026-01-01T00:10:00Z"),
    ]
    events.append(("added_to_merge_queue", added))
    if not queued:
        events.append(("removed_from_merge_queue", added))
    return "".join(json.dumps({"event": e, "created_at": at}) + "\n" for e, at in events)


def number_of(args: list[str]) -> int:
    return int(args[1].split("/issues/", 1)[1].split("/", 1)[0])


def check(name: str, run: int, conclusion: str, workflow: str = "CI") -> dict[str, Any]:
    """A check run of an Actions workflow run, as the rollup lists it (no conclusion while it runs)."""
    return {
        "__typename": "CheckRun",
        "name": name,
        "workflowName": workflow,
        "status": "COMPLETED" if conclusion else "IN_PROGRESS",
        "conclusion": conclusion,
        "detailsUrl": f"https://github.com/acme/invoice-exporter/actions/runs/{run}/job/{run * 10}",
    }


class FakeGitHub:
    """Rounds of GitHub: each round's PRs (by number), merge-group runs and checks (by number)."""

    def __init__(self, rounds: list[dict[str, Any]]) -> None:
        self.rounds, self.round = rounds, 0
        self.calls: list[list[str]] = []

    def now(self) -> dict[str, Any]:
        return self.rounds[min(self.round, len(self.rounds) - 1)]

    def __call__(self, args: list[str], seconds: float) -> str:
        self.calls.append(args)
        state = self.now()
        if args[:2] == ["run", "list"]:
            return json.dumps(state.get("runs", []))
        if args[0] == "api" and "/issues/" in args[1]:
            return str(state.get("entries", {}).get(number_of(args), entry()))
        if args[0] == "api":  # a run, its jobs or a PR, by path (gh api fails on any other)
            if args[1] not in state.get("api", {}):
                raise queue_watch.QueueWatchError(f"gh api {args[1]} failed: HTTP 404")
            return json.dumps(state["api"][args[1]])
        number = int(args[2].rsplit("/", 1)[1])
        if "fail" in state and number in state["fail"]:
            raise queue_watch.QueueWatchError("gh pr view failed: HTTP 502")
        if args[-1] == pr_wait.CHECK_FIELDS:
            return json.dumps({"statusCheckRollup": state.get("checks", {}).get(number, [])})
        return json.dumps(state["prs"][number])


def job(name: str, conclusion: str | None, started: bool = True) -> dict[str, Any]:
    """A job of GitHub's jobs answer: one no runner picked up has runner 0 and no steps."""
    steps = [{"name": "checkout"}] if started else []
    return {"name": name, "conclusion": conclusion, "runner_id": 7 if started else 0, "steps": steps}


def run_api(run: int, jobs: list[dict[str, Any]], conclusion: str | None = "failure") -> dict[str, Any]:
    """gh api's answers for a PR run <run> of 102 at its head: the run, its latest attempt's jobs, the PR."""
    repo = "repos/acme/exporter"
    return {
        f"{repo}/actions/runs/{run}": {
            "event": "pull_request",
            "status": "completed" if conclusion else "in_progress",
            "conclusion": conclusion,
            "created_at": "2026-01-05T09:50:00Z",
            "head_sha": "abc",
            "pull_requests": [{"number": 102}],
        },
        f"{repo}/actions/runs/{run}/jobs?filter=latest&per_page=100": {"jobs": jobs},
        f"{repo}/pulls/102": {"state": "open", "head": {"sha": "abc"}},
    }


class FakeClock:
    def __init__(self, github: FakeGitHub) -> None:
        self.at, self.github = START, github
        self.slept: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.at += timedelta(seconds=seconds)
        self.github.round += 1

    def clock(self) -> pr_wait.Clock:
        return pr_wait.Clock(lambda: self.at, self.sleep)


def wait(rounds: list[dict[str, Any]], *argv: str) -> tuple[int, list[str], FakeClock]:
    github = FakeGitHub(rounds)
    clock = FakeClock(github)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = pr_wait.main(list(argv), runner=github, clock=clock.clock())
    return code, out.getvalue().splitlines(), clock


class MergedTest(unittest.TestCase):
    def test_queued_then_merged_is_done(self) -> None:
        rounds: list[dict[str, Any]] = [
            {"prs": {102: pr()}, "runs": [group_run(102, 1, status="in_progress")]},
            {"prs": {102: pr()}, "runs": [group_run(102, 1, status="in_progress")]},  # no change: no line
            {"prs": {102: pr(state="MERGED")}},
        ]
        code, lines, clock = wait(rounds, URL)
        self.assertEqual(code, pr_wait.DONE)
        self.assertEqual(
            lines, [f"{URL}: in the merge queue ({RUN_URL})", f"{URL}: merged", "done: 1 PR(s) merged"]
        )
        self.assertEqual(clock.slept, [60.0, 60.0])

    def test_a_conflict_ends_it_with_the_next_step(self) -> None:
        rounds: list[dict[str, Any]] = [
            {"prs": {102: pr(), 103: pr(103)}},
            {"prs": {102: pr(state="MERGED"), 103: pr(103, mergeable="CONFLICTING", status="DIRTY")}},
        ]
        code, lines, _ = wait(rounds, URL, OTHER)
        self.assertEqual(code, pr_wait.ACTION)
        self.assertTrue(lines[-1].startswith(f"action: {OTHER}: conflicts with main"), lines)
        self.assertIn("merges main into its branch (no force-push)", lines[-1])

    def test_a_conflict_counts_with_auto_merge_on(self) -> None:
        code, _, _ = wait([{"prs": {102: pr(mergeable="CONFLICTING", status="DIRTY", auto=True)}}], URL)
        self.assertEqual(code, pr_wait.ACTION)

    def test_a_failed_queue_run_with_auto_merge_off_ends_it(self) -> None:
        rounds: list[dict[str, Any]] = [
            {"prs": {102: pr()}, "runs": [group_run(102, 1, status="in_progress")]},
            {"prs": {102: pr()}, "runs": [group_run(102, 1, conclusion="failure")]},
        ]
        code, lines, _ = wait(rounds, URL)
        self.assertEqual(code, pr_wait.ACTION)
        self.assertIn(f"its merge-queue run failed ({RUN_URL})", lines[-1])

    def test_a_failed_run_from_before_the_wait_does_not_count(self) -> None:
        """Re-queued after a failure: until the new group starts, the failed one is the latest; it started
        before the wait, so it is no verdict. With --since before it, it is."""
        before = {"prs": {102: pr()}, "runs": [group_run(102, -30, conclusion="failure")]}
        code, lines, _ = wait([before, before], URL, "--for", "60", "--every", "30")
        self.assertEqual(code, pr_wait.TIME_LIMIT)
        self.assertEqual(lines[0], f"{URL}: open; no merge-queue run seen yet")
        code, _, _ = wait([before], URL, "--since", (START - timedelta(hours=1)).isoformat())
        self.assertEqual(code, pr_wait.ACTION)

    def test_a_group_running_when_the_wait_starts_counts(self) -> None:
        """The merge was run a turn before the wait: its group started a minute earlier and is still running,
        so its failure ends the wait."""
        rounds: list[dict[str, Any]] = [
            {"prs": {102: pr()}, "runs": [group_run(102, -1, status="in_progress")]},
            {"prs": {102: pr()}, "runs": [group_run(102, -1, conclusion="failure")]},
        ]
        code, lines, _ = wait(rounds, URL, "--for", "300")
        self.assertEqual(code, pr_wait.ACTION, lines)
        self.assertEqual(lines[0], f"{URL}: in the merge queue ({RUN_URL})")

    def test_closed_unmerged_needs_action(self) -> None:
        code, lines, _ = wait([{"prs": {102: pr(state="CLOSED")}}], URL)
        self.assertEqual(
            (code, lines[-1]),
            (pr_wait.ACTION, f"action: {URL}: closed without merging; nothing more to wait for"),
        )

    def test_auto_merge_on_waits_for_checks_and_reads_no_runs_twice(self) -> None:
        code, lines, _ = wait([{"prs": {102: pr(auto=True)}}, {"prs": {102: pr(state="MERGED")}}], URL)
        self.assertEqual(code, pr_wait.DONE)
        self.assertEqual(lines[0], f"{URL}: auto-merge is on; waiting for its checks")


class ReadyTest(unittest.TestCase):
    def test_checks_running_then_passed_is_ready(self) -> None:
        running = [{"name": "test", "status": "IN_PROGRESS", "conclusion": ""}]
        passed = [
            {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"},
            {"context": "ci/x", "state": "SUCCESS"},
        ]
        rounds: list[dict[str, Any]] = [
            {"prs": {102: pr()}, "checks": {102: running}},
            {"prs": {102: pr()}, "checks": {102: passed}},
        ]
        code, lines, _ = wait(rounds, URL, "--until", "ready")
        self.assertEqual(code, pr_wait.DONE)
        self.assertEqual(
            lines,
            [f"{URL}: checks running", f"{URL}: ready: mergeable, every check passed", "done: 1 PR(s) ready"],
        )

    def test_no_checks_yet_waits_for_them(self) -> None:
        """Right after `gh pr create` GitHub lists no checks yet: that is no pass (PR 243, which a wait called
        ready before any check had started)."""
        passed = [check("test", 1, "SUCCESS")]
        rounds: list[dict[str, Any]] = [
            {"prs": {102: pr()}, "checks": {102: []}},
            {"prs": {102: pr()}, "checks": {102: [check("test", 1, "")]}},
            {"prs": {102: pr()}, "checks": {102: passed}},
        ]
        code, lines, _ = wait(rounds, URL, "--until", "ready")
        self.assertEqual(code, pr_wait.DONE)
        self.assertEqual(
            lines,
            [
                f"{URL}: no checks yet; waiting for GitHub to list them",
                f"{URL}: checks running",
                f"{URL}: ready: mergeable, every check passed",
                "done: 1 PR(s) ready",
            ],
        )

    def test_no_checks_past_the_grace_is_a_pr_that_gets_none(self) -> None:
        code, lines, clock = wait([{"prs": {102: pr()}, "checks": {102: []}}], URL, "--until", "ready")
        self.assertEqual(code, pr_wait.DONE)
        self.assertEqual(
            lines[-2], f"{URL}: ready: mergeable, and no checks appeared in 5 min (it gets none)"
        )
        self.assertGreaterEqual(clock.at - START, no_ci.NO_CHECKS_GRACE)
        self.assertLess(clock.at - START, no_ci.NO_CHECKS_GRACE + timedelta(minutes=2))

    def test_no_checks_past_the_grace_still_waits_for_mergeable(self) -> None:
        rounds: list[dict[str, Any]] = [{"prs": {102: pr(mergeable="UNKNOWN")}, "checks": {102: []}}] * 6
        rounds.append({"prs": {102: pr()}, "checks": {102: []}})
        code, lines, _ = wait(rounds, URL, "--until", "ready")
        self.assertEqual(code, pr_wait.DONE)
        self.assertIn(f"{URL}: no checks; GitHub has not said it is mergeable yet (UNKNOWN)", lines)

    def test_a_failed_check_needs_action(self) -> None:
        failed = [{"name": "lint", "conclusion": "FAILURE"}, {"name": "test", "conclusion": "SUCCESS"}]
        code, lines, _ = wait([{"prs": {102: pr()}, "checks": {102: failed}}], URL, "--until", "ready")
        self.assertEqual(
            (code, lines[-1]), (pr_wait.ACTION, f"action: {URL}: checks failed: lint: its window fixes them")
        )

    def test_a_cancelled_run_followed_by_a_newer_one_is_not_judged(self) -> None:
        old = [check("test", 7, "CANCELLED"), check("lint", 7, "CANCELLED")]
        running = [*old, check("test", 8, ""), check("lint", 8, "")]
        passed = [*old, check("test", 8, "SUCCESS"), check("lint", 8, "SUCCESS")]
        rounds: list[dict[str, Any]] = [
            {"prs": {102: pr()}, "checks": {102: running}},
            {"prs": {102: pr()}, "checks": {102: passed}},
        ]
        code, lines, _ = wait(rounds, URL, "--until", "ready")
        self.assertEqual(code, pr_wait.DONE)
        self.assertEqual(lines[0], f"{URL}: checks running")

    def test_a_cancelled_check_of_the_newest_run_needs_action(self) -> None:
        cancelled = [check("test", 7, "SUCCESS"), check("test", 8, "CANCELLED"), check("lint", 8, "SUCCESS")]
        code, lines, _ = wait([{"prs": {102: pr()}, "checks": {102: cancelled}}], URL, "--until", "ready")
        self.assertEqual(
            (code, lines[-1]), (pr_wait.ACTION, f"action: {URL}: checks failed: test: its window fixes them")
        )

    def test_another_workflows_newer_run_supersedes_nothing(self) -> None:
        checks = [check("test", 7, "CANCELLED"), check("docs", 9, "SUCCESS", workflow="Docs")]
        code, lines, _ = wait([{"prs": {102: pr()}, "checks": {102: checks}}], URL, "--until", "ready")
        self.assertEqual(
            (code, lines[-1]), (pr_wait.ACTION, f"action: {URL}: checks failed: test: its window fixes them")
        )

    def test_an_older_runs_failure_beside_a_newer_run_is_not_judged(self) -> None:
        rounds: list[dict[str, Any]] = [
            {"prs": {102: pr()}, "checks": {102: [check("test", 7, "FAILURE"), check("test", 8, "")]}},
            {"prs": {102: pr()}, "checks": {102: [check("test", 7, "FAILURE"), check("test", 8, "SUCCESS")]}},
        ]
        code, lines, _ = wait(rounds, URL, "--until", "ready")
        self.assertEqual(code, pr_wait.DONE)
        self.assertEqual(lines[0], f"{URL}: checks running")

    def test_a_failure_of_the_newest_run_needs_action(self) -> None:
        checks = [check("test", 7, "SUCCESS"), check("test", 8, "FAILURE")]
        code, lines, _ = wait([{"prs": {102: pr()}, "checks": {102: checks}}], URL, "--until", "ready")
        self.assertEqual(code, pr_wait.ACTION)
        self.assertIn("checks failed: test", lines[-1])

    def test_a_check_without_a_run_is_judged_as_before(self) -> None:
        checks = [
            {"name": "app", "conclusion": "CANCELLED", "workflowName": "CI"},
            check("test", 8, "SUCCESS"),
        ]
        code, lines, _ = wait([{"prs": {102: pr()}, "checks": {102: checks}}], URL, "--until", "ready")
        self.assertEqual(code, pr_wait.ACTION)
        self.assertIn("checks failed: app", lines[-1])

    def test_unknown_mergeable_waits(self) -> None:
        passed = [{"name": "test", "conclusion": "SUCCESS"}]
        rounds: list[dict[str, Any]] = [
            {"prs": {102: pr(mergeable="UNKNOWN")}, "checks": {102: passed}},
            {"prs": {102: pr(state="MERGED")}},
        ]
        code, lines, _ = wait(rounds, URL, "--until", "ready")
        self.assertEqual(code, pr_wait.DONE)
        self.assertIn("not said it is mergeable yet (UNKNOWN)", lines[0])

    def test_ready_reads_no_runs(self) -> None:
        github = FakeGitHub([{"prs": {102: pr()}, "checks": {102: []}}])
        with contextlib.redirect_stdout(io.StringIO()):
            pr_wait.main([URL, "--until", "ready"], runner=github, clock=FakeClock(github).clock())
        self.assertFalse(any(call[:2] == ["run", "list"] for call in github.calls))


class LimitsTest(unittest.TestCase):
    def test_time_limit_names_what_it_still_waits_on(self) -> None:
        code, lines, clock = wait([{"prs": {102: pr(auto=True)}}], URL, "--for", "120", "--every", "60")
        self.assertEqual(code, pr_wait.TIME_LIMIT)
        self.assertEqual(lines[-1], f"time limit: 120s passed; still waiting on {URL}")
        self.assertEqual(sum(clock.slept), 120.0)

    def test_an_unreadable_pr_is_a_warning_and_read_again(self) -> None:
        rounds: list[dict[str, Any]] = [
            {"prs": {102: pr()}, "fail": [102]},
            {"prs": {102: pr(state="MERGED")}},
        ]
        code, lines, _ = wait(rounds, URL)
        self.assertEqual(code, pr_wait.DONE)
        self.assertEqual(lines[0], f"{URL}: warn: cannot read it: gh pr view failed: HTTP 502")

    def test_usage_errors(self) -> None:
        bad: list[list[str]] = [
            ["https://example.com/not-a-pr"],
            [URL, "--every", "5"],
            [URL, "--for", "99999"],
            [URL, "--since", "yesterday"],
        ]
        for argv in bad:
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                try:
                    code = pr_wait.main(argv, runner=FakeGitHub([]), clock=FakeClock(FakeGitHub([])).clock())
                except SystemExit as exc:  # argparse's own refusals
                    code = int(exc.code or 0)
                self.assertEqual(code, pr_wait.USAGE)

    def test_the_same_url_twice_is_one_pr(self) -> None:
        _, lines, _ = wait([{"prs": {102: pr(state="MERGED")}}], URL, URL)
        self.assertEqual(lines, [f"{URL}: merged", "done: 1 PR(s) merged"])


if __name__ == "__main__":
    unittest.main()


class CurrentEntryTest(unittest.TestCase):
    """A PR re-queued after a failed queue run, as one was: its new runs shared the failed run's branch, and
    the wait ended on the old failure. Only the current entry's runs count now."""

    def test_re_queued_after_a_failure_waits_for_the_new_run_and_its_merge(self) -> None:
        failed = group_run(102, -30, conclusion="failure")
        requeued = (START + timedelta(minutes=5)).isoformat()
        new = {**failed, "createdAt": (START + timedelta(minutes=6)).isoformat(), "url": OTHER_RUN_URL}
        new["conclusion"] = "success"
        rounds: list[dict[str, Any]] = [
            {"prs": {102: pr()}, "runs": [failed]},  # the failed entry, before the re-queue
            {"prs": {102: pr()}, "runs": [failed], "entries": {102: entry(requeued, queued=True)}},
            {
                "prs": {102: pr()},
                "runs": [failed, {**new, "status": "in_progress", "conclusion": ""}],
                "entries": {102: entry(requeued, queued=True)},
            },
            {
                "prs": {102: pr()},
                "runs": [failed, new],
                "entries": {102: entry(requeued)},
            },  # passed, not merged
            {"prs": {102: pr(state="MERGED")}},
        ]
        code, lines, _ = wait(rounds, URL, "--for", "600")
        self.assertEqual(code, pr_wait.DONE, lines)
        self.assertEqual(
            lines,
            [
                f"{URL}: open; no merge-queue run seen yet",
                f"{URL}: in the merge queue",
                f"{URL}: in the merge queue ({OTHER_RUN_URL})",
                f"{URL}: open; no merge-queue run seen yet",
                f"{URL}: merged",
                "done: 1 PR(s) merged",
            ],
        )

    def test_the_failure_of_the_current_entry_ends_it_even_from_before_the_wait(self) -> None:
        """With the enqueue known, a group after it is the entry's own, whenever the wait started."""
        requeued = (START - timedelta(minutes=10)).isoformat()
        failed = group_run(102, -5, conclusion="failure")
        code, lines, _ = wait(
            [{"prs": {102: pr()}, "runs": [failed], "entries": {102: entry(requeued)}}], URL
        )
        self.assertEqual(code, pr_wait.ACTION, lines)
        self.assertIn(f"its merge-queue run failed ({RUN_URL})", lines[0])


class TakesTest(unittest.TestCase):
    def test_a_wait_it_would_run(self) -> None:
        for argv in ([URL], [URL, OTHER, "--until", "ready"], [URL, "--since", "2026-01-05T09:00:00+00:00"]):
            with self.subTest(argv=argv):
                self.assertTrue(pr_wait.takes(argv))

    def test_anything_it_would_refuse_saying_nothing(self) -> None:
        refused: tuple[list[str], ...] = (
            [],
            ["not-a-pr"],
            [URL, "--until", "never"],
            [URL, "--every", "5"],
            [URL, "--since", "x"],
        )
        for argv in refused:
            with self.subTest(argv=argv):
                said = io.StringIO()
                with contextlib.redirect_stderr(said):
                    self.assertFalse(pr_wait.takes(argv))
                self.assertEqual(said.getvalue(), "")


class InfraTest(unittest.TestCase):
    """A failed check, or merge-queue run, whose jobs no runner picked up (lib/ci_infra.py): named as
    infrastructure, with what covers it, and the old line for anything else."""

    @staticmethod
    def ready(
        checks: list[dict[str, Any]], api: dict[str, Any], *more: dict[str, Any]
    ) -> tuple[int, list[str]]:
        rounds = [{"prs": {102: pr()}, "checks": {102: checks}, "api": api}, *more]
        code, lines, _ = wait(rounds, URL, "--until", "ready")
        return code, lines

    def test_a_check_no_runner_picked_up_is_infrastructure_and_a_re_run_covers_it(self) -> None:
        api = run_api(7, [job("lint", "success"), job("clean-mac", "cancelled", started=False)])
        code, lines = self.ready([check("lint", 7, "SUCCESS"), check("clean-mac", 7, "CANCELLED")], api)
        self.assertEqual(code, pr_wait.ACTION)
        self.assertTrue(
            lines[-1].startswith(f"action: {URL}: checks failed: clean-mac: infrastructure"), lines
        )
        self.assertIn("no runner picked up clean-mac", lines[-1])
        self.assertIn("nothing to fix in the branch", lines[-1])
        self.assertIn("`gh run rerun 7 --failed --repo acme/exporter`", lines[-1])
        self.assertNotIn("its window fixes them", lines[-1])

    def test_a_gather_job_failing_for_its_unstarted_shards_is_infrastructure_too(self) -> None:
        jobs = [job("smoke (1 of 3)", "cancelled", started=False), job("smoke", "failure")]
        code, lines = self.ready(
            [check("smoke (1 of 3)", 7, "CANCELLED"), check("smoke", 7, "FAILURE")], run_api(7, jobs)
        )
        self.assertEqual(code, pr_wait.ACTION)
        self.assertIn("checks failed: smoke (1 of 3), smoke: infrastructure", lines[-1])

    def test_one_infrastructure_line_per_run_with_a_re_run_each(self) -> None:
        api = {
            **run_api(7, [job("clean-mac", "cancelled", started=False)]),
            **run_api(9, [job("app", "cancelled", started=False)]),
        }
        checks = [check("clean-mac", 7, "CANCELLED", "install"), check("app", 9, "CANCELLED", "CI")]
        _, lines = self.ready(checks, api)
        self.assertIn("`gh run rerun 7 --failed --repo acme/exporter`; `gh run rerun 9", lines[-1])

    def test_a_job_that_ran_and_failed_is_the_windows(self) -> None:
        jobs = [job("clean-mac", "cancelled", started=False), job("test", "failure")]
        _, lines = self.ready(
            [check("clean-mac", 7, "CANCELLED"), check("test", 7, "FAILURE")], run_api(7, jobs)
        )
        self.assertEqual(lines[-1], f"action: {URL}: checks failed: clean-mac, test: its window fixes them")

    def test_a_run_that_cannot_be_read_or_a_check_without_a_run_keeps_the_old_line(self) -> None:
        for checks, api in (
            ([check("clean-mac", 7, "CANCELLED")], {}),  # gh api fails
            (
                [check("clean-mac", 7, "CANCELLED"), {"name": "deploy", "conclusion": "FAILURE"}],
                run_api(7, []),
            ),
        ):
            with self.subTest(api=bool(api)):
                _, lines = self.ready(checks, api)
                self.assertTrue(lines[-1].endswith("its window fixes them"), lines)

    def test_a_cancelled_run_is_no_infrastructure(self) -> None:
        api = run_api(7, [job("clean-mac", "cancelled", started=False)], conclusion="cancelled")
        _, lines = self.ready([check("clean-mac", 7, "CANCELLED")], api)
        self.assertTrue(lines[-1].endswith("its window fixes them"), lines)

    def test_a_run_still_going_is_waited_for_then_re_run(self) -> None:
        """A re-run waits for the run's end (the guard refuses an unfinished one); a job that then runs and
        fails makes it the window's after all."""
        unstarted = job("clean-mac", "cancelled", started=False)
        going = run_api(7, [unstarted, job("test", None)], conclusion=None)
        ended = run_api(7, [unstarted, job("test", "success")])
        checks = [check("clean-mac", 7, "CANCELLED"), check("test", 7, "")]
        done = [check("clean-mac", 7, "CANCELLED"), check("test", 7, "SUCCESS")]
        code, lines = self.ready(checks, going, {"prs": {102: pr()}, "checks": {102: done}, "api": ended})
        self.assertEqual(code, pr_wait.ACTION)
        self.assertIn("no runner picked them up (infrastructure); waiting for run 7 to end", lines[0])
        self.assertIn("`gh run rerun 7 --failed --repo acme/exporter`", lines[-1])
        failed = run_api(7, [unstarted, job("test", "failure")])
        code, lines = self.ready(
            checks,
            going,
            {"prs": {102: pr()}, "checks": {102: [*done[:1], check("test", 7, "FAILURE")]}, "api": failed},
        )
        self.assertEqual(lines[-1], f"action: {URL}: checks failed: clean-mac, test: its window fixes them")

    LOST = job("app (macOS)", "cancelled", started=False)
    AGAIN = job("app (macOS), again", "success")

    def second_try(self, *more: tuple[str, str]) -> tuple[int, str]:
        """The wait's end for run 7, whose app (macOS) got no runner and passed on its second try, with <more>
        jobs (name, conclusion)."""
        listed = [("app (macOS)", "cancelled"), ("app (macOS), again", "success"), ("app", "success"), *more]
        jobs = [self.LOST, self.AGAIN, job("app", "success"), *(job(*m) for m in more)]
        code, lines = self.ready([check(n, 7, c.upper()) for n, c in listed], run_api(7, jobs))
        return code, "\n".join(lines)

    def test_a_job_whose_second_try_passed_counts_as_passed(self) -> None:
        code, lines = self.second_try()
        self.assertEqual(code, pr_wait.DONE, lines)
        self.assertIn(f"{URL}: ready: mergeable, every check passed (app (macOS) on a second try)", lines)

    def test_a_real_failure_beside_a_passed_second_try_is_still_the_windows(self) -> None:
        code, lines = self.second_try(("test", "failure"))
        self.assertEqual(code, pr_wait.ACTION)
        self.assertTrue(lines.endswith(f"action: {URL}: checks failed: test: its window fixes them"), lines)

    def test_a_job_that_ran_and_failed_is_not_made_up_for_by_a_second_try(self) -> None:
        jobs = [job("app (macOS)", "failure"), self.AGAIN]
        checks = [check("app (macOS)", 7, "FAILURE"), check("app (macOS), again", 7, "SUCCESS")]
        code, lines = self.ready(checks, run_api(7, jobs))
        self.assertEqual(code, pr_wait.ACTION)
        self.assertTrue(lines[-1].endswith("checks failed: app (macOS): its window fixes them"), lines)

    def test_a_second_try_that_failed_is_the_windows(self) -> None:
        jobs = [self.LOST, job("app (macOS), again", "failure")]
        checks = [check("app (macOS)", 7, "CANCELLED"), check("app (macOS), again", 7, "FAILURE")]
        code, lines = self.ready(checks, run_api(7, jobs))
        self.assertEqual(code, pr_wait.ACTION)
        self.assertTrue(lines[-1].endswith("its window fixes them"), lines)

    def test_another_runs_lost_job_beside_a_passed_second_try_is_still_re_run(self) -> None:
        api = {
            **run_api(7, [self.LOST, self.AGAIN]),
            **run_api(9, [job("clean-mac", "cancelled", started=False)]),
        }
        checks = [
            check("app (macOS)", 7, "CANCELLED", "CI"),
            check("app (macOS), again", 7, "SUCCESS", "CI"),
            check("clean-mac", 9, "CANCELLED", "Install"),
        ]
        code, lines = self.ready(checks, api)
        self.assertEqual(code, pr_wait.ACTION)
        self.assertIn("checks failed: clean-mac: infrastructure", lines[-1])
        self.assertIn("`gh run rerun 9 --failed --repo acme/exporter`", lines[-1])
        self.assertNotIn("rerun 7", lines[-1])

    def test_a_run_that_goes_on_after_its_second_try_passed_is_waited_for(self) -> None:
        checks = [check("app (macOS)", 7, "CANCELLED"), check("app (macOS), again", 7, "SUCCESS")]
        going = run_api(7, [self.LOST, self.AGAIN, job("app", None)], conclusion=None)
        ended = run_api(7, [self.LOST, self.AGAIN, job("app", "success")])
        code, lines = self.ready(checks, going, {"prs": {102: pr()}, "checks": {102: checks}, "api": ended})
        self.assertEqual(code, pr_wait.DONE, lines)
        self.assertIn("checks running", lines[0])

    def test_a_merge_queue_run_whose_second_try_passed_is_waited_on_while_queued(self) -> None:
        """It merges the PR some seconds after it ended; a PR that left the queue instead goes again."""
        path = "repos/acme/exporter/actions/runs/1/jobs?filter=latest&per_page=100"
        added = (START + timedelta(seconds=30)).isoformat()
        going = {"prs": {102: pr()}, "runs": [group_run(102, 1, status="in_progress")]}
        ended = {
            "prs": {102: pr()},
            "runs": [group_run(102, 1, conclusion="failure")],
            "api": {path: {"jobs": [self.LOST, self.AGAIN]}},
        }
        queued = {"entries": {102: entry(added, queued=True)}}
        code, lines, _ = wait([going | queued, ended | queued, {"prs": {102: pr(state="MERGED")}}], URL)
        self.assertEqual(code, pr_wait.DONE, lines)
        code, lines, _ = wait([going | queued, ended | {"entries": {102: entry(added)}}], URL)
        self.assertEqual(code, pr_wait.ACTION)
        self.assertIn("no runner picked up app (macOS) at first, though the second try passed", lines[-1])
        self.assertIn("propose the same merge again", lines[-1])

    def test_a_merge_queue_run_no_runner_picked_up_is_proposed_again_never_re_run(self) -> None:
        api = {
            "repos/acme/exporter/actions/runs/1/jobs?filter=latest&per_page=100": {
                "jobs": [job("smoke (2 of 3)", "cancelled", started=False)]
            }
        }
        rounds: list[dict[str, Any]] = [
            {"prs": {102: pr()}, "runs": [group_run(102, 1, status="in_progress")]},
            {"prs": {102: pr()}, "runs": [group_run(102, 1, conclusion="failure")], "api": api},
        ]
        code, lines, _ = wait(rounds, URL)
        self.assertEqual(code, pr_wait.ACTION)
        self.assertIn("its merge-queue run failed for infrastructure, not the change", lines[-1])
        self.assertIn("no runner picked up smoke (2 of 3)", lines[-1])
        self.assertIn("propose the same merge again", lines[-1])
        self.assertNotIn("rerun", lines[-1])
