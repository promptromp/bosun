"""Unit tests for the standing class ci-infra-retry (docs/design/approvals.md section 7): what a run's jobs
make of its failure (lib/ci_infra.py); the guard re-queueing the merge I approved after an infrastructure
drop, or a conflict taken in since, but never after a real failure, past its re-queues or its hours; and `gh
run rerun --failed` of my PR's run that no runner picked up, read from GitHub at the call. Fictional data:
acme's invoice exporter."""

from __future__ import annotations

import json
import re
import sys
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import approvals
import ci_infra
import guard
import ledger
import queue_watch
from test_approvals import PR, run
from test_pre_approvals import MERGE, OTHER_URL, PreApprovalTestCase


ROOT = Path(__file__).resolve().parents[2]
CLASSES = "pr-review-traffic pr-housekeeping ci-infra-retry"
RUN_ID = "8801"
RERUN = f"gh run rerun {RUN_ID} --failed --repo acme/exporter"
HEAD = "c0ffee1"
NOT_ACQUIRED = ci_infra.Job("smoke (macos)", "cancelled", 0, 0)
AGAIN = ci_infra.Job("smoke (macos), again", "success", 11, 6)  # its second try, in the same run


def jobs(*failed: ci_infra.Job) -> list[ci_infra.Job]:
    return [ci_infra.Job("lint", "success", 11, 6), *failed]


def facts(**changes: Any) -> ci_infra.RunFacts:
    """A pull_request run of PR 102 at its head, finished an hour ago, that no runner picked up."""
    base: dict[str, Any] = {
        "repo": "acme/exporter",
        "run_id": RUN_ID,
        "event": "pull_request",
        "status": "completed",
        "created_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat(timespec="seconds"),
        "head_sha": HEAD,
        "pr_number": 102,
        "pr_state": "open",
        "pr_head": HEAD,
        "verdict": ci_infra.classify("failure", jobs(NOT_ACQUIRED)),
    }
    return ci_infra.RunFacts(**{**base, **changes})


