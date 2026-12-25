"""Whether a failed GitHub Actions run failed for infrastructure, not for the change (pure).

A job that no runner ever picked up (GitHub's hosted runners ran short: its annotation says "The job was not
acquired by Runner") ends `cancelled` with no runner (`runner_id` 0) and no step, in a run that ends
`failure`. That, for every job that did not pass, is **infrastructure**: running it again is no judgment of
the change. A job that ran a step and failed or timed out (a hang the change may cause) makes the run
**real**, unless it only gathers a matrix that no runner picked up: a job `smoke` that ran and failed because
its shards `smoke (1 of 3)`, ... never started (the `needs` + `if: always()` check a ruleset requires) says
nothing more than its shards do.

This repository's CI gives a job no runner picked up a second try in the same run, a job of the same name with
`, again` after it (tools/ci_retry.py), and GitHub still ends such a run `failure`. A job that never started
whose second try succeeded is **made up for**: it counts as passed, and a run in which nothing else failed is
**retried**: it passed, with nothing to run again. Only a job that never started: one that ran and failed
stays failed, whatever a second try says, and so does everything else that failed beside it.

A run that ended otherwise (`cancelled`: a person or a newer push; no jobs; a job that failed with no runner,
such as a workflow the change broke) is **unknown**. Only infrastructure lets bosun re-queue or re-run on its
own (the standing class `ci-infra-retry`, docs/design/approvals.md section 7).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


INFRA = "infrastructure"
REAL = "real"
UNKNOWN = "unknown"
RETRIED = "retried"  # every job that did not pass never started and passed on its second try
NO_FAULT = (INFRA, RETRIED)  # nothing in the change to fix
SECOND_TRY = ", again"  # what the name of a job's second try ends in (.github/workflows/ci.yml)
PASSED = ("success", "skipped", "neutral")
NEVER_STARTED = ("cancelled", "timed_out")  # how a job no runner acquired ends
RUN_FAILED = "failure"


@dataclass(frozen=True)
class Job:
    name: str
    conclusion: str
    runner_id: int
    steps: int  # how many steps it has (a job that never started has none)

    @property
    def started(self) -> bool:
        return bool(self.runner_id or self.steps)

    @property
    def never_started(self) -> bool:
        """Given up before a runner took it."""
        return not self.started and self.conclusion in NEVER_STARTED


@dataclass(frozen=True)
class Verdict:
    kind: str  # INFRA, REAL, RETRIED or UNKNOWN
    why: str


@dataclass(frozen=True)
class RunFacts:
    """What the guard reads of a run before it lets `gh run rerun` through on its own."""

    repo: str
    run_id: str
    event: str
    status: str
    created_at: str
    head_sha: str
    pr_number: int  # the open PR it ran for (0: none)
    pr_state: str  # that PR's: open, closed
    pr_head: str  # that PR's head now
    verdict: Verdict
    made_up: tuple[str, ...] = ()  # its jobs no runner picked up whose second try passed (made_up_for)


def jobs_of(data: Any) -> list[Job]:
    """The jobs of GitHub's `actions/runs/<id>/jobs` answer ({"jobs": [...]}); [] for anything else."""
    jobs = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(jobs, list):
        return []
    return [
        Job(
            str(job.get("name") or ""),
            str(job.get("conclusion") or ""),
            int(job.get("runner_id") or 0),
            len(job.get("steps") or []),
        )
        for job in jobs
        if isinstance(job, dict)
    ]


def classify(conclusion: str, jobs: list[Job]) -> Verdict:
    """What made a completed run with <conclusion> and <jobs> (its latest attempt's) fail."""
    if conclusion != RUN_FAILED:
        return Verdict(UNKNOWN, f"the run ended {conclusion or 'without a conclusion'}, not in a failure")
    return jobs_verdict(jobs) or Verdict(UNKNOWN, "no job of the run failed")


def jobs_verdict(jobs: list[Job]) -> Verdict | None:
    """What those of <jobs> (a run's, or its jobs that ended so far) that did not pass say of it, None when
    every one passed."""
    failed = [job for job in jobs if job.conclusion not in PASSED]
    made_up = made_up_for(jobs)
    left = [job for job in failed if job.name not in made_up]
    if left:
        return failed_verdict(left)
    if not failed:
        return None
    names = ", ".join(made_up)
    return Verdict(RETRIED, f"no runner picked up {names} at first, though the second try passed")


def made_up_for(jobs: list[Job]) -> tuple[str, ...]:
    """The names of the jobs no runner picked up whose second try, in the same run, succeeded."""
    passed = {job.name for job in jobs if job.conclusion == "success"}
    return tuple(job.name for job in jobs if job.never_started and job.name + SECOND_TRY in passed)


def failed_verdict(failed: list[Job]) -> Verdict:
    """What the jobs that did not pass say of the run."""
    started = [job for job in failed if job.started and not gathers_unstarted(job, failed)]
    if started:
        job = started[0]
        return Verdict(REAL, f"{job.name} ran on a runner and ended {job.conclusion}")
    return unstarted_verdict([job for job in failed if not job.started])


def unstarted_verdict(unstarted: list[Job]) -> Verdict:
    """What failed jobs that never got a runner say of the run (a gather of them failing too adds nothing)."""
    odd = [job for job in unstarted if not job.never_started]
    if unstarted and not odd:
        names = ", ".join(job.name for job in unstarted)
        return Verdict(INFRA, f"no runner picked up {names}")
    job = odd[0] if odd else None
    what = f"{job.name} ended {job.conclusion} without a runner" if job else "no failed job to read"
    return Verdict(UNKNOWN, what)


def gathers_unstarted(job: Job, failed: list[Job]) -> bool:
    """Whether <job> gathers a matrix of its own name (`<name> (...)`) of which a job never started: its
    failure is theirs."""
    prefix = f"{job.name} ("
    return any(other.name.startswith(prefix) and not other.started for other in failed)
