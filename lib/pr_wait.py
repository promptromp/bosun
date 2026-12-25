#!/usr/bin/env python3
"""Wait for PRs to merge or turn ready, and stop at the first that needs action (`bosun pr-wait`).

Usage: pr_wait.py <PR URL>... [--until merged|ready] [--every <seconds>] [--for <seconds>] [--since <time>]

The orchestrator used to write its own waits: shell loops around `gh pr view` and `gh run list` with
`$(...)`, `case` and `while`. No allow rule can match such a command, so each one stopped at an Allow-once
prompt that nobody might see (on the phone it showed as answer-at-the-Mac). This one command is allowed in
the orchestrator's settings (`Bash(bosun pr-wait:*)`), and the policy says to run it in the background
instead.

Every <every> seconds (60; 30 to 600) it reads each PR still waited on and prints a line when what it sees
changes. It ends with one last line, as soon as one of these happens:

- **done** (exit 0): every PR reached --until. `merged` (the default) means merged. `ready` means open,
  mergeable and with every check passed, or already merged. A PR with no checks yet waits: GitHub lists a
  push's checks a little after it, and a wait started right after `gh pr create` once read none as every check
  passed. Only when none appeared within NO_CHECKS_GRACE of the wait's start does it count the PR as one whose
  repository runs none, and ready once mergeable.
- **action** (exit 3): a PR needs something done, and the line says what. A PR closed unmerged. A conflict
  with its base (`mergeable` CONFLICTING or `mergeStateStatus` DIRTY), which takes a PR out of the merge
  queue. A failed merge-queue run with auto-merge off (`merged`). A failed check (`ready`), of each workflow's
  newest run on the PR's head only: a second run of a workflow on the same head replaces the first (its
  concurrency group cancels it), so the older run's cancelled or failed jobs are not judged. The run is the id
  in the check's `detailsUrl`; a check that names none is judged as it is.

  A failure that is not the change's is named as such (lib/ci_infra.py). When every failed check's run failed
  only in jobs no runner picked up, read as the guard reads a run it may re-run
  (queue_watch.read_rerun_facts), the line says so, that nothing in the branch needs fixing, and gives `gh run
  rerun <id> --failed --repo <owner/repo>` for each run, which ci-infra-retry lets through
  (docs/design/approvals.md section 7). While such a run still goes (the guard refuses to re-run it), the wait
  goes on until it ends: a job of it that then runs and fails makes it the window's after all. A failed
  merge-queue run whose every failed job never got a runner is named the same way, with the merge to propose
  again (a re-queue, never a re-run). Anything else, a run that cannot be read, or a check that names no run,
  keeps the line it had.

  A failed job that passed after all is no failure: one no runner picked up whose second try in the same run
  passed (ci_infra.made_up_for; this repository's CI has them) counts as passed once its run has ended, and
  the ready line names it. Any other failure beside it is judged as it is, a job that ran and failed above
  all. A merge-queue run whose second try passed merges the PR, so only one that left the queue all the
  same is an infrastructure drop, as for queue-watch.
- **time limit** (exit 4): <for> seconds passed (7200, the most).

Whether a PR left the merge queue is lib/queue_watch.py's verdict, over the same reads. `autoMergeRequest` is
empty both while a PR waits in the queue and once it was dropped, so it reads the PR's current queue entry
from its issue events (queue_watch.read_entry): a PR in the queue now is waited on, and only the runs created
after its latest enqueue are its entry's. A re-queued PR's new runs may share the failed entry's branch, and a
run that failed before the re-queue must not end the wait. When GitHub names no enqueue, without --since, a
merge group that started before the wait (up to LOOKBACK earlier: the merge was run a turn before) counts only
if it was still running when the wait saw it, and one that started after always does. Pass the time the merge
was queued as --since to count every group from then on, a run that already failed too.

GitHub is only read, through `gh pr view`, `gh api` (the PR's issue events, and for a failed run the run,
its jobs and its PR) and `gh run list`; nothing is
recorded (`bosun queue-watch` records drops on the ledger). A PR that cannot be read is a `warn:` line, and it
is read again on the next round.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import re
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import ci_infra
import no_ci
import queue_watch


MERGED, READY = "merged", "ready"
GOALS = (MERGED, READY)
EVERY, EVERY_MIN, EVERY_MAX = 60, 30, 600
LIMIT, LIMIT_MAX = 7200, 7200
LOOKBACK = timedelta(hours=2)  # how far before the wait a merge group still running counts
DONE, USAGE, ACTION, TIME_LIMIT = 0, 2, 3, 4
CHECK_FIELDS = "statusCheckRollup"
GUARD_FIELDS = f"{CHECK_FIELDS},mergeable,commits"
PASSED = frozenset({"SUCCESS", "NEUTRAL", "SKIPPED"})
FAILED = frozenset({"FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE", "ERROR"})
RUN_ID = re.compile(r"/actions/runs/(\d+)(?:/|$)")  # a check run's workflow run, in its detailsUrl


@dataclass(frozen=True)
class Seen:
    """What one read of a PR means: a line to print when it changes, and whether the wait ends there."""

    text: str
    goal: bool = False  # it reached --until
    action: bool = False  # it needs something done


@dataclass(frozen=True)
class Checks:
    passed: bool  # every check completed and passed (no checks: not passed)
    failed: tuple[str, ...]  # the names of failed checks
    none: bool = False  # no check listed at all (yet)
    runs: tuple[int, ...] = ()  # the workflow runs of the failed checks, each once
    unrun: bool = False  # a failed check names no workflow run (a commit status, another app's check)
    retried: tuple[str, ...] = ()  # checks that failed only in a job whose second try passed


@dataclass(frozen=True)
class Infra:
    """What the jobs of a failed check's run say (lib/ci_infra.py, as the guard reads them): its verdict, and
    whether the run has ended (a re-run waits for that); and its jobs whose second try passed."""

    run: int
    verdict: ci_infra.Verdict
    finished: bool
    made_up: tuple[str, ...] = ()


@dataclass(frozen=True)
class Clock:
    now: Callable[[], datetime]
    sleep: Callable[[float], None]


def real_clock() -> Clock:
    return Clock(lambda: datetime.now(UTC), time.sleep)


# ---- what a read means -------------------------------------------------------------------------


def check_result(entry: dict[str, Any]) -> str:
    """A check run's conclusion, or a commit status's state, upper-cased ('' while a run has none)."""
    return str(entry.get("conclusion") or entry.get("state") or "").upper()


def check_name(entry: dict[str, Any]) -> str:
    return str(entry.get("name") or entry.get("context") or "a check")


def run_of(entry: dict[str, Any]) -> tuple[str, int] | None:
    """A check run's workflow and its run's id (ids rise with each run), None when it names neither (a commit
    status, a check from an app other than Actions)."""
    found = RUN_ID.search(str(entry.get("detailsUrl") or ""))
    workflow = str(entry.get("workflowName") or "")
    return (workflow, int(found.group(1))) if found and workflow else None


def current(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The checks of each workflow's newest run only. The rollup is the PR head's, and a second run of a
    workflow on the same head (a second event for the same commit, a run by hand) replaces the first: its
    concurrency group cancels the older run, and what the older run's jobs ended as says nothing about the
    newer's. A cancelled or failed check of the newest run still counts; one that names no run, as before."""
    newest: dict[str, int] = {}
    for workflow, run in filter(None, map(run_of, entries)):
        newest[workflow] = max(run, newest.get(workflow, run))

    def judged(entry: dict[str, Any]) -> bool:
        found = run_of(entry)
        return found is None or found[1] == newest[found[0]]

    return [e for e in entries if judged(e)]


