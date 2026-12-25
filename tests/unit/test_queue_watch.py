"""Unit tests for `bosun queue-watch` (lib/queue_watch.py): a PR whose approved merge was run but that left
the merge queue (a conflict with its base, or a failed queue run) is recorded once per merge run on its
item, without a state change, and queued as a `merge-queue` event with the next step; what is no verdict
(queued, auto-merge on, UNKNOWN, a group from before the merge run), dry runs, unreadable PRs, and the
event's line in the orchestrator's summary. GitHub is a fake gh; ledger times are pinned. Fictional data:
acme's invoice exporter."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import event_model
import event_summary
import events
import ledger
import queue_watch
import update_gate


RENDER = event_summary.Render(inline_chars=600, max_lines=10)

PR = "mypr:acme/exporter#102"
PR_URL = "https://github.com/acme/exporter/pull/102"
OTHER_PR = "mypr:acme/exporter#103"
OTHER_URL = "https://github.com/acme/exporter/pull/103"
WINDOW = "exporter"
MERGE = f"gh pr merge {PR_URL} --squash --auto"
CREATED = "2026-01-05T08:00:00+00:00"
MERGE_RUN = "2026-01-05T10:00:00+00:00"
MERGE_AGAIN = "2026-01-05T12:00:00+00:00"
QUEUE = "gh-readonly-queue/main/pr-102-"
HEAD = "c0ffee0000000000000000000000000000000001"
BRANCH = "footer-fix"
RUN_URL = "https://github.com/acme/exporter/actions/runs/1"
NEW_RUN_URL = "https://github.com/acme/exporter/actions/runs/2"


def run(*argv: str) -> Any:
    args = ledger.build_parser().parse_args(list(argv))
    return args.func(args)


@contextmanager
def at(moment: str) -> Iterator[None]:
    with mock.patch.object(ledger, "now", return_value=moment):
        yield


def pr(
    mergeable: str = "MERGEABLE",
    status: str = "CLEAN",
    state: str = "OPEN",
    auto: bool = False,
    number: int = 102,
    head: str = HEAD,
) -> dict[str, Any]:
    return {
        "state": state,
        "mergeable": mergeable,
        "mergeStateStatus": status,
        "autoMergeRequest": {"mergeMethod": "SQUASH"} if auto else None,
        "baseRefName": "main",
        "number": number,
        "headRefOid": head,
        "headRefName": BRANCH,
    }


def group_run(
    created: str, conclusion: str = "success", status: str = "completed", sha: str = "a1", url: str = RUN_URL
) -> dict[str, str]:
    return {
        "headBranch": QUEUE + sha,
        "status": status,
        "conclusion": conclusion,
        "createdAt": created,
        "url": url,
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


def job(name: str, conclusion: str, runner: int = 7, steps: int = 4) -> dict[str, Any]:
    """A job as GitHub's actions/runs/<id>/jobs lists it (the fields bosun reads)."""
    return {
        "name": name,
        "conclusion": conclusion,
        "runner_id": runner,
        "steps": [{"number": n} for n in range(steps)],
    }


TEST_FAILED = {"jobs": [job("lint", "success"), job("test", "failure")]}
NO_RUNNER = {"jobs": [job("lint", "success"), job("smoke (macos)", "cancelled", runner=0, steps=0)]}


def head_runs(*created: str, branch: str = BRANCH) -> dict[str, Any]:
    """GitHub's actions/runs?head_sha=<sha> answer: a run on <branch> created at each of <created>."""
    return {"workflow_runs": [{"head_branch": branch, "created_at": at} for at in created]}


def number_of(args: list[str]) -> int:
    return int(args[1].split("/issues/", 1)[1].split("/", 1)[0])


