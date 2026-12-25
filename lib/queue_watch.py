#!/usr/bin/env python3
"""My PRs whose approved merge was run but that left the merge queue (`bosun queue-watch`).

Usage: queue_watch.py [--dry-run] [--quiet] [--id <mypr id> ...]

A merge I approve is run once (`gh pr merge <url> --squash`, or `--squash --auto`), and the item's
history then has its `proposal-done` entry, the **merge run**. GitHub may still not merge the PR: it
leaves the merge queue silently when a merge ahead of it makes it conflict with its base, and a failed
queue run takes it out and turns auto-merge off. Either way the approval is used up and nothing tells
the orchestrator. `autoMergeRequest` is empty while a PR is queued, as once it was dropped, so a drop is
read from what it leaves, and from the PR's place in the queue, which its issue events give (its last
`added_to_merge_queue`, and whether a `removed_from_merge_queue` came after it: the current entry):

- the PR is open and not in the queue now, and the latest merge group for it since the merge run and
  since its latest enqueue (its runs on `gh-readonly-queue/<base>/pr-<N>-*` created after both) is not
  still running: one that is means the PR is queued. A re-queued PR's new runs may share the old entry's
  branch (the base has not moved), so a run is told apart by when it was created, never by its branch:
  an earlier entry's failed run says nothing about this one;
- GitHub says the PR conflicts with its base (`mergeable` CONFLICTING or `mergeStateStatus` DIRTY):
  **conflict**, also with auto-merge on, since such a PR gets no checks and would wait for ever (then
  it needs no new proposal: auto-merge queues it once the window took the base branch);
- or else, with auto-merge off (on: it waits for its checks), that group failed (a run's conclusion is
  a failure, a timeout or a startup failure): **failed run**; or **infrastructure** when every failed run's
  latest attempt failed only in jobs no runner picked up (lib/ci_infra.py: no runner, no step), read with
  `gh api` (the run's jobs). A run whose every such job passed on its second try in the same run did not
  fail, though GitHub ends it `failure`: it is no drop. An infrastructure drop also says whether the PR is
  still green: its head is the commit its window's CI-green report was on (the latest report after its last
  hand-over says green with nothing open, approvals.pr_ready, and a CI run on the head's branch was created
  for that commit before the report: it was pushed by then, and has not moved since). The report records no
  commit, so the push is read from GitHub (`gh api`, the head's workflow runs); when it cannot be told, the
  drop is recorded without it.

Anything else is no verdict: UNKNOWN (GitHub has not computed it yet) is read again next time, a
cancelled group alone says nothing. Watched: every open my-pr item with a merge run (the orchestrator
moves one to merged once GitHub merged it); with --id, those items whatever their state.

Each drop is recorded once per merge run on its item, as a `queue-dropped` history entry (no state change),
and with BOSUN_EVENTS_ENABLED=1 queued as a `merge-queue` event; a merge run again resets it. The next step:
the PR's window takes its base branch (conflict) or fixes it (a real failure), then a fresh merge proposal for
me, since the approval was used; for infrastructure nothing needs fixing, and with the standing class
ci-infra-retry the guard lets the re-queue through (docs/design/approvals.md section 7). An infrastructure
drop on the head its window reported green also needs nothing of the window: its report still stands, and
a hand-over (`delegate --update`) would make the re-queue wait for another one. A PR never handed over itself
goes by the open task whose work produced it (`produces`, ledger.update_holder): its window, and its id in the
next step's `delegate --update`, since an update to the PR's id would be refused. The output has one
line per drop still standing (--quiet: only the ones new in this run). --dry-run records and queues
nothing. GitHub is only read, through `gh pr view`, `gh api` (the PR's issue events, a failed run's
jobs and its head's runs) and `gh run list`. A write the update gate refuses (lib/update_gate.py) runs
the whole watch again on the installed version: a drop is recorded once.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parent))
import approvals
import ci_infra
import ledger
import update_gate


MERGE_RUN = "proposal-done"
MERGE_ACTION = "run: gh pr merge "
DROPPED = approvals.QUEUE_DROPPED
EVENT = "merge-queue"
SECONDS_PER_CALL = 20.0
RUN_LIMIT = "200"
CONFLICT = "conflict"
FAILED_RUN = "failed-run"
INFRA = ci_infra.INFRA  # a failed run whose failed jobs never got a runner (lib/ci_infra.py)
RUN_ID = re.compile(r"/actions/runs/(?P<id>\d+)")
GUARD_SECONDS = 8.0  # each of the guard's reads (its hooks have 30 s)
FAILED_CONCLUSIONS = ("failure", "timed_out", "startup_failure")
PR_FIELDS = "state,mergeable,mergeStateStatus,autoMergeRequest,baseRefName,number,headRefOid,headRefName"
PR_URL = re.compile(r"^https://[^/]+/(?P<repo>[^/]+/[^/]+)/pull/(?P<number>\d+)")
ADDED, REMOVED = "added_to_merge_queue", "removed_from_merge_queue"
# The PR's merge-queue events, oldest first, one JSON object a line (gh api --paginate --jq).
ENTRY_JQ = '.[] | select(.event == "added_to_merge_queue" or .event == "removed_from_merge_queue")'
ENTRY_JQ += " | {event, created_at}"
RUN_FIELDS = "headBranch,status,conclusion,createdAt,url"
# An INFRA drop on the head its window reported green: the window's report stands (a hand-over would undo it).
STILL_GREEN = "its window's CI-green report is on this head: send it no update"

# How the watch reads GitHub (its tests pass their own): gh's arguments and seconds -> its stdout.
Runner = Callable[[list[str], float], str]


class QueueWatchError(Exception):
    pass


@dataclass(frozen=True)
class Watched:
    item_id: str
    url: str  # the PR's
    state: str  # the item's
    window: str  # the window holding the item, if any
    merge_at: str  # when its last merge run was made
    command: str  # that merge's command, to propose again
    reproposed: bool  # a new merge proposal waits for me
    pre_approved: str = ""  # until when a pre-approval covers its re-queue (approvals.requeue_grant)
    infra_retry: bool = False  # the standing class ci-infra-retry is on (BOSUN_STANDING_CLASSES)
    green_at: str = ""  # when its window reported CI green with nothing open, after its last hand-over
    update_id: str = ""  # what `delegate --update` takes (ledger.update_holder): its task if not handed over

    @property
    def updated(self) -> str:
        """The id the next step's `bosun delegate --update` names."""
        return self.update_id or self.item_id