def rollup_of(data: Any) -> list[dict[str, Any]]:
    """The entries of a `gh pr view --json statusCheckRollup` answer (none for anything else)."""
    rollup = data.get(CHECK_FIELDS) if isinstance(data, dict) else None
    return [e for e in rollup or [] if isinstance(e, dict)]


def checks_of(entries: list[dict[str, Any]]) -> Checks:
    """What the checks <entries> of a `statusCheckRollup` say: check runs (status, conclusion) and commit
    statuses (state)."""
    results = [(check_name(e), check_result(e)) for e in entries]
    failed = tuple(name for name, result in results if result in FAILED)
    pending = any(result not in PASSED | FAILED for _, result in results)
    passed = bool(results) and not failed and not pending
    runs = [run_of(e) for e in entries if check_result(e) in FAILED]
    return Checks(passed, failed, none=not results, runs=run_ids(runs), unrun=None in runs)


def without_retried(entries: list[dict[str, Any]], infra: list[Infra]) -> Checks:
    """The checks <entries>, those that failed in a job whose second try passed (<infra>, their runs) counted
    as passed. While such a run still goes, not every check has passed: more of its jobs may follow."""
    made_up = {(found.run, name) for found in infra for name in found.made_up}

    def retried(entry: dict[str, Any]) -> bool:
        run = run_of(entry)
        return check_result(entry) in FAILED and run is not None and (run[1], check_name(entry)) in made_up

    checks = checks_of([e for e in entries if not retried(e)])
    going = any(found.made_up and not found.finished for found in infra)
    return replace(
        checks,
        passed=checks.passed and not going,
        none=False,
        retried=tuple(check_name(e) for e in entries if retried(e)),
    )