class ClassifyTest(unittest.TestCase):
    def test_a_job_no_runner_picked_up_is_infrastructure(self) -> None:
        verdict = ci_infra.classify("failure", jobs(NOT_ACQUIRED))
        self.assertEqual(verdict, ci_infra.Verdict(ci_infra.INFRA, "no runner picked up smoke (macos)"))
        timed_out = ci_infra.Job("e2e", "timed_out", 0, 0)
        self.assertEqual(ci_infra.classify("failure", jobs(NOT_ACQUIRED, timed_out)).kind, ci_infra.INFRA)

    def test_a_job_that_ran_and_failed_is_real(self) -> None:
        for job in [ci_infra.Job("test", "failure", 9, 5), ci_infra.Job("test", "timed_out", 9, 3)]:
            with self.subTest(job=job):
                verdict = ci_infra.classify("failure", jobs(NOT_ACQUIRED, job))
                self.assertEqual(verdict.kind, ci_infra.REAL)
                self.assertIn(f"test ran on a runner and ended {job.conclusion}", verdict.why)

    def test_a_gather_job_fails_with_the_shards_it_gathers(self) -> None:
        """The required `smoke` check runs and fails because its shards never got a runner (seen on a merge
        group); a shard that ran and failed is still real."""
        gather = ci_infra.Job("smoke", "failure", 7, 3)
        shards = [
            ci_infra.Job("smoke (1 of 3)", "cancelled", 0, 0),
            ci_infra.Job("smoke (2 of 3)", "cancelled", 0, 0),
        ]
        verdict = ci_infra.classify("failure", jobs(*shards, gather))
        self.assertEqual(verdict.kind, ci_infra.INFRA)
        self.assertEqual(verdict.why, "no runner picked up smoke (1 of 3), smoke (2 of 3)")
        ran = ci_infra.Job("smoke (3 of 3)", "failure", 8, 9)
        self.assertEqual(ci_infra.classify("failure", jobs(*shards, ran, gather)).kind, ci_infra.REAL)
        other = ci_infra.Job("lint", "failure", 7, 3)  # not a gather of these shards
        self.assertEqual(ci_infra.classify("failure", jobs(*shards, other)).kind, ci_infra.REAL)
        self.assertEqual(ci_infra.classify("failure", jobs(gather)).kind, ci_infra.REAL)

    def test_a_job_no_runner_picked_up_whose_second_try_passed_is_no_failure(self) -> None:
        found = jobs(NOT_ACQUIRED, AGAIN)
        self.assertEqual(ci_infra.made_up_for(found), ("smoke (macos)",))
        verdict = ci_infra.classify("failure", found)
        self.assertEqual(verdict.kind, ci_infra.RETRIED)
        self.assertIn("no runner picked up smoke (macos) at first, though the second try passed", verdict.why)

    def test_only_a_second_try_that_passed_makes_up_for_it(self) -> None:
        for again, kind in (
            (replace(AGAIN, conclusion="skipped", runner_id=0, steps=0), ci_infra.INFRA),
            (replace(AGAIN, conclusion="cancelled", runner_id=0, steps=0), ci_infra.INFRA),  # lost too
            (replace(AGAIN, conclusion="failure"), ci_infra.REAL),
            (replace(AGAIN, name="app (macOS), again"), ci_infra.INFRA),  # another job's
        ):
            with self.subTest(again=again):
                self.assertEqual(ci_infra.classify("failure", jobs(NOT_ACQUIRED, again)).kind, kind)

    def test_a_real_failure_stays_one_beside_or_despite_a_second_try(self) -> None:
        ran = ci_infra.Job("smoke (macos)", "failure", 7, 5)
        hung = ci_infra.Job("smoke (macos)", "timed_out", 7, 5)
        for failed in (
            [ran, AGAIN],
            [hung, AGAIN],
            [NOT_ACQUIRED, AGAIN, ci_infra.Job("test", "failure", 9, 5)],
            [NOT_ACQUIRED, AGAIN, ci_infra.Job("smoke", "failure", 9, 5)],  # the gather, with no lost shard
        ):
            with self.subTest(failed=failed):
                self.assertEqual(ci_infra.classify("failure", jobs(*failed)).kind, ci_infra.REAL)

    def test_a_shard_made_up_for_leaves_the_lost_one(self) -> None:
        first, second = (ci_infra.Job(f"smoke ({n} of 2)", "cancelled", 0, 0) for n in (1, 2))
        again = [replace(first, name=f"{first.name}, again"), replace(AGAIN, name=f"{second.name}, again")]
        verdict = ci_infra.classify(
            "failure", jobs(first, second, *again, ci_infra.Job("smoke", "failure", 9, 5))
        )
        self.assertEqual(verdict.kind, ci_infra.INFRA)
        self.assertNotIn("2 of 2", verdict.why)

    def test_the_second_tries_in_ci_yml_carry_the_name_it_reads(self) -> None:
        """Every `<job>-again` of ci.yml is named as its first try, with ci_infra.SECOND_TRY after it."""
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        names = re.findall(r"^    name: (.+)$", ci, re.MULTILINE)
        shapes = [re.sub(r"\$\{\{.*?\}\}", "N", name) for name in names]  # a shard's number and total
        again = [shape for shape in shapes if shape.endswith(ci_infra.SECOND_TRY)]
        self.assertEqual(len(again), len(re.findall(r"^  [a-z-]+-again:$", ci, re.MULTILINE)))
        self.assertEqual(len(again), 3)
        for shape in again:
            self.assertIn(shape.removesuffix(ci_infra.SECOND_TRY), shapes)

    def test_what_it_cannot_tell_is_unknown(self) -> None:
        for conclusion, found in [
            ("cancelled", jobs(NOT_ACQUIRED)),  # a person, or a newer push
            ("failure", []),  # a workflow that started no job
            ("failure", jobs()),  # no job failed
            (
                "failure",
                jobs(ci_infra.Job("build", "failure", 0, 0)),
            ),  # failed with no runner: a broken workflow
        ]:
            with self.subTest(conclusion=conclusion, jobs=found):
                self.assertEqual(ci_infra.classify(conclusion, found).kind, ci_infra.UNKNOWN)

    def test_jobs_of_reads_githubs_answer(self) -> None:
        data = {
            "jobs": [{"name": "smoke", "conclusion": "cancelled", "runner_id": None, "steps": []}, "junk"]
        }
        self.assertEqual(ci_infra.jobs_of(data), [ci_infra.Job("smoke", "cancelled", 0, 0)])
        self.assertEqual(ci_infra.jobs_of({"message": "Not Found"}), [])
        self.assertEqual(ci_infra.jobs_of([]), [])