@dataclass(frozen=True)
class PullRequest:
    state: str  # OPEN, MERGED, CLOSED
    mergeable: str  # MERGEABLE, CONFLICTING, UNKNOWN
    merge_state: str  # mergeStateStatus: CLEAN, DIRTY, BEHIND, ...
    auto_merge: bool
    base: str
    number: int
    head: str = ""  # headRefOid: its head commit
    branch: str = ""  # headRefName: its head branch


@dataclass(frozen=True)
class Entry:
    """A PR's current merge-queue entry: when it was last added ("" if never) and whether it is queued now."""

    enqueued_at: str = ""
    queued: bool = False


@dataclass(frozen=True)
class Run:
    branch: str
    status: str
    conclusion: str
    created_at: str
    url: str


@dataclass(frozen=True)
class Drop:
    watched: Watched
    cause: str  # CONFLICT, FAILED_RUN or INFRA
    run_url: str  # the failed run's, for FAILED_RUN and INFRA
    base: str
    auto_merge: bool  # still on: it queues itself once its checks pass again
    new: bool = False  # not recorded for this merge run yet
    why: str = ""  # what the failed run's jobs show (ci_infra.classify)
    green_head: str = ""  # INFRA: the PR's head, when it is the commit its window reported CI green on

    @property
    def still_green(self) -> bool:
        """An INFRA drop on the head its window reported CI green on."""
        return self.cause == INFRA and bool(self.green_head)

    @property
    def summary(self) -> str:
        w = self.watched
        if self.cause == INFRA:
            why = (
                f"its merge-queue run failed for infrastructure ({self.why}), which took it out and turned "
                "auto-merge off"
            )
        elif self.cause == FAILED_RUN:
            why = f"its merge-queue run failed ({self.run_url}), which took it out and turned auto-merge off"
        else:
            why = f"it conflicts with {self.base}, which took it out of the merge queue"
            if self.auto_merge:
                why = f"it conflicts with {self.base}; auto-merge is on but cannot queue it until then"
        return f"approved merge run at {w.merge_at}, but the PR is still open: {why}."