def read_pr_checks(url: str, runner: queue_watch.Runner = queue_watch.run_gh) -> no_ci.PrChecks:
    """What the guard needs to see that the PR at <url> gets no checks; its error when it cannot be read."""
    try:
        data = queue_watch.parsed(
            runner(["pr", "view", url, "--json", GUARD_FIELDS], queue_watch.GUARD_SECONDS)
        )
    except queue_watch.QueueWatchError as exc:
        return no_ci.PrChecks(url, error=str(exc))
    if not isinstance(data, dict) or not isinstance(data.get(CHECK_FIELDS), list):
        return no_ci.PrChecks(url, error="gh pr view printed no list of checks")
    commits = [c for c in data.get("commits") or [] if isinstance(c, dict)]
    return no_ci.PrChecks(
        url,
        none=not data[CHECK_FIELDS],
        mergeable=str(data.get("mergeable") or ""),
        head_at=str(commits[-1].get("committedDate") or "") if commits else "",
    )


def run_ids(runs: list[tuple[str, int] | None]) -> tuple[int, ...]:
    """The run ids of <runs> (each a check's workflow and run, or None), each once, in order."""
    return tuple(dict.fromkeys(found[1] for found in runs if found))


def closed_or_conflict(pr: queue_watch.PullRequest) -> Seen | None:
    """What ends the wait whatever its goal: merged, closed unmerged, or a conflict with the base."""
    if pr.state == "MERGED":
        return Seen("merged", goal=True)
    if pr.state == "CLOSED":
        return Seen("closed without merging; nothing more to wait for", action=True)
    if queue_watch.conflicts(pr):
        return Seen(
            f"conflicts with {pr.base}, so it is out of the merge queue and gets no checks: its window "
            f"merges {pr.base} into its branch (no force-push), then the merge is proposed again",
            action=True,
        )
    return None


def merge_seen(
    pr: queue_watch.PullRequest,
    group: list[queue_watch.Run],
    queued: bool = False,
    infra: Callable[[], str | None] = lambda: None,
) -> Seen:
    """An open, conflict-free PR waited on to merge, by queue_watch's verdict over its current entry's merge
    group; one GitHub says is in the queue now is waited on, whatever an earlier run did. <infra> says why the
    group's failed runs failed when every one failed for infrastructure (read only once one failed)."""
    found = None if queued else queue_watch.verdict(pr, group)
    if found and found[0] == queue_watch.FAILED_RUN:
        return failed_run_seen(found[1], infra())
    if any(r.status != "completed" for r in group):
        return Seen(f"in the merge queue ({group[0].url})")
    if queued:
        return Seen("in the merge queue")
    if pr.auto_merge:
        return Seen("auto-merge is on; waiting for its checks")
    return Seen("open; no merge-queue run seen yet")