class FakeGh:
    """gh pr view answers from <prs> by URL (a string: gh fails with it), gh run list with <runs>, gh api
    with each PR's merge-queue events from <entries> by number (none: never queued), a run's jobs from
    <jobs> by run id (none: a test failed; a string: gh fails with it), and a commit's workflow runs from
    <heads> by sha (none: no run; a string: gh fails with it)."""

    def __init__(
        self,
        prs: dict[str, dict[str, Any] | str],
        runs: list[dict[str, str]] | None = None,
        entries: dict[int, str] | None = None,
        jobs: dict[str, dict[str, Any] | str] | None = None,
        heads: dict[str, dict[str, Any] | str] | None = None,
    ) -> None:
        self.prs = prs
        self.runs = runs or []
        self.entries = entries or {}
        self.jobs = jobs or {}
        self.heads = heads or {}
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str], seconds: float) -> str:
        self.calls.append(args)
        if args[:2] == ["pr", "view"]:
            found = self.prs[args[2]]
            if isinstance(found, str):
                raise queue_watch.QueueWatchError(found)
            return json.dumps(found)
        if args[:2] == ["run", "list"]:
            return json.dumps(self.runs)
        if args[0] == "api":
            return self.api(args)
        raise AssertionError(f"unexpected gh {args}")

    def api(self, args: list[str]) -> str:
        if "/issues/" in args[1]:
            return self.entries.get(number_of(args), entry())
        if "/jobs?" in args[1]:
            found = self.jobs.get(args[1].split("/runs/", 1)[1].split("/", 1)[0], TEST_FAILED)
        elif "/actions/runs?head_sha=" in args[1]:
            found = self.heads.get(args[1].split("head_sha=", 1)[1].split("&", 1)[0], head_runs())
        else:
            raise AssertionError(f"unexpected gh {args}")
        if isinstance(found, str):
            raise queue_watch.QueueWatchError(found)
        return json.dumps(found)


class QueueWatchTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "state"
        ledger.configure(self.state, events_enabled=True, caller_window="checkin")
        self.addCleanup(ledger.configure, self.state)
        with at(CREATED):
            run("upsert", PR, "--kind", "my-pr", "--title", "footer", "--url", PR_URL)
            run("transition", PR, "approved", "--note", "approved by dana-acme")
            run("record-delegation", PR, "--window", WINDOW, "--task", "fix-my-pr")
        self.merge_run(MERGE_RUN)

    def merge_run(self, moment: str, item_id: str = PR, command: str = MERGE) -> None:
        """What the guard records once an approved merge call succeeded (ledger.settle_call)."""
        with at(moment), ledger.locked_ledger(write=True) as book:
            note = "carried out by the approved call (Bash)"
            ledger.record(book["items"][item_id], queue_watch.MERGE_RUN, note, action=f"run: {command}")

    def item(self, item_id: str = PR) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(ledger.STORE.ledger_file.read_text())["items"][item_id]
        return found

    def dropped(self) -> list[dict[str, Any]]:
        return [h for h in self.item()["history"] if h["event"] == queue_watch.DROPPED]

    def queued(self) -> list[event_model.Event]:
        return [e for e in events.read_queue(events.events_dir(self.state)) if e.type == queue_watch.EVENT]

    def watch(self, gh: FakeGh, *ids: str, **options: Any) -> list[str]:
        return queue_watch.watch(list(ids), options.pop("dry_run", False), gh, **options)

    def test_a_conflict_is_recorded_once_and_queued_with_the_next_step(self) -> None:
        state_before = self.item()["state"]
        lines = self.watch(FakeGh({PR_URL: pr("CONFLICTING", "DIRTY")}))
        self.assertIn(f"{PR} [approved] (held by {WINDOW}): left the merge queue:", lines[0])
        self.assertIn("it conflicts with main", lines[0])
        self.assertIn(f"bosun delegate --update '{PR}' to {WINDOW} to merge main", lines[0])
        self.assertIn(f"bosun ledger propose '{PR}' --run '{MERGE}'", lines[0])
        [entry] = self.dropped()
        self.assertEqual((entry["cause"], entry["merge_at"]), (queue_watch.CONFLICT, MERGE_RUN))
        self.assertEqual(entry["command"], MERGE)  # what a re-queue proposes, word for word
        self.assertNotIn("auto_merge", entry)
        self.assertEqual(self.item()["state"], state_before)
        [event] = self.queued()
        self.assertEqual((event.item, event.window, event.origin), (PR, WINDOW, "checkin"))
        self.assertIn("next: bosun delegate --update", event.detail)
        again = self.watch(FakeGh({PR_URL: pr("CONFLICTING", "DIRTY")}))
        self.assertIn("left the merge queue (recorded before)", again[0])
        self.assertEqual((len(self.dropped()), len(self.queued())), (1, 1))

    def test_a_conflict_with_auto_merge_on_needs_no_new_proposal(self) -> None:
        """A PR with auto-merge on that conflicts gets no checks, so it waits for ever: raised, and once
        its window took the base branch auto-merge queues it again."""
        lines = self.watch(FakeGh({PR_URL: pr("CONFLICTING", "DIRTY", auto=True)}))
        self.assertIn("auto-merge is on but cannot queue it until then", lines[0])
        self.assertIn(
            "auto-merge is still on, so it queues itself once its checks pass (no new proposal)", lines[0]
        )
        self.assertNotIn("bosun ledger propose", lines[0])
        self.assertEqual(self.dropped()[0]["auto_merge"], "on")

    def test_a_failed_queue_run_since_the_merge_run(self) -> None:
        runs = [group_run("2026-01-05T10:05:00Z", "failure"), group_run("2026-01-05T10:05:01Z", "success")]
        lines = self.watch(FakeGh({PR_URL: pr()}, runs))
        self.assertIn(f"its merge-queue run failed ({RUN_URL})", lines[0])
        self.assertIn(
            "to fix a real failure or re-check a flaky one; once it reports green, bosun ledger", lines[0]
        )
        self.assertEqual(self.dropped()[0]["run"], RUN_URL)

    def test_a_pr_never_handed_over_goes_by_the_task_that_produced_it(self) -> None:
        """`delegate --update` refuses a PR's id that was never handed over: the next step names the
        delegated task whose work produced it, and its window; the PR's own id only when there is none."""
        with at(CREATED):
            run("upsert", OTHER_PR, "--kind", "my-pr", "--title", "rounding", "--url", OTHER_URL)
        command = f"gh pr merge {OTHER_URL} --squash"
        self.merge_run(MERGE_RUN, OTHER_PR, command)
        gh = FakeGh({OTHER_URL: pr("CONFLICTING", "DIRTY", number=103)})
        [alone] = self.watch(gh, OTHER_PR, dry_run=True)
        self.assertIn(f"{OTHER_PR} [awaiting-review]: left the merge queue", alone)
        self.assertIn(f"bosun delegate --update '{OTHER_PR}' to its repo window", alone)
        with at(CREATED):
            task = run(
                "spawn", "--title", "rounding", "--ask", "fix it", "--via", "user: fix it"
            ).splitlines()[0]
            run("link", task, "produces", OTHER_PR)
            run("transition", task, "accepted", "--note", "go", "--evidence", "user: fix it")
            run("record-delegation", task, "--window", "rounding", "--task", "new-work")
        [line] = self.watch(gh, OTHER_PR)
        self.assertIn(
            f"{OTHER_PR} [awaiting-review] (held by rounding through {task}): left the merge queue", line
        )
        self.assertIn(f"bosun delegate --update '{task}' to rounding to merge main", line)
        self.assertIn(
            f"bosun ledger propose '{OTHER_PR}' --run '{command}'", line
        )  # the merge stays the PR's
        self.assertNotIn(f"--update '{OTHER_PR}'", line)
        [event] = self.queued()
        self.assertEqual((event.item, event.window), (OTHER_PR, "rounding"))
        with ledger.locked_ledger(write=False) as book:
            watched = queue_watch.watched(book["items"][OTHER_PR], [OTHER_PR], book["items"])
        assert watched is not None
        failed = queue_watch.next_step(
            queue_watch.Drop(watched, queue_watch.FAILED_RUN, RUN_URL, "main", False)
        )
        self.assertIn(f"read the failed run, then bosun delegate --update '{task}' to rounding", failed)

    def test_a_queue_run_no_runner_picked_up_is_an_infrastructure_drop(self) -> None:
        runs = [group_run("2026-01-05T10:05:00Z", "failure")]
        lines = self.watch(FakeGh({PR_URL: pr()}, runs, jobs={"1": NO_RUNNER}))
        self.assertIn(
            "failed for infrastructure (no runner picked up smoke (macos)), which took it out", lines[0]
        )
        propose = f"bosun ledger propose '{PR}' --run '{MERGE}'"
        self.assertIn(f"no fault of the change, so nothing to fix: {propose} for my approval", lines[0])
        self.assertNotIn("ci-infra-retry", lines[0])
        [entry] = self.dropped()
        self.assertEqual((entry["cause"], entry["run"]), (queue_watch.INFRA, RUN_URL))
        self.assertEqual(entry["why"], "no runner picked up smoke (macos)")

    def test_with_ci_infra_retry_on_the_next_step_makes_the_call(self) -> None:
        runs = [group_run("2026-01-05T10:05:00Z", "failure")]
        with mock.patch.dict(os.environ, {"BOSUN_STANDING_CLASSES": "pr-housekeeping ci-infra-retry"}):
            lines = self.watch(FakeGh({PR_URL: pr()}, runs, jobs={"1": NO_RUNNER}))
        self.assertIn(
            f"--run '{MERGE}' and make the call: the standing class ci-infra-retry covers the re-queue",
            lines[0],
        )

    def reported_green(self, moment: str = "2026-01-05T09:30:00+00:00", ci: str = "green") -> None:
        """Its window's report after its hand-over: CI <ci> with nothing open."""
        with at(moment):
            run("report", PR, "--summary", "pushed the footer fix", "--ci", ci)

    def infra_drop(self, **heads: dict[str, Any] | str) -> tuple[list[str], FakeGh]:
        runs = [group_run("2026-01-05T10:05:00Z", "failure")]
        gh = FakeGh({PR_URL: pr()}, runs, jobs={"1": NO_RUNNER}, heads=heads or None)
        return self.watch(gh), gh

    def test_an_infrastructure_drop_on_the_head_its_window_reported_green_needs_no_update(self) -> None:
        """The window's green report came after the head was pushed (its first run on the branch): the
        report is on this head, so the re-queue needs nothing of the window."""
        self.reported_green()
        lines, gh = self.infra_drop(**{HEAD: head_runs("2026-01-05T09:12:00Z", "2026-01-05T09:00:00Z")})
        self.assertIn(
            f"next: nothing to fix, and {queue_watch.STILL_GREEN}: bosun ledger propose '{PR}'", lines[0]
        )
        self.assertNotIn("delegate --update", lines[0])
        [entry] = self.dropped()
        self.assertEqual((entry["cause"], entry["green_head"]), (queue_watch.INFRA, HEAD))
        [call] = [c for c in gh.calls if "head_sha=" in c[1]]
        self.assertEqual(call, ["api", f"repos/acme/exporter/actions/runs?head_sha={HEAD}&per_page=100"])
        self.assertEqual(entry["next"], lines[0].split("\n  next: ", 1)[1])  # whole, where the event's is cut
        [event] = self.queued()
        self.assertIn(queue_watch.STILL_GREEN, event.detail)

    def test_the_green_infrastructure_line_fits_the_event_s_inline_length(self) -> None:
        """At the default BOSUN_EVENTS_INLINE_CHARS (600), with a run id, three shards and a pre-approval or
        the standing class as long as the drops that led here: the event's line is not cut (a longer one is,
        and its whole next step is on the entry: test_an_infrastructure_drop_on_the_head_...)."""
        url = "https://github.com/acme/exporter-api/pull/1234"
        merge = f"gh pr merge {url} --squash --auto"
        w = queue_watch.Watched(
            "mypr:acme/exporter-api#1234", url, "approved", "invoice-exporter",
            "2026-01-05T10:00:00+00:00", merge, False, green_at="2026-01-05T09:30:00+00:00",
        )  # fmt: skip
        why = "no runner picked up smoke (3 of 3), smoke (1 of 3), smoke (2 of 3)"
        run_url = "https://github.com/acme/exporter-api/actions/runs/49397313525"
        drop = queue_watch.Drop(w, queue_watch.INFRA, run_url, "main", False, True, why, green_head=HEAD)
        render = event_summary.Render(inline_chars=600, max_lines=10)
        for watched in (
            w,
            replace(w, pre_approved="2026-01-06T10:00:00+00:00"),
            replace(w, infra_retry=True),
        ):
            with self.subTest(watched=watched):
                one = replace(drop, watched=watched)
                detail = f"next: {queue_watch.next_step(one)}"
                event = event_model.new_event(
                    queue_watch.EVENT, item=w.item_id, summary=one.summary, detail=detail
                )
                self.assertNotIn("(cut;", event_summary.compose([event], render))

    def test_a_head_pushed_after_the_green_report_is_not_still_green(self) -> None:
        self.reported_green()
        lines, _ = self.infra_drop(**{HEAD: head_runs("2026-01-05T09:45:00Z")})
        self.assertNotIn("green_head", self.dropped()[0])
        self.assertNotIn(queue_watch.STILL_GREEN, lines[0])

    def test_runs_of_the_commit_on_another_branch_do_not_count(self) -> None:
        self.reported_green()
        self.infra_drop(**{HEAD: head_runs("2026-01-05T09:00:00Z", branch="main")})
        self.assertNotIn("green_head", self.dropped()[0])

    def test_without_a_report_since_the_hand_over_the_head_is_not_read(self) -> None:
        lines, gh = self.infra_drop()
        self.assertNotIn("green_head", self.dropped()[0])
        self.assertFalse([c for c in gh.calls if "head_sha=" in c[1]])
        self.assertIn("no fault of the change, so nothing to fix: bosun ledger propose", lines[0])

    def test_a_red_report_is_no_green_one(self) -> None:
        self.reported_green(ci="red")
        _, gh = self.infra_drop(**{HEAD: head_runs("2026-01-05T09:00:00Z")})
        self.assertNotIn("green_head", self.dropped()[0])
        self.assertFalse([c for c in gh.calls if "head_sha=" in c[1]])

    def test_an_unreadable_head_leaves_the_infrastructure_drop_as_it_was(self) -> None:
        self.reported_green()
        lines, _ = self.infra_drop(**{HEAD: "HTTP 502"})
        [entry] = self.dropped()
        self.assertEqual(entry["cause"], queue_watch.INFRA)
        self.assertNotIn("green_head", entry)
        self.assertEqual(len(lines), 1)  # no warning: the drop stands

    def test_a_real_failure_on_the_reported_head_is_no_green_one(self) -> None:
        self.reported_green()
        runs = [group_run("2026-01-05T10:05:00Z", "failure")]
        heads: dict[str, dict[str, Any] | str] = {HEAD: head_runs("2026-01-05T09:00:00Z")}
        self.watch(FakeGh({PR_URL: pr()}, runs, heads=heads))
        self.assertEqual(self.dropped()[0]["cause"], queue_watch.FAILED_RUN)
        self.assertNotIn("green_head", self.dropped()[0])

    def test_a_group_with_one_real_failure_is_no_infrastructure_drop(self) -> None:
        second = "https://github.com/acme/exporter/actions/runs/3"
        runs = [
            group_run("2026-01-05T10:05:00Z", "failure"),
            group_run("2026-01-05T10:05:01Z", "failure", url=second),
        ]
        self.watch(FakeGh({PR_URL: pr()}, runs, jobs={"1": NO_RUNNER, "3": TEST_FAILED}))
        self.assertEqual(self.dropped()[0]["cause"], queue_watch.FAILED_RUN)
        self.assertNotIn("why", self.dropped()[0])

    def test_a_queue_run_whose_second_try_passed_is_no_drop(self) -> None:
        """GitHub ends such a run `failure` though its required checks passed: the PR is about to merge."""
        again = job("smoke (macos), again", "success")
        made_up = {"jobs": [*NO_RUNNER["jobs"], again]}
        runs = [group_run("2026-01-05T10:05:00Z", "failure")]
        self.watch(FakeGh({PR_URL: pr()}, runs, jobs={"1": made_up}))
        self.assertEqual(self.dropped(), [])
        self.watch(
            FakeGh({PR_URL: pr()}, runs, jobs={"1": {"jobs": [*made_up["jobs"], *TEST_FAILED["jobs"]]}})
        )
        self.assertEqual([d["cause"] for d in self.dropped()], [queue_watch.FAILED_RUN])

    def test_a_drop_names_the_run_that_failed_not_the_one_made_up_for(self) -> None:
        second = "https://github.com/acme/exporter/actions/runs/3"
        runs = [
            group_run("2026-01-05T10:05:00Z", "failure"),
            group_run("2026-01-05T10:05:01Z", "failure", url=second),
        ]
        made_up = {"jobs": [*NO_RUNNER["jobs"], job("smoke (macos), again", "success")]}
        self.watch(FakeGh({PR_URL: pr()}, runs, jobs={"1": made_up, "3": NO_RUNNER}))
        [entry] = self.dropped()
        self.assertEqual((entry["cause"], entry["run"]), (queue_watch.INFRA, second))

    def test_unreadable_jobs_leave_a_failed_run(self) -> None:
        """A failed queue run whose jobs gh cannot read is recorded as a failed run, never lost."""
        runs = [group_run("2026-01-05T10:05:00Z", "failure")]
        self.watch(FakeGh({PR_URL: pr()}, runs, jobs={"1": "gh api failed: HTTP 502"}))
        self.assertEqual(self.dropped()[0]["cause"], queue_watch.FAILED_RUN)

    def test_a_group_from_before_the_merge_run_does_not_count(self) -> None:
        """A failure that an earlier drop already raised says nothing about the merge run after it."""
        self.merge_run(MERGE_AGAIN)
        runs = [group_run("2026-01-05T10:05:00Z", "failure")]
        self.assertEqual(self.watch(FakeGh({PR_URL: pr()}, runs), quiet=True), [])

    def test_a_merge_run_again_raises_a_second_drop(self) -> None:
        gh = FakeGh({PR_URL: pr("CONFLICTING", "DIRTY")})
        self.watch(gh)
        self.merge_run(MERGE_AGAIN)
        self.assertEqual(len(self.watch(gh, quiet=True)), 1)
        self.assertEqual([h["merge_at"] for h in self.dropped()], [MERGE_RUN, MERGE_AGAIN])

    def test_what_is_no_verdict(self) -> None:
        running = group_run("2026-01-05T10:05:00Z", status="in_progress", conclusion="")
        cases = {
            "queued: its group still runs": FakeGh({PR_URL: pr("CONFLICTING", "DIRTY")}, [running]),
            "auto-merge on: waits for checks": FakeGh({PR_URL: pr("MERGEABLE", "BLOCKED", auto=True)}),
            "auto-merge on again after a failed run": FakeGh(
                {PR_URL: pr(auto=True)}, [group_run("2026-01-05T10:05:00Z", "failure")]
            ),
            "GitHub has not computed it": FakeGh({PR_URL: pr("UNKNOWN", "UNKNOWN")}),
            "mergeable, no group yet": FakeGh({PR_URL: pr("MERGEABLE", "BLOCKED")}),
            "merged": FakeGh({PR_URL: pr(state="MERGED")}),
            "a cancelled group alone": FakeGh(
                {PR_URL: pr()}, [group_run("2026-01-05T10:05:00Z", "cancelled")]
            ),
            "the latest group passed": FakeGh(
                {PR_URL: pr()},
                [group_run("2026-01-05T10:05:00Z", "failure"), group_run("2026-01-05T10:40:00Z", sha="b2")],
            ),
        }
        for name, gh in cases.items():
            with self.subTest(name):
                self.assertEqual(self.watch(gh, quiet=True), [])
        self.assertEqual(self.dropped(), [])

    def test_runs_are_read_once_per_repository_and_only_for_an_open_pr(self) -> None:
        with at(CREATED):
            run("upsert", OTHER_PR, "--kind", "my-pr", "--title", "rounding", "--url", OTHER_URL)
        self.merge_run(MERGE_RUN, OTHER_PR, f"gh pr merge {OTHER_URL} --squash")
        gh = FakeGh({PR_URL: pr(), OTHER_URL: pr(number=103)})
        self.watch(gh)
        self.assertEqual([c[:2] for c in gh.calls].count(["run", "list"]), 1)
        listing = next(c for c in gh.calls if c[:2] == ["run", "list"])
        self.assertIn(">=2026-01-05", listing)
        self.assertIn("merge_group", listing)
        merged = FakeGh({PR_URL: pr(state="MERGED"), OTHER_URL: pr(state="MERGED", number=103)})
        self.watch(merged)
        self.assertNotIn(["run", "list"], [c[:2] for c in merged.calls])

    def test_which_items_are_watched(self) -> None:
        with at(CREATED):
            run("upsert", OTHER_PR, "--kind", "my-pr", "--title", "rounding", "--url", OTHER_URL)
        gh = FakeGh({PR_URL: pr(), OTHER_URL: "gh timed out after 20s"})
        self.watch(gh)
        self.assertEqual([c[2] for c in gh.calls if c[:2] == ["pr", "view"]], [PR_URL])  # no merge run
        self.merge_run(MERGE_RUN, OTHER_PR, f"gh pr merge {OTHER_URL} --squash")
        self.assertEqual(self.watch(gh, OTHER_PR), [f"warn: {OTHER_PR}: gh timed out after 20s"])
        with at(MERGE_AGAIN):
            run("transition", PR, "merged", "--note", "merged via the merge queue")
        later = FakeGh({PR_URL: pr(), OTHER_URL: pr(number=103)})
        self.watch(later, quiet=True)
        self.assertEqual(
            [c[2] for c in later.calls if c[:2] == ["pr", "view"]], [OTHER_URL]
        )  # merged: not watched

    def test_a_new_merge_proposal_waiting_is_said(self) -> None:
        self.watch(FakeGh({PR_URL: pr("CONFLICTING", "DIRTY")}))
        run("propose", PR, "--run", MERGE)
        lines = self.watch(FakeGh({PR_URL: pr("CONFLICTING", "DIRTY")}))
        self.assertIn(f"next: a new merge proposal on {PR} waits for my approval", lines[0])

    def test_other_carried_out_calls_are_no_merge_run(self) -> None:
        with at(CREATED):
            run("upsert", OTHER_PR, "--kind", "my-pr", "--title", "rounding", "--url", OTHER_URL)
        self.merge_run(MERGE_RUN, OTHER_PR, f"gh pr ready {OTHER_URL}")
        self.assertIsNone(queue_watch.watched(self.item(OTHER_PR), []))

    def test_dry_run_writes_nothing(self) -> None:
        before = ledger.STORE.ledger_file.read_text()
        lines = self.watch(FakeGh({PR_URL: pr("CONFLICTING", "DIRTY")}), dry_run=True)
        self.assertIn("left the merge queue", lines[0])
        self.assertEqual(ledger.STORE.ledger_file.read_text(), before)
        self.assertEqual(self.queued(), [])

    def test_nothing_found_says_so_and_leaves_the_ledger_alone(self) -> None:
        before = ledger.STORE.ledger_file.stat().st_mtime_ns
        lines = self.watch(FakeGh({PR_URL: pr()}))
        self.assertEqual(lines, ["no PR left the merge queue (1 with a merge run watched)"])
        self.assertEqual(ledger.STORE.ledger_file.stat().st_mtime_ns, before)

    def test_a_write_the_update_gate_refuses_is_left_to_the_run_again(self) -> None:
        data = json.loads(ledger.STORE.ledger_file.read_text())
        data["version"] = ledger.LEDGER_FORMAT + 1
        ledger.STORE.ledger_file.write_text(json.dumps(data))
        with self.assertRaises(update_gate.StoreNewer):
            self.watch(FakeGh({PR_URL: pr("CONFLICTING", "DIRTY")}))
        self.assertEqual(self.queued(), [])
        with (
            mock.patch.object(queue_watch, "watch", side_effect=update_gate.StoreNewer("ledger", 2, 1)),
            mock.patch.dict("os.environ", {"BOSUN_STATE_DIR": str(self.state)}),
            self.assertRaises(update_gate.StoreNewer),
        ):
            queue_watch.main([])