def parse_time(value: str) -> datetime:
    moment = datetime.fromisoformat(value)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def last_merge(item: dict[str, Any]) -> tuple[str, str] | None:
    """(when, command) of the item's last merge run, if any."""
    for entry in reversed(item.get("history") or []):
        action = str(entry.get("action") or "")
        if entry.get("event") == MERGE_RUN and action.startswith(MERGE_ACTION) and entry.get("at"):
            return str(entry["at"]), action.removeprefix("run: ")
    return None


def reproposed(item: dict[str, Any]) -> bool:
    return str((item.get("proposal") or {}).get("action") or "").startswith(MERGE_ACTION)


def green_report(item: dict[str, Any], items: dict[str, dict[str, Any]] | None) -> str:
    """When <item>'s window reported CI green with nothing open, after its last hand-over (approvals.pr_ready:
    the report a re-queue goes on), or "" when no such report stands. <items>: the ledger's (only <item>
    when None)."""
    book = {item["id"]: item} if items is None else items
    if not approvals.pr_ready(item, book):
        return ""
    return str((approvals.pr_report(item, book) or {}).get("at") or "")


def watched(
    item: dict[str, Any], ids: list[str], items: dict[str, dict[str, Any]] | None = None
) -> Watched | None:
    """<item> as watched (see the module docstring), or None. <items>: the ledger's, where its report may be
    (on the task that produced the PR); only <item> when not given."""
    merge = last_merge(item) if item.get("kind") == approvals.MY_PR_KIND else None
    if merge is None:
        return None
    state = str(item.get("state") or "")
    if (item["id"] not in ids) if ids else not ledger.is_open(item):
        return None
    window, holder = ledger.held_where(item, items)
    url = str(item.get("url") or approvals.pr_url(str(item["id"])))
    grant = approvals.requeue_grant(item, approvals.clock())
    ahead = grant.until if grant else ""
    on = approvals.CI_INFRA_RETRY in os.environ.get("BOSUN_STANDING_CLASSES", "").split()
    green = green_report(item, items)
    return Watched(
        item["id"], url, state, window, merge[0], merge[1], reproposed(item), ahead, on, green, holder
    )


def recorded(item: dict[str, Any], merge_at: str) -> bool:
    return any(h.get("event") == DROPPED and h.get("merge_at") == merge_at for h in item.get("history") or [])


# ---- reading GitHub ----------------------------------------------------------------------------