class RerunTargetTest(unittest.TestCase):
    def test_only_the_plain_form_with_its_repository(self) -> None:
        for command in [
            RERUN,
            f"gh run rerun {RUN_ID} --repo acme/exporter --failed",
            f"gh run rerun {RUN_ID} --failed --repo=acme/exporter",
            f"gh run rerun {RUN_ID} --failed -R acme/exporter",
        ]:
            with self.subTest(command=command):
                self.assertEqual(approvals.rerun_target(command.split()), ("acme/exporter", RUN_ID))
        for command in [
            f"gh run rerun {RUN_ID} --repo acme/exporter",  # every job, not the failed ones
            f"gh run rerun {RUN_ID} --failed",  # which repository the guard reads must be said
            f"gh run rerun {RUN_ID} --failed --repo acme/exporter --debug",
            f"gh run rerun {RUN_ID} --repo acme/exporter --failed extra",
            f"gh run rerun {RUN_ID} --failed --repo acme/exporter --repo acme/other",
            "gh run rerun --failed --repo acme/exporter",
            f"gh run rerun {RUN_ID} --failed --repo acme",
            f"gh run view {RUN_ID} --repo acme/exporter",
        ]:
            with self.subTest(command=command):
                self.assertIsNone(approvals.rerun_target(command.split()))


