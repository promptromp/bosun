"""tools/ci_retry.py: the second try, in the same CI run, for a macOS job that never got a runner. The
fixtures are job listings of real merge-group runs as GitHub's API gave them (tests/fixtures/ci/), cut to
the fields that matter, with the macOS jobs under their new names (`app (macOS)`, `phone (macOS)`) and
the runners' names replaced."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import ci_retry as cr


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "ci"


def listing(name: str) -> list[dict[str, Any]]:
    jobs: list[dict[str, Any]] = json.loads((FIXTURES / f"jobs-{name}.json").read_text())["jobs"]
    return jobs


def results(**fields: str) -> cr.Results:
    base = {
        "first": "abandoned",
        "plan": "success",
        "retry": "true",
        "rest": "ok",
        "again": "success",
        "changes": "success",
        "wanted": "true",
    }
    base.update(fields)
    return cr.Results(**base)


class TestPlan(unittest.TestCase):
    def test_a_job_given_up_before_a_runner_took_it_is_tried_again(self) -> None:
        plan = cr.plan(listing("app-lost"))
        self.assertTrue(plan.app)
        self.assertFalse(plan.phone)  # skipped: nothing to build, not lost
        self.assertEqual(plan.smoke, ())
        self.assertTrue(plan.smoke_rest_ok)

    def test_a_lost_shard_is_tried_again_and_the_others_passed(self) -> None:
        plan = cr.plan(listing("shard-lost"))
        self.assertEqual((plan.smoke, plan.smoke_total, plan.smoke_rest_ok), ((3,), 3, True))
        self.assertFalse(plan.app)

    def test_a_shard_that_ran_and_failed_is_not_tried_again(self) -> None:
        plan = cr.plan(listing("shard-failed"))
        self.assertEqual(plan.smoke, ())
        self.assertFalse(plan.smoke_rest_ok)

    def test_nothing_lost_nothing_again(self) -> None:
        plan = cr.plan(listing("all-passed"))
        self.assertEqual((plan.smoke, plan.app, plan.phone, plan.smoke_rest_ok), ((), False, False, True))

    def test_a_job_cancelled_after_it_started_is_not_tried_again(self) -> None:
        jobs = listing("shard-lost")
        started = next(job for job in jobs if job["name"] == "smoke (3 of 3)")
        started.update(runner_name="GitHub Actions 1000000002", steps=[{"name": "Set up job", "number": 1}])
        plan = cr.plan(jobs)
        self.assertEqual(plan.smoke, ())
        self.assertFalse(plan.smoke_rest_ok)

    def test_a_job_with_a_runner_but_no_step_is_not_tried_again(self) -> None:
        jobs = listing("app-lost")
        next(job for job in jobs if job["name"] == "app (macOS)")["runner_name"] = "GitHub Actions 1000000003"
        self.assertFalse(cr.plan(jobs).app)

    def test_the_second_try_and_the_required_checks_are_not_first_tries(self) -> None:
        jobs = [
            {"name": "smoke (2 of 3), again", "conclusion": "cancelled", "runner_name": "", "steps": []},
            {"name": "app (macOS), again", "conclusion": "cancelled", "runner_name": "", "steps": []},
            {"name": "app", "conclusion": "cancelled", "runner_name": "", "steps": []},
        ]
        plan = cr.plan(jobs)
        self.assertEqual((plan.smoke, plan.app), ((), False))

    def test_lose_counts_named_jobs_as_never_started(self) -> None:
        plan = cr.plan(listing("all-passed"), ["smoke-2", " app", "phone", ""])
        self.assertEqual((plan.smoke, plan.app, plan.phone, plan.smoke_rest_ok), ((2,), True, True, True))

    def test_shards_that_disagree_on_the_total_try_nothing_again(self) -> None:
        jobs = [
            *listing("shard-lost"),
            {"name": "smoke (4 of 4)", "conclusion": "success", "runner_name": "x"},
        ]
        plan = cr.plan(jobs)
        self.assertEqual(plan.smoke, ())
        self.assertFalse(plan.smoke_rest_ok)

    def test_output_is_github_output_lines(self) -> None:
        self.assertEqual(
            cr.plan(listing("shard-lost")).output(),
            "smoke=[3]\nsmoke_total=3\nsmoke_rest=ok\napp=false\nphone=false\n",
        )


class TestVerdict(unittest.TestCase):
    def test_a_first_try_that_passed_passes(self) -> None:
        self.assertTrue(cr.verdict(results(first="success", plan="skipped", retry="", again="skipped"))[0])

    def test_skipped_passes_only_when_changes_said_nothing_to_run(self) -> None:
        self.assertTrue(cr.verdict(results(first="skipped", wanted="false"))[0])
        self.assertFalse(cr.verdict(results(first="skipped", wanted="true"))[0])
        self.assertFalse(cr.verdict(results(first="skipped", changes="failure", wanted=""))[0])

    def test_a_lost_first_try_passes_on_its_second(self) -> None:
        self.assertTrue(cr.verdict(results())[0])
        self.assertTrue(cr.verdict(results(retry="[1, 3]"))[0])
        self.assertTrue(cr.verdict(results(first="failure"))[0])  # a run by hand with `lose`

    def test_a_second_try_that_failed_or_never_ran_fails(self) -> None:
        self.assertFalse(cr.verdict(results(again="failure"))[0])
        self.assertFalse(cr.verdict(results(again="abandoned"))[0])
        self.assertFalse(cr.verdict(results(again="skipped"))[0])
        self.assertFalse(cr.verdict(results(again=""))[0])

    def test_nothing_to_try_again_fails(self) -> None:
        for retry in ("false", "[]", "", "not json", "[oops"):
            self.assertFalse(cr.verdict(results(first="failure", retry=retry))[0], retry)

    def test_no_plan_fails(self) -> None:
        for plan in ("failure", "skipped", "cancelled", ""):
            self.assertFalse(cr.verdict(results(plan=plan))[0], plan)

    def test_a_failed_shard_beside_a_lost_one_fails(self) -> None:
        passed, why = cr.verdict(results(retry="[2]", rest="bad"))
        self.assertFalse(passed)
        self.assertIn("failed", why)


class TestMain(unittest.TestCase):
    def run_main(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out):
            code = cr.main(list(argv))
        return code, out.getvalue()

    def test_plan_reads_the_listing_file(self) -> None:
        code, out = self.run_main("plan", "--jobs", str(FIXTURES / "jobs-app-lost.json"), "--lose", "")
        self.assertEqual(code, 0)
        self.assertIn("app=true\n", out)

    def test_verdict_exits_by_the_answer(self) -> None:
        passed = ["--first", "abandoned", "--plan", "success", "--retry", "[3]", "--rest", "ok"]
        self.assertEqual(self.run_main("verdict", *passed, "--again", "success")[0], 0)
        code, out = self.run_main("verdict", "--first", "failure", "--plan", "success", "--retry", "[]")
        self.assertEqual(code, 1)
        self.assertIn("not tried again", out)

    def test_a_listing_without_jobs_plans_nothing(self) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump({"total_count": 0}, handle)
        code, out = self.run_main("plan", "--jobs", handle.name)
        Path(handle.name).unlink()
        self.assertEqual(code, 0)
        self.assertIn("smoke=[]\n", out)


if __name__ == "__main__":
    unittest.main()