def run_gh(args: list[str], seconds: float) -> str:
    """gh's stdout (it may print a hint on stderr); QueueWatchError when it fails."""
    try:
        done = subprocess.run(
            ["gh", *args],
            capture_output=True,
            text=True,
            timeout=seconds,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise QueueWatchError(f"gh took more than {seconds:.0f}s") from exc
    except OSError as exc:
        raise QueueWatchError(f"cannot run gh: {exc}") from exc
    if done.returncode != 0:
        lines = done.stderr.strip().splitlines()
        raise QueueWatchError(f"gh {args[0]} {args[1]} failed: {lines[-1] if lines else done.returncode}")
    return done.stdout


def parsed(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise QueueWatchError(f"gh printed no JSON: {exc}") from exc


def repository(url: str) -> str:
    """owner/repo of a PR's URL."""
    found = PR_URL.match(url)
    if not found:
        raise QueueWatchError(f"not a PR URL: {url}")
    return found["repo"]


def read_pr(url: str, runner: Runner) -> PullRequest:
    data = parsed(runner(["pr", "view", url, "--json", PR_FIELDS], SECONDS_PER_CALL))
    if not isinstance(data, dict):
        raise QueueWatchError("gh pr view printed no object")
    return PullRequest(
        str(data.get("state") or ""),
        str(data.get("mergeable") or ""),
        str(data.get("mergeStateStatus") or ""),
        bool(data.get("autoMergeRequest")),
        str(data.get("baseRefName") or ""),
        int(data.get("number") or 0),
        str(data.get("headRefOid") or ""),
        str(data.get("headRefName") or ""),
    )


def queue_event(line: str) -> dict[str, Any]:
    """One line of ENTRY_JQ's output: a merge-queue event."""
    event = parsed(line)
    if not isinstance(event, dict) or event.get("event") not in (ADDED, REMOVED):
        raise QueueWatchError("gh api printed an event that is not a merge-queue one")
    return event


def entry_of(text: str) -> Entry:
    """The Entry of the PR's merge-queue events (ENTRY_JQ's lines, oldest first): the last add, and whether
    no removal came after it."""
    events = [queue_event(line) for line in text.splitlines() if line.strip()]
    added = [str(e.get("created_at") or "") for e in events if e["event"] == ADDED]
    return Entry(added[-1] if added else "", bool(events) and events[-1]["event"] == ADDED)


def read_entry(url: str, runner: Runner) -> Entry:
    found = PR_URL.match(url)
    if not found:
        raise QueueWatchError(f"not a PR URL: {url}")
    path = f"repos/{found['repo']}/issues/{found['number']}/events?per_page=100"
    return entry_of(runner(["api", path, "--paginate", "--jq", ENTRY_JQ], SECONDS_PER_CALL))


def entry_since(since: str, entry: Entry) -> str:
    """The later of <since> and the entry's enqueue: runs from before either belong to no current entry."""
    if not entry.enqueued_at or not since:
        return entry.enqueued_at or since
    return max(since, entry.enqueued_at, key=parse_time)


def read_runs(repo: str, since: str, runner: Runner) -> list[Run]:
    """The repository's merge-group runs created on or after <since>'s day."""
    day = parse_time(since).astimezone(UTC).date().isoformat()
    args = ["run", "list", "--repo", repo, "--event", "merge_group", "--created", f">={day}"]
    data = parsed(runner([*args, "--limit", RUN_LIMIT, "--json", RUN_FIELDS], SECONDS_PER_CALL))
    if not isinstance(data, list):
        raise QueueWatchError("gh run list printed no list")
    fields = ("headBranch", "status", "conclusion", "createdAt", "url")
    return [Run(*(str(r.get(f) or "") for f in fields)) for r in data if isinstance(r, dict)]


def run_id(url: str) -> str:
    found = RUN_ID.search(url)
    if not found:
        raise QueueWatchError(f"not a run URL: {url}")
    return found["id"]


def read_jobs(repo: str, run: str, runner: Runner, seconds: float = SECONDS_PER_CALL) -> list[ci_infra.Job]:
    """The jobs of run <run>'s latest attempt."""
    path = f"repos/{repo}/actions/runs/{run}/jobs?filter=latest&per_page=100"
    return ci_infra.jobs_of(parsed(runner(["api", path], seconds)))


def first_push(repo: str, pr: PullRequest, runner: Runner) -> str:
    """When the first workflow run on the PR's head commit and branch was created ("" if none): the commit was
    its head by then."""
    path = f"repos/{repo}/actions/runs?head_sha={pr.head}&per_page=100"
    data = parsed(runner(["api", path], SECONDS_PER_CALL))
    runs = data.get("workflow_runs") if isinstance(data, dict) else None
    if not isinstance(runs, list):
        raise QueueWatchError("gh api printed no workflow runs")
    ours = [r for r in runs if isinstance(r, dict) and r.get("head_branch") == pr.branch]
    return min((str(r["created_at"]) for r in ours if r.get("created_at")), key=parse_time, default="")


def run_verdict(repo: str, run: Run, runner: Runner) -> ci_infra.Verdict:
    return ci_infra.classify(run.conclusion, read_jobs(repo, run_id(run.url), runner))


def failed_runs(repo: str, group: list[Run], runner: Runner) -> list[tuple[Run, ci_infra.Verdict]]:
    """The runs of a merge <group> that failed, each with what its jobs say; not one that only had to give a
    job no runner picked up a second try, which passed (GitHub ends that one `failure` too)."""
    ended = [(run, run_verdict(repo, run, runner)) for run in group if run.conclusion in FAILED_CONCLUSIONS]
    return [(run, found) for run, found in ended if found.kind != ci_infra.RETRIED]


def infra_why(failed: list[tuple[Run, ci_infra.Verdict]]) -> str:
    """Why every one of the <failed> runs failed for infrastructure; "" when one did not."""
    if any(found.kind != ci_infra.INFRA for _, found in failed):
        return ""
    return "; ".join(found.why for _, found in failed)


def read_rerun_facts(repo: str, run: str, runner: Runner = run_gh) -> ci_infra.RunFacts:
    """What the guard needs to judge `gh run rerun <run> --failed --repo <repo>`: the run, its latest
    attempt's jobs, and the PR it ran for as it is now."""
    data = read_object(repo, f"actions/runs/{run}", runner)
    prs = [p for p in data.get("pull_requests") or [] if isinstance(p, dict) and p.get("number")]
    number = int(prs[0]["number"]) if len(prs) == 1 else 0  # a run of one PR, or none
    pr = read_object(repo, f"pulls/{number}", runner) if number else {}
    jobs = read_jobs(repo, run, runner, GUARD_SECONDS)
    return ci_infra.RunFacts(
        repo=repo,
        run_id=run,
        event=field_text(data, "event"),
        status=field_text(data, "status"),
        created_at=field_text(data, "created_at"),
        head_sha=field_text(data, "head_sha"),
        pr_number=number,
        pr_state=field_text(pr, "state"),
        pr_head=field_text(pr.get("head") or {}, "sha"),
        verdict=ci_infra.classify(field_text(data, "conclusion"), jobs),
        made_up=ci_infra.made_up_for(jobs),
    )


def read_object(repo: str, path: str, runner: Runner) -> dict[str, Any]:
    """GitHub's object at repos/<repo>/<path>, for the guard."""
    data = parsed(runner(["api", f"repos/{repo}/{path}"], GUARD_SECONDS))
    if not isinstance(data, dict):
        raise QueueWatchError(f"gh api printed no object for {path}")
    return data


def field_text(data: dict[str, Any], key: str) -> str:
    return str(data.get(key) or "")


# ---- what it means -----------------------------------------------------------------------------


def latest_group(runs: list[Run], pr: PullRequest, since: str) -> list[Run]:
    """The runs of the PR's latest merge group created after <since> ([] if none)."""
    prefix = f"gh-readonly-queue/{pr.base}/pr-{pr.number}-"
    after = parse_time(since)
    ours = [
        r for r in runs if r.branch.startswith(prefix) and r.created_at and parse_time(r.created_at) > after
    ]
    if not ours:
        return []
    started: dict[str, datetime] = {}
    for run in ours:
        at = parse_time(run.created_at)
        started[run.branch] = min(at, started.get(run.branch, at))
    branch = max(started, key=lambda b: started[b])
    return [r for r in ours if r.branch == branch]


def conflicts(pr: PullRequest) -> bool:
    return pr.mergeable == "CONFLICTING" or pr.merge_state == "DIRTY"


def verdict(pr: PullRequest, group: list[Run]) -> tuple[str, str] | None:
    """(cause, failed run's URL) when the PR left the queue; None when it did not, or cannot tell. A
    conflict counts with auto-merge on too: such a PR gets no checks and would wait for ever."""
    if pr.state != "OPEN" or any(r.status != "completed" for r in group):
        return None
    if conflicts(pr):
        return CONFLICT, ""
    failed = [r for r in group if r.conclusion in FAILED_CONCLUSIONS]
    if failed and not pr.auto_merge:
        return FAILED_RUN, failed[0].url
    return None


def infra_note(drop: Drop) -> str:
    """What an INFRA drop's next step starts with: nothing to fix, and on the head its window reported green,
    nothing to ask the window either."""
    if drop.still_green:
        return f"nothing to fix, and {STILL_GREEN}"
    return "no fault of the change, so nothing to fix"


def next_step(drop: Drop) -> str:
    w = drop.watched
    propose = f"bosun ledger propose '{w.item_id}' --run '{w.command}'"
    if w.reproposed:
        if w.pre_approved and drop.still_green:
            return (
                f"a new merge proposal on {w.item_id} is pre-approved (until {w.pre_approved}): make the "
                f"call now ({STILL_GREEN})"
            )
        if w.pre_approved:
            return (
                f"a new merge proposal on {w.item_id} is pre-approved (until {w.pre_approved}): make the "
                "call once its window reports CI green on the new head"
            )
        return f"a new merge proposal on {w.item_id} waits for my approval"
    holder = w.window or "its repo window"
    take_base = (
        f"bosun delegate --update '{w.updated}' to {holder} to merge {drop.base} into its branch (no "
        "force-push), resolve and re-test"
    )
    if drop.auto_merge:
        return (
            f"{take_base}; auto-merge is still on, so it queues itself once its checks pass (no new proposal)"
        )
    if w.pre_approved:
        return ahead_step(drop, propose, take_base, holder)
    return fresh_step(drop, propose, take_base, holder)


def fresh_step(drop: Drop, propose: str, take_base: str, holder: str) -> str:
    """The next step when nothing covers the re-queue ahead of time: a new proposal, for my approval unless
    the standing class ci-infra-retry covers it."""
    w = drop.watched
    then = (
        f"{propose} and make the call: the standing class ci-infra-retry covers the re-queue (no new yes; "
        "list it under Handled automatically)"
        if w.infra_retry
        else f"{propose} for my approval (the approval was used)"
    )
    if drop.cause == INFRA:
        return f"{infra_note(drop)}: {then}"
    if drop.cause == FAILED_RUN:
        return (
            f"read the failed run, then bosun delegate --update '{w.updated}' to {holder} to fix a real "
            f"failure or re-check a flaky one; once it reports green, {then}"
        )
    return f"{take_base}; once its checks are green on the new head, {then}"


def ahead_step(drop: Drop, propose: str, take_base: str, holder: str) -> str:
    """The next step when a pre-approval covers the re-queue: no new yes, once the PR is ready again."""
    w = drop.watched
    then = (
        f"{propose} and make the call: a pre-approval covers the re-queue until {w.pre_approved} "
        "(no new yes; list it under Handled automatically)"
    )
    if drop.cause == INFRA:
        return f"{infra_note(drop)}: {then}"
    if drop.cause == FAILED_RUN:
        return (
            f"read the failed run, then bosun delegate --update '{w.updated}' to {holder}: to fix a real "
            f"failure, or to re-check a flaky one and report; once it reports CI green, {then}"
        )
    return f"{take_base}; once it reports CI green on the new head, {then}"


def line(drop: Drop) -> str:
    w = drop.watched
    held = ledger.held_by(w.window, w.item_id, w.updated)
    mark = "left the merge queue" if drop.new else "left the merge queue (recorded before)"
    return f"{w.item_id} [{w.state}]{held}: {mark}: {drop.summary}\n  next: {next_step(drop)}"


# ---- the run -----------------------------------------------------------------------------------


def targets(ids: list[str]) -> list[Watched]:
    with ledger.locked_ledger(write=False) as book:
        found = (watched(item, ids, book["items"]) for item in book["items"].values())
        return [w for w in found if w is not None]


class Reader:
    """GitHub read once per PR and once per repository, outside the ledger lock."""

    def __init__(self, runner: Runner) -> None:
        self.runner = runner
        self.runs: dict[str, list[Run]] = {}

    def repo_runs(self, repo: str, since: str) -> list[Run]:
        if repo not in self.runs:
            self.runs[repo] = read_runs(repo, since, self.runner)
        return self.runs[repo]

    def drop(self, w: Watched, since: str) -> Drop | None:
        """<w>'s drop, or None; reads the repository's runs only for an open PR that may have one."""
        pr = read_pr(w.url, self.runner)
        if pr.state != "OPEN" or (pr.auto_merge and not conflicts(pr)):
            return None
        entry = Entry() if conflicts(pr) else read_entry(w.url, self.runner)  # a conflict needs no entry
        if entry.queued:
            return None
        runs = self.repo_runs(repository(w.url), since)
        group = latest_group(runs, pr, entry_since(w.merge_at, entry))
        found = verdict(pr, group)
        if not found:
            return None
        drop = Drop(w, found[0], found[1], pr.base, pr.auto_merge)
        return self.classified(drop, group, pr) if drop.cause == FAILED_RUN else drop

    def classified(self, drop: Drop, group: list[Run], pr: PullRequest) -> Drop | None:
        """A failed run's <drop> as infrastructure (infra), and then whether the PR is still green (green);
        None when no run of its group failed after all."""
        found = self.infra(drop, group)
        return self.green(found, pr) if found and found.cause == INFRA else found

    def green(self, drop: Drop, pr: PullRequest) -> Drop:
        """<drop> with the PR's head as green_head when its window's green report is on it: the head was
        pushed before that report (first_push) and is the head still. As it was when that cannot be told."""
        reported = drop.watched.green_at
        if not reported or not pr.head or not pr.branch:
            return drop
        try:
            pushed = first_push(repository(drop.watched.url), pr, self.runner)
            before = bool(pushed) and parse_time(pushed) < parse_time(reported)
        except (QueueWatchError, ValueError):
            return drop
        return replace(drop, green_head=pr.head) if before else drop

    def infra(self, drop: Drop, group: list[Run]) -> Drop | None:
        """<drop> as an INFRA one when every failed run of its group failed for infrastructure; None when none
        failed (failed_runs); as it was (a failed run, which goes to the window and me) when a run's jobs
        cannot be read."""
        try:
            failed = failed_runs(repository(drop.watched.url), group, self.runner)
        except QueueWatchError:
            return drop
        if not failed:
            return None
        drop = replace(drop, run_url=failed[0][0].url)
        why = infra_why(failed)
        return replace(drop, cause=INFRA, why=why) if why else drop


def find_drops(wanted: list[Watched], runner: Runner) -> tuple[list[Drop], list[str]]:
    """The drops (not yet marked new); the warnings for what could not be read."""
    reader, drops, warnings = Reader(runner), [], []
    since = min((w.merge_at for w in wanted), key=parse_time, default="")
    for w in wanted:
        try:
            found = reader.drop(w, since)
        except QueueWatchError as exc:
            warnings.append(f"warn: {w.item_id}: {exc}")
            continue
        if found:
            drops.append(found)
    return drops, warnings


def marked(drops: list[Drop]) -> list[Drop]:
    """The drops, each marked new when its item has no record of it for its merge run."""
    with ledger.locked_ledger(write=False) as book:
        items = book["items"]
        found = [d for d in drops if d.watched.item_id in items]
        return [replace(d, new=not recorded(items[d.watched.item_id], d.watched.merge_at)) for d in found]


def raise_new(new: list[Drop]) -> None:
    """Record each new drop on its item (once: another run may have recorded it in between), and queue
    an event for each recorded now."""
    now_recorded = []
    with ledger.locked_ledger(write=True) as book:
        for drop in new:
            item = book["items"].get(drop.watched.item_id)
            if item is not None and not recorded(item, drop.watched.merge_at):
                fields = {
                    "merge_at": drop.watched.merge_at,
                    "cause": drop.cause,
                    "run": drop.run_url,
                    "why": drop.why,  # for INFRA: what the run's jobs show
                    "green_head": drop.green_head,  # for INFRA: the head its window reported CI green on
                    "command": drop.watched.command,  # the merge to propose again, word for word
                    "auto_merge": "on" if drop.auto_merge else "",
                    "pre_approved": drop.watched.pre_approved,  # until when a re-queue needs no new yes
                    "next": next_step(drop),  # whole, where the event's line is cut
                }
                ledger.record(item, DROPPED, drop.summary, **fields)
                now_recorded.append(drop)
    for drop in now_recorded:
        ledger.emit(
            EVENT, drop.watched.item_id, drop.watched.window, drop.summary, f"next: {next_step(drop)}"
        )


def watch(ids: list[str], dry_run: bool, runner: Runner = run_gh, quiet: bool = False) -> list[str]:
    """Raise the watched PRs that left the merge queue; the output lines (<quiet>: only new drops and
    warnings, nothing when there are none). The ledger is written only when there is something new."""
    wanted = targets(ids)
    found, warnings = find_drops(wanted, runner)
    drops = marked(found)
    new = [d for d in drops if d.new]
    if new and not dry_run:
        raise_new(new)
    return output(warnings, drops, quiet, len(wanted))


def output(warnings: list[str], drops: list[Drop], quiet: bool, watched_count: int) -> list[str]:
    """The lines: <quiet>, the warnings and new drops only (nothing when there are none); else every drop."""
    lines = warnings + [line(d) for d in drops if d.new or not quiet]
    if lines or quiet:
        return lines
    return [f"no PR left the merge queue ({watched_count} with a merge run watched)"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bosun queue-watch", add_help=False)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--id", action="append", default=[])
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    if not os.environ.get("BOSUN_STATE_DIR"):
        print("queue-watch: BOSUN_STATE_DIR is not set; run it as `bosun queue-watch`", file=sys.stderr)
        return 2
    try:
        ledger.configure_from_environment(command="queue-watch")
        lines = watch(args.id, args.dry_run, quiet=args.quiet)
    except ledger.LedgerError as exc:
        print(f"queue-watch: {exc}", file=sys.stderr)
        return 1
    if lines:
        print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(update_gate.guarded("queue-watch", main, sys.argv[1:]))