class GhTest(unittest.TestCase):
    def test_gh_gets_no_terminal_and_its_failure_is_one_line(self) -> None:
        done = mock.Mock(returncode=1, stdout="", stderr="hint: try this\nHTTP 404: Not Found\n")
        with (
            mock.patch("subprocess.run", return_value=done) as call,
            self.assertRaisesRegex(queue_watch.QueueWatchError, "gh pr view failed: HTTP 404"),
        ):
            queue_watch.run_gh(["pr", "view", PR_URL], 20.0)
        self.assertIs(call.call_args.kwargs["stdin"], subprocess.DEVNULL)

    def test_only_stdout_is_read(self) -> None:
        done = mock.Mock(returncode=0, stdout='{"state": "OPEN"}', stderr="hint: use gh event listen\n")
        with mock.patch("subprocess.run", return_value=done):
            self.assertEqual(queue_watch.run_gh(["pr", "view", PR_URL], 20.0), '{"state": "OPEN"}')

    def test_a_timeout_and_a_missing_gh(self) -> None:
        timeout = subprocess.TimeoutExpired("gh", 20)
        with (
            mock.patch("subprocess.run", side_effect=timeout),
            self.assertRaisesRegex(queue_watch.QueueWatchError, "more than 20s"),
        ):
            queue_watch.run_gh(["pr", "view", PR_URL], 20.0)
        with (
            mock.patch("subprocess.run", side_effect=FileNotFoundError("gh")),
            self.assertRaisesRegex(queue_watch.QueueWatchError, "cannot run gh"),
        ):
            queue_watch.run_gh(["pr", "view", PR_URL], 20.0)

    def test_what_gh_prints_is_checked(self) -> None:
        cases = {"not json": "printed no JSON", "[]": "printed no object"}
        for text, error in cases.items():
            with self.subTest(text), self.assertRaisesRegex(queue_watch.QueueWatchError, error):
                queue_watch.read_pr(PR_URL, mock.Mock(return_value=text))
        with self.assertRaisesRegex(queue_watch.QueueWatchError, "printed no list"):
            queue_watch.read_runs("acme/exporter", MERGE_RUN, lambda args, seconds: "{}")
        with self.assertRaisesRegex(queue_watch.QueueWatchError, "not a PR URL"):
            queue_watch.repository("https://github.com/acme/exporter/issues/5")

    def test_main_needs_the_state_folder(self) -> None:
        with mock.patch.dict("os.environ", {"BOSUN_STATE_DIR": ""}):
            self.assertEqual(queue_watch.main([]), 2)


