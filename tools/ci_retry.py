"""A second try, in the same CI run, for a macOS job that never got a runner (.github/workflows/ci.yml).

GitHub's hosted macOS runners are sometimes too few: a job waits 15 to 26 minutes and is then given up, "The
job was not acquired by Runner of type hosted even after multiple attempts" (cancelled, no runner, not one
step run; a job that needs it sees `abandoned`). The required check it feeds then fails and the merge queue
drops the pull request, though nothing was tested; a nightly run fails the same way and holds the weekly
release. So CI runs each required macOS job once (the smoke shards, `app (macOS)` and `phone (macOS)`), then
`plan` names, from the run's own job listing, the ones that never got a runner; the `again` jobs run those
once more, and the required checks `smoke`, `app` and `phone` (`verdict`) pass when every job passed on its
first try or, never having started, on its second.

Only a job that never started is tried again: no runner and no step. A job that ran and failed, timed out or
was cancelled once it had started stays failed, whatever a second try would say. A listing that cannot be
read tries nothing again, and the check fails, as it did before there was a second try.

    python3 tools/ci_retry.py plan --jobs <the run's jobs, JSON> [--lose <keys>]
    python3 tools/ci_retry.py verdict --first <result> --plan <result> --retry <plan's value> --rest <ok|bad>
        --again <result> --changes <result> --wanted <true|false>

`plan` prints GITHUB_OUTPUT lines: `smoke` (the shards to try again, a JSON list), `smoke_total` (the shards
in all), `smoke_rest` (ok: every shard not tried again passed), `app` and `phone` (true: try it again).
`--lose` (workflow_dispatch's `lose` input, comma-separated `smoke-<K>`, `app`, `phone`) counts those jobs
as never started, whatever they show: they fail at their first step on purpose, so that a run by hand goes
through the second try. Runs on the runner's own python3 (standard library only). `verdict` exits 0 when the
check passes, 1 when not, and says why in one line.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any


SMOKE = re.compile(r"^smoke \((\d+) of (\d+)\)$")  # a shard's first try; its second is "..., again"
SINGLE = {"app (macOS)": "app", "phone (macOS)": "phone"}
FAILED = ("cancelled", "failure")  # how a job that never got a runner concludes (cancelled, so far)


@dataclass(frozen=True)
class Job:
    """One of the run's jobs, as much of it as the plan reads."""

    name: str
    conclusion: str
    runner: str
    steps: int

    @classmethod
    def of(cls, raw: Mapping[str, Any]) -> Job:
        return cls(
            name=str(raw.get("name") or ""),
            conclusion=str(raw.get("conclusion") or ""),
            runner=str(raw.get("runner_name") or ""),
            steps=len(raw.get("steps") or []),
        )

    def never_started(self) -> bool:
        """Given up before a runner took it: nothing of it ran, so trying it again hides no failure."""
        return self.conclusion in FAILED and not self.runner and self.steps == 0


@dataclass(frozen=True)
class Plan:
    smoke: tuple[int, ...]
    smoke_total: int
    smoke_rest_ok: bool
    app: bool
    phone: bool

    def output(self) -> str:
        return "".join(
            f"{key}={value}\n"
            for key, value in (
                ("smoke", json.dumps(list(self.smoke))),
                ("smoke_total", str(self.smoke_total)),
                ("smoke_rest", "ok" if self.smoke_rest_ok else "bad"),
                ("app", _bool(self.app)),
                ("phone", _bool(self.phone)),
            )
        )


def _bool(value: bool) -> str:
    return "true" if value else "false"


def _shards(jobs: Sequence[Job], lost: set[str]) -> tuple[tuple[int, ...], int, bool]:
    """The shards to try again, the shards in all, and whether every other shard passed."""
    retry: list[int] = []
    totals: set[int] = set()
    rest_ok = True
    for job in jobs:
        shard = SMOKE.match(job.name)
        if not shard:
            continue
        number = int(shard.group(1))
        totals.add(int(shard.group(2)))
        if f"smoke-{number}" in lost or job.never_started():
            retry.append(number)
        elif job.conclusion != "success":
            rest_ok = False
    # One matrix, one total: shards that disagree are not a listing this understands: nothing is tried again.
    if len(totals) > 1:
        return (), 0, False
    return tuple(sorted(retry)), totals.pop() if totals else 0, rest_ok


def plan(jobs: Iterable[Mapping[str, Any]], lose: Iterable[str] = ()) -> Plan:
    """Which first tries never started (or are counted so by `lose`), and whether the other shards passed."""
    lost = {key.strip() for key in lose if key.strip()}
    listed = [Job.of(raw) for raw in jobs]
    single = dict.fromkeys(SINGLE.values(), False)
    for job in listed:
        if job.name in SINGLE:
            key = SINGLE[job.name]
            single[key] = key in lost or job.never_started()
    smoke, total, rest_ok = _shards(listed, lost)
    return Plan(smoke, total, rest_ok, single["app"], single["phone"])


@dataclass(frozen=True)
class Results:
    """What the required check sees: its first try, the plan, the second try, and whether there was work."""

    first: str
    plan: str
    retry: str
    rest: str
    again: str
    changes: str
    wanted: str


def _retried(value: str) -> bool:
    if value == "true":
        return True
    try:
        return bool(json.loads(value)) if value.startswith("[") else False
    except json.JSONDecodeError:
        return False


def _second_try(results: Results) -> tuple[bool, str]:
    """A first try that did not pass: whether a second, the first never having started, makes up for it."""
    if results.plan != "success":
        return False, f"its first try concluded {results.first}, and the plan for a second {results.plan}"
    if not _retried(results.retry):
        return False, f"its first try concluded {results.first} after it started: not tried again"
    if results.rest != "ok":
        return False, "a shard that started on its first try failed"
    if results.again == "success":
        return True, "passed on its second try (its first never got a runner)"
    return False, f"its first try never got a runner, and its second concluded {results.again or 'nothing'}"


def verdict(results: Results) -> tuple[bool, str]:
    """Whether the required check passes, and why, in one line."""
    if results.first == "success":
        return True, "passed on its first try"
    if results.first != "skipped":
        return _second_try(results)
    if results.changes == "success" and results.wanted == "false":
        return True, "the change reaches nothing it checks: nothing to run"
    return False, f"skipped, but `changes` concluded {results.changes or 'nothing'} (wanted={results.wanted})"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    plan_args = commands.add_parser("plan")
    plan_args.add_argument("--jobs", required=True, help="the run's jobs as GitHub's API lists them (JSON)")
    plan_args.add_argument("--lose", default="", help="comma-separated keys counted as never started")
    verdict_args = commands.add_parser("verdict")
    for field in Results.__dataclass_fields__:
        verdict_args.add_argument(f"--{field}", default="")
    args = parser.parse_args(argv)
    if args.command == "plan":
        with open(args.jobs, encoding="utf-8") as listing:
            jobs = json.load(listing).get("jobs", [])
        sys.stdout.write(plan(jobs, args.lose.split(",")).output())
        return 0
    passed, why = verdict(Results(**{field: getattr(args, field) for field in Results.__dataclass_fields__}))
    print(why)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