def failed_run_seen(url: str, infra: str | None) -> Seen:
    """A failed merge-queue run (<url>): infrastructure when <infra> says why, else perhaps the change."""
    if infra:
        return Seen(
            f"its merge-queue run failed for infrastructure, not the change ({url}: {infra}), which took it "
            "out of the queue: nothing to fix; propose the same merge again (ci-infra-retry re-queues it "
            "without a new yes)",
            action=True,
        )
    return Seen(
        f"its merge-queue run failed ({url}), which took it out of the queue and turned auto-merge off: read "
        "the run; a flaky failure: propose the merge again; a real one: its window fixes it first",
        action=True,
    )


def no_checks_seen(pr: queue_watch.PullRequest, waited: timedelta) -> Seen:
    """A PR with no check listed: waiting for GitHub to list them until the wait is no_ci.NO_CHECKS_GRACE old
    (it lists a push's checks a little after it); then a PR that gets none, ready once mergeable."""
    if waited < no_ci.NO_CHECKS_GRACE:
        return Seen("no checks yet; waiting for GitHub to list them")
    if pr.mergeable != no_ci.MERGEABLE:
        return Seen(f"no checks; GitHub has not said it is mergeable yet ({pr.mergeable or 'unknown'})")
    minutes = no_ci.NO_CHECKS_GRACE.total_seconds() / 60
    return Seen(f"ready: mergeable, and no checks appeared in {minutes:.0f} min (it gets none)", goal=True)


def infra_seen(checks: Checks, infra: list[Infra], repo: str) -> Seen | None:
    """Failed <checks> that every one failed for infrastructure (no runner picked their jobs up; <infra>, one
    for each of their runs): nothing in the change to fix, and a re-run of each run's failed jobs covers them,
    once the run has ended. None when one failed otherwise, names no run, or its run could not be read."""
    if checks.unrun or not infra or any(found.verdict.kind != ci_infra.INFRA for found in infra):
        return None
    names = ", ".join(checks.failed)
    running = [str(found.run) for found in infra if not found.finished]
    if running:
        return Seen(
            f"checks failed: {names}: no runner picked them up (infrastructure); waiting for run "
            f"{', '.join(running)} to end, after which a re-run of its failed jobs covers them"
        )
    reruns = "; ".join(f"`gh run rerun {found.run} --failed --repo {repo}`" for found in infra)
    whys = "; ".join(found.verdict.why for found in infra)
    return Seen(
        f"checks failed: {names}: infrastructure, not the change ({whys}): nothing to fix in the branch; a "
        f"re-run of the failed jobs covers it, {reruns} (the orchestrator's call, which ci-infra-retry "
        "lets through)",
        action=True,
    )


def ready_seen(
    pr: queue_watch.PullRequest,
    checks: Checks,
    waited: timedelta = no_ci.NO_CHECKS_GRACE,
    infra: Seen | None = None,
) -> Seen:
    """An open, conflict-free PR waited on to turn ready, the wait <waited> old: mergeable with every check
    passed (no_checks_seen when none is listed). <infra> is what failed checks are when they failed for
    infrastructure (`infra_seen`)."""
    if checks.none:
        return no_checks_seen(pr, waited)
    if checks.failed:
        window = f"checks failed: {', '.join(checks.failed)}: its window fixes them"
        return infra or Seen(window, action=True)
    if not checks.passed:
        return Seen("checks running")
    if pr.mergeable != "MERGEABLE":
        return Seen(f"checks passed; GitHub has not said it is mergeable yet ({pr.mergeable or 'unknown'})")
    second = f" ({', '.join(checks.retried)} on a second try)" if checks.retried else ""
    return Seen(f"ready: mergeable, every check passed{second}", goal=True)