class InfraTestCase(PreApprovalTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.env["BOSUN_STANDING_CLASSES"] = CLASSES

    def merged_on_my_yes(self) -> None:
        """A merge I approved ahead of time, for one run, ran: the grant is used up, so that only the class
        can cover what follows."""
        self.grant("--runs", "1")
        self.ready()
        run("propose", PR, "--run", MERGE)
        call = self.merge_call()
        self.assertTrue(self.allowed(call))
        self.settle(call)

    def left_queue(self, cause: str, command: str = MERGE) -> None:
        """What bosun queue-watch records when the PR left the merge queue."""
        with ledger.locked_ledger(write=True) as book:
            ledger.record(
                book["items"][PR],
                approvals.QUEUE_DROPPED,
                "left the merge queue",
                cause=cause,
                command=command,
            )

    def requeued(self) -> bool:
        run("propose", PR, "--run", MERGE)
        call = self.merge_call()
        allowed = self.allowed(call)
        if allowed:
            self.settle(call)
        return allowed


class RequeueTest(InfraTestCase):
    def test_after_an_infrastructure_drop_the_merge_goes_again_with_no_new_yes(self) -> None:
        self.merged_on_my_yes()
        run("propose", PR, "--run", MERGE)
        self.assertIn("has not left the merge queue", self.denial(self.merge_call()) or "")
        self.left_queue(queue_watch.INFRA)
        self.assertIsNone(self.denial(self.merge_call()))
        self.assertTrue(self.allowed(self.merge_call()))
        entry = self.item(PR)["history"][-1]
        self.assertEqual((entry["event"], entry["note"]), (approvals.AUTO_APPROVED, approvals.CI_INFRA_RETRY))
        self.assertEqual(entry["why"], "re-queued after an infrastructure drop")
        self.assertIn(
            f"auto-approved ({approvals.CI_INFRA_RETRY}) Bash: run: {MERGE}", run("approvals", "--auto")
        )

    def test_a_real_failure_waits_for_the_windows_fix(self) -> None:
        self.merged_on_my_yes()
        self.left_queue(queue_watch.FAILED_RUN)
        run("propose", PR, "--run", MERGE)
        self.assertIn("not reported CI green since its last merge run", self.denial(self.merge_call()) or "")
        self.fixed()
        self.assertTrue(self.allowed(self.merge_call()))

    def test_taking_the_pre_approval_back_ends_it(self) -> None:
        self.merged_on_my_yes()
        run("pre-approve", PR, "--revoke")
        self.left_queue(queue_watch.INFRA)
        run("propose", PR, "--run", MERGE)
        self.assertIn("pre-approval taken back", self.denial(self.merge_call()) or "")

    def test_only_a_plain_merge_of_its_own_pr(self) -> None:
        admin = f"{MERGE} --admin"
        self.merged_on_my_yes()
        self.left_queue(queue_watch.INFRA, command=admin)
        run("propose", PR, "--run", admin)
        self.assertIn("only `gh pr merge <its URL>`", self.denial(self.merge_call(admin)) or "")

    def test_a_conflict_waits_for_the_windows_green_report_after_it(self) -> None:
        self.merged_on_my_yes()
        self.left_queue(queue_watch.CONFLICT)
        run("propose", PR, "--run", MERGE)
        self.assertIn("not reported CI green since its last merge run", self.denial(self.merge_call()) or "")
        self.fixed()
        self.assertTrue(self.allowed(self.merge_call()))

    def test_only_the_merge_its_drop_recorded(self) -> None:
        self.merged_on_my_yes()
        self.left_queue(queue_watch.INFRA, command=f"{MERGE} --auto")
        run("propose", PR, "--run", MERGE)
        self.assertIn("not the merge its drop recorded", self.denial(self.merge_call()) or "")

    def test_its_re_queues_and_hours_are_bounded(self) -> None:
        self.merged_on_my_yes()
        for _ in range(2):
            self.left_queue(queue_watch.INFRA)
            self.assertTrue(self.requeued())
        self.left_queue(queue_watch.INFRA)
        run("propose", PR, "--run", MERGE)
        self.assertIn("2 re-queues under ci-infra-retry since your yes", self.denial(self.merge_call()) or "")
        self.assertTrue(self.allowed(self.merge_call(), BOSUN_STANDING_INFRA_RETRIES="3"))
        self.left_queue(queue_watch.INFRA)
        run("propose", PR, "--run", MERGE)
        later = datetime.now(UTC) + timedelta(hours=25)
        with mock.patch.object(approvals, "clock", return_value=later):
            reason = self.denial(self.merge_call(), BOSUN_STANDING_INFRA_RETRIES="9") or ""
        self.assertIn("more than 24 hours ago", reason)

    def test_never_without_a_merge_on_my_yes_or_with_the_class_off(self) -> None:
        self.ready()
        self.left_queue(queue_watch.INFRA)
        run("propose", PR, "--run", MERGE)
        self.assertIn("no merge that ran on your yes", self.denial(self.merge_call()) or "")
        self.merged_on_my_yes()
        self.left_queue(queue_watch.INFRA)
        run("propose", PR, "--run", MERGE)
        self.assertFalse(self.allowed(self.merge_call(), BOSUN_STANDING_CLASSES="pr-housekeeping"))

    def test_a_pre_approval_needs_no_green_report_after_an_infrastructure_drop(self) -> None:
        self.grant()
        self.ready()
        run("propose", PR, "--run", MERGE)
        call = self.merge_call()
        self.assertTrue(self.allowed(call, BOSUN_STANDING_CLASSES=""))
        self.settle(call)
        self.left_queue(queue_watch.INFRA)
        run("propose", PR, "--run", MERGE)
        self.assertTrue(self.allowed(self.merge_call(), BOSUN_STANDING_CLASSES=""))
        self.assertEqual(self.item(PR)["history"][-1]["note"], approvals.PRE_APPROVAL)


class RerunTest(InfraTestCase):
    def rerun(
        self, command: str = RERUN, read: ci_infra.RunFacts | Exception | None = None, **env: str
    ) -> str:
        """The denial of <command>, with GitHub answering <read> (a run of my PR that no runner picked up);
        "" when the guard lets it through, which it records."""
        answer = facts() if read is None else read
        reader = (
            mock.Mock(side_effect=answer) if isinstance(answer, Exception) else mock.Mock(return_value=answer)
        )
        with mock.patch.object(guard, "READ_RUN", reader):
            call = self.merge_call(command)
            denial = self.denial(call, **env)
            if denial is None:
                self.assertTrue(self.allowed(call, **env))
        return denial or ""

    def test_a_run_no_runner_picked_up_goes_again_and_is_recorded(self) -> None:
        self.assertEqual(self.rerun(), "")
        entry = self.item(PR)["history"][-1]
        self.assertEqual((entry["event"], entry["note"]), (approvals.AUTO_APPROVED, approvals.CI_INFRA_RETRY))
        self.assertEqual(
            (entry["action"], entry["why"]), (f"run: {RERUN}", "no runner picked up smoke (macos)")
        )

    def test_what_it_never_re_runs(self) -> None:
        real = ci_infra.classify("failure", jobs(ci_infra.Job("test", "failure", 9, 5)))
        cases: list[tuple[ci_infra.RunFacts | Exception, str]] = [
            (facts(verdict=real), "did not fail for infrastructure"),
            (facts(pr_head="beef002"), "not a run of the open PR's current head"),
            (facts(pr_state="closed"), "not a run of the open PR's current head"),
            (facts(event="merge_group", pr_number=0), "not a run of an open PR of mine"),
            (facts(pr_number=999), "not a run of an open PR of mine"),
            (facts(status="in_progress"), "has not finished"),
            (facts(created_at="2026-01-01T00:00:00Z"), "more than 24 hours ago"),
            (queue_watch.QueueWatchError("gh api failed: HTTP 502"), f"could not read run {RUN_ID}"),
        ]
        for read, said in cases:
            with self.subTest(said=said):
                self.assertIn(said, self.rerun(read=read))
        self.assertIn(
            "only `gh run rerun <run id> --failed --repo", self.rerun(f"gh run rerun {RUN_ID} --failed")
        )
        self.assertNotEqual(self.rerun(BOSUN_STANDING_CLASSES="pr-housekeeping"), "")  # the class off

    def test_a_run_whose_second_try_passed_has_nothing_to_run_again(self) -> None:
        moment = datetime(2026, 1, 5, 10, 30, tzinfo=UTC)
        ci = facts(verdict=ci_infra.classify("failure", jobs(NOT_ACQUIRED, AGAIN)))
        problem = approvals.run_problem(ci, approvals.Standing(infra_hours=24), moment)
        self.assertIn("nothing to run again", str(problem))
        self.assertNotIn("goes to you", str(problem))

    def test_its_re_runs_per_pr_are_bounded(self) -> None:
        self.assertEqual(self.rerun(), "")
        self.assertEqual(self.rerun(), "")
        self.assertIn(f"{PR} has had 2 re-runs under ci-infra-retry in 24 hours", self.rerun())
        later = datetime.now(UTC) + timedelta(hours=25)
        with mock.patch.object(approvals, "clock", return_value=later):
            self.assertEqual(self.rerun(read=facts(created_at=later.isoformat())), "")

    def test_the_guard_reads_only_a_rerun_with_the_class_on(self) -> None:
        reader = mock.Mock(return_value=facts())
        with mock.patch.object(guard, "READ_RUN", reader):
            self.denial(self.merge_call(f"gh pr merge {OTHER_URL} --squash"))
            self.denial(self.merge_call(RERUN), BOSUN_STANDING_CLASSES="pr-housekeeping")
            reader.assert_not_called()
            self.denial(self.merge_call(RERUN))
            reader.assert_called_once_with("acme/exporter", RUN_ID)


class ReadRerunFactsTest(unittest.TestCase):
    def test_it_reads_the_run_its_pr_and_its_latest_attempts_jobs(self) -> None:
        answers = {
            f"repos/acme/exporter/actions/runs/{RUN_ID}": {
                "event": "pull_request",
                "status": "completed",
                "conclusion": "failure",
                "created_at": "2026-01-05T10:00:00Z",
                "head_sha": HEAD,
                "pull_requests": [{"number": 102}],
            },
            "repos/acme/exporter/pulls/102": {"state": "open", "head": {"sha": HEAD}},
            f"repos/acme/exporter/actions/runs/{RUN_ID}/jobs?filter=latest&per_page=100": {
                "jobs": [{"name": "smoke (macos)", "conclusion": "cancelled", "runner_id": 0, "steps": []}]
            },
        }
        calls: list[list[str]] = []

        def gh(args: list[str], seconds: float) -> str:
            calls.append(args)
            self.assertLessEqual(seconds, queue_watch.GUARD_SECONDS)
            return json.dumps(answers[args[1]])

        found = queue_watch.read_rerun_facts("acme/exporter", RUN_ID, gh)
        self.assertEqual(found, facts(created_at="2026-01-05T10:00:00Z"))
        self.assertEqual(len(calls), 3)


if __name__ == "__main__":
    unittest.main()