class QueueEventTest(unittest.TestCase):
    def test_the_summary_line_and_what_to_do(self) -> None:
        now = datetime(2026, 1, 5, 10, 0, tzinfo=UTC)
        new = event_model.new_event(
            queue_watch.EVENT, item=PR, window=WINDOW, summary="it conflicts with main", now=now
        )
        report = event_model.new_event("report", item=PR, window=WINDOW, summary="pushed", now=now)
        text = event_summary.compose([new], RENDER)
        self.assertIn("1 new from GitHub since", text)
        self.assertIn(f"{PR} (held by {WINDOW}) left the merge queue: it conflicts with main", text)
        self.assertIn(event_summary.QUEUE_TAIL, text)
        self.assertNotIn(event_summary.QUEUE_TAIL, event_summary.compose([report], RENDER))
        review = event_model.new_event("review", item=PR, summary="COMMENTED by dana-acme", now=now)
        both = event_summary.compose([report, review, new], RENDER)
        self.assertIn("3 new from the repo sessions and GitHub since", both)  # GitHub named once


if __name__ == "__main__":
    unittest.main()


class CurrentEntryTest(QueueWatchTest):
    """Only the current queue entry's runs count. Re-queued after a failure, a PR's new runs may share the
    failed entry's branch (the base has not moved), so they are told apart by the latest enqueue."""

    FAILED = group_run("2026-01-05T10:05:00Z", "failure")
    REQUEUED = "2026-01-05T11:00:00Z"

    def test_a_passed_run_after_the_re_queue_hides_the_earlier_failure(self) -> None:
        """Between the new run passing and GitHub merging, the PR is open and out of the queue."""
        runs = [self.FAILED, group_run("2026-01-05T11:00:20Z", url=NEW_RUN_URL)]
        gh = FakeGh({PR_URL: pr()}, runs, {102: entry(self.REQUEUED)})
        self.assertEqual(self.watch(gh, quiet=True), [])
        self.assertEqual(self.dropped(), [])

    def test_in_the_queue_with_no_new_run_yet_is_no_drop(self) -> None:
        gh = FakeGh({PR_URL: pr()}, [self.FAILED], {102: entry(self.REQUEUED, queued=True)})
        self.assertEqual(self.watch(gh, quiet=True), [])
        self.assertEqual(self.dropped(), [])

    def test_the_failure_of_the_current_entry_is_the_one_named(self) -> None:
        runs = [self.FAILED, group_run("2026-01-05T11:00:20Z", "failure", url=NEW_RUN_URL)]
        self.watch(FakeGh({PR_URL: pr()}, runs, {102: entry(self.REQUEUED)}))
        self.assertEqual([d["run"] for d in self.dropped()], [NEW_RUN_URL])

    def test_the_entry_is_read_for_the_pr_by_number(self) -> None:
        gh = FakeGh({PR_URL: pr()}, [self.FAILED], {102: entry(self.REQUEUED)})
        self.watch(gh)
        call = next(c for c in gh.calls if c[0] == "api")
        self.assertEqual(call[1], "repos/acme/exporter/issues/102/events?per_page=100")
        self.assertIn("--paginate", call)