# ---- reading GitHub ----------------------------------------------------------------------------


class Reader:
    """GitHub read through queue_watch's reads: a PR's state each round, its repository's merge-group runs
    only for an open PR waited on to merge, and its checks only for one waited on to turn ready."""

    def __init__(
        self,
        runner: queue_watch.Runner,
        goal: str,
        start: datetime,
        since: str = "",
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.runner, self.goal, self.start, self.explicit = runner, goal, start, bool(since)
        self.now = now or (lambda: datetime.now(UTC))
        self.since = since or (start - LOOKBACK).isoformat()
        self.running: set[str] = set()  # merge groups from before the start that the wait saw running

    def group(
        self, runs: list[queue_watch.Run], pr: queue_watch.PullRequest, entry: queue_watch.Entry
    ) -> list[queue_watch.Run]:
        """The PR's latest merge group, if it counts: its runs after the latest enqueue, when GitHub names
        one; any with --since; without either, one that started after the wait did, or before it but seen
        still running."""
        group = queue_watch.latest_group(runs, pr, queue_watch.entry_since(self.since, entry))
        if not group or self.explicit or entry.enqueued_at:
            return group
        if any(r.status != "completed" for r in group):
            self.running.add(group[0].branch)
        started = min(queue_watch.parse_time(r.created_at) for r in group)
        return group if started > self.start or group[0].branch in self.running else []

    def ready(self, url: str, pr: queue_watch.PullRequest) -> Seen:
        """`ready_seen` for the PR at <url>. Only when a check failed are the failed checks' runs read, as the
        guard reads a run it may re-run (queue_watch.read_rerun_facts); when one cannot be read, every failure
        stands as it is."""
        args = ["pr", "view", url, "--json", CHECK_FIELDS]
        entries = current(rollup_of(queue_watch.parsed(self.runner(args, queue_watch.SECONDS_PER_CALL))))
        checks, infra = checks_of(entries), None
        if checks.failed:
            repo = queue_watch.repository(url)
            with contextlib.suppress(queue_watch.QueueWatchError):
                found = [self.run_infra(repo, run) for run in checks.runs]
                checks = without_retried(entries, found)
                infra = infra_seen(checks, [i for i in found if i.run in checks.runs], repo)
        return ready_seen(pr, checks, self.now() - self.start, infra)

    def run_infra(self, repo: str, run: int) -> Infra:
        """Run <run>'s verdict; while it still runs, what its jobs that ended without passing say so far."""
        facts = queue_watch.read_rerun_facts(repo, str(run), self.runner)
        if facts.status == "completed":
            return Infra(run, facts.verdict, finished=True, made_up=facts.made_up)
        ended = [job for job in queue_watch.read_jobs(repo, str(run), self.runner) if job.conclusion]
        verdict = ci_infra.jobs_verdict(ended) or ci_infra.Verdict(ci_infra.UNKNOWN, "running")
        return Infra(run, verdict, finished=False, made_up=ci_infra.made_up_for(ended))

    def seen(self, url: str) -> Seen:
        pr = queue_watch.read_pr(url, self.runner)
        ended = closed_or_conflict(pr)
        if ended is not None:
            return ended
        if self.goal == READY:
            return self.ready(url, pr)
        entry = queue_watch.read_entry(url, self.runner)
        runs = queue_watch.read_runs(queue_watch.repository(url), self.since, self.runner)
        group = self.group(runs, pr, entry)
        return merge_seen(pr, group, entry.queued, lambda: self.group_infra(url, group))

    def group_infra(self, url: str, group: list[queue_watch.Run]) -> str | None:
        """Why every failed run of a merge group failed for infrastructure, as bosun queue-watch reads it;
        None when one did not, or could not be read."""
        repo = queue_watch.repository(url)
        failed = [run for run in group if run.conclusion in queue_watch.FAILED_CONCLUSIONS]
        try:
            verdicts = [queue_watch.run_verdict(repo, run, self.runner) for run in failed]
        except queue_watch.QueueWatchError:
            return None
        if verdicts and all(v.kind in ci_infra.NO_FAULT for v in verdicts):
            return "; ".join(v.why for v in verdicts)
        return None


# ---- the wait ----------------------------------------------------------------------------------


@dataclass
class Wait:
    urls: list[str]
    reader: Reader
    clock: Clock
    every: float
    limit: float
    emit: Callable[[str], None]

    def round(self, waiting: list[str], last: dict[str, str]) -> tuple[list[str], str | None]:
        """One read of each PR still waited on: those still waited on, and the action line if one needs it."""
        still: list[str] = []
        for url in waiting:
            try:
                seen = self.reader.seen(url)
            except queue_watch.QueueWatchError as exc:
                seen = Seen(f"warn: cannot read it: {exc}")
            if last.get(url) != seen.text:
                last[url] = seen.text
                self.emit(f"{url}: {seen.text}")
            if seen.action:
                return still, f"action: {url}: {seen.text}"
            if not seen.goal:
                still.append(url)
        return still, None

    def run(self) -> int:
        start = self.clock.now()
        waiting, last = list(self.urls), dict[str, str]()
        while True:
            waiting, action = self.round(waiting, last)
            if action is not None:
                self.emit(action)
                return ACTION
            if not waiting:
                self.emit(f"done: {len(self.urls)} PR(s) {self.reader.goal}")
                return DONE
            elapsed = (self.clock.now() - start).total_seconds()
            if elapsed + self.every > self.limit:
                self.emit(f"time limit: {self.limit:.0f}s passed; still waiting on {' '.join(waiting)}")
                return TIME_LIMIT
            self.clock.sleep(self.every)


# ---- the command -------------------------------------------------------------------------------


def bounded(low: float, high: float) -> Callable[[str], float]:
    def parse(text: str) -> float:
        value = float(text)
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f"{text} is not between {low:.0f} and {high:.0f}")
        return value

    return parse