class EntryOfTest(unittest.TestCase):
    def test_what_the_events_say(self) -> None:
        self.assertEqual(queue_watch.entry_of(""), queue_watch.Entry())
        self.assertEqual(
            queue_watch.entry_of(entry("2026-01-05T11:00:00Z")),
            queue_watch.Entry("2026-01-05T11:00:00Z", False),
        )
        self.assertEqual(
            queue_watch.entry_of(entry("2026-01-05T11:00:00Z", queued=True)),
            queue_watch.Entry("2026-01-05T11:00:00Z", True),
        )
        for bad in ("[]\n", '{"event": "labeled", "created_at": "x"}\n', "1\n"):
            with (
                self.subTest(bad=bad),
                self.assertRaisesRegex(queue_watch.QueueWatchError, "not a merge-queue"),
            ):
                queue_watch.entry_of(bad)
        with self.assertRaisesRegex(queue_watch.QueueWatchError, "no JSON"):
            queue_watch.entry_of("not json\n")

    def test_the_later_of_since_and_the_enqueue(self) -> None:
        late = queue_watch.Entry("2026-01-05T11:00:00Z")
        self.assertEqual(queue_watch.entry_since("2026-01-05T10:00:00+00:00", late), "2026-01-05T11:00:00Z")
        self.assertEqual(
            queue_watch.entry_since("2026-01-05T12:00:00+00:00", late), "2026-01-05T12:00:00+00:00"
        )
        self.assertEqual(
            queue_watch.entry_since("2026-01-05T10:00:00+00:00", queue_watch.Entry()),
            "2026-01-05T10:00:00+00:00",
        )
        self.assertEqual(queue_watch.entry_since("", late), "2026-01-05T11:00:00Z")