def pr_url(text: str) -> str:
    queue_watch.repository(text)  # QueueWatchError for anything that is no PR URL
    return text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bosun pr-wait", add_help=False)
    parser.add_argument("urls", nargs="+")
    parser.add_argument("--until", choices=GOALS, default=MERGED)
    parser.add_argument("--every", type=bounded(EVERY_MIN, EVERY_MAX), default=float(EVERY))
    parser.add_argument("--for", dest="limit", type=bounded(EVERY_MIN, LIMIT_MAX), default=float(LIMIT))
    parser.add_argument("--since", default="")
    return parser


def parse(argv: Sequence[str] | None) -> tuple[argparse.Namespace, list[str], str]:
    """The arguments, the PRs' URLs once each, and --since as an ISO time ("" without it). Raises
    QueueWatchError or ValueError for a bad URL or time; argparse exits on anything else."""
    args = build_parser().parse_args(argv)
    urls = list(dict.fromkeys(pr_url(url) for url in args.urls))
    since = queue_watch.parse_time(args.since).isoformat() if args.since else ""
    return args, urls, since


def takes(argv: Sequence[str]) -> bool:
    """Whether `bosun pr-wait` takes <argv> (its arguments) as a wait it would run, saying nothing."""
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            parse(list(argv))
    except (SystemExit, queue_watch.QueueWatchError, ValueError):
        return False
    return True


def main(
    argv: Sequence[str] | None = None,
    runner: queue_watch.Runner = queue_watch.run_gh,
    clock: Clock | None = None,
) -> int:
    clock = clock or real_clock()
    try:
        args, urls, since = parse(argv)
    except (queue_watch.QueueWatchError, ValueError) as exc:
        print(f"pr-wait: {exc}", file=sys.stderr)
        return USAGE

    def emit(text: str) -> None:
        print(text, flush=True)

    reader = Reader(runner, args.until, clock.now(), since, clock.now)
    wait = Wait(urls, reader, clock, args.every, args.limit, emit)
    return wait.run()


if __name__ == "__main__":
    sys.exit(main())
