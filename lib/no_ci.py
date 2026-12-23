"""Whether a pull request gets no checks at all, as in a repository without CI (pure).

An empty list of checks does not say so by itself. GitHub lists a push's checks a little after the push, and
it runs none of a repository's workflows on a pull request that conflicts with its base. So a pull request
gets none when GitHub lists none, says it can merge it, and has had NO_CHECKS_GRACE to list one. `bosun
pr-wait` counts that from the start of its wait. The guard, which looks once, counts it from the later of the
window's report (`ledger report --ci none`, made after its push) and the head commit's time, before a
pre-approval may take that report as ready (approvals.pre_approval_problem, docs/design/approvals.md section
6). Anything it cannot tell counts as "may have checks".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


NO_CHECKS_GRACE = timedelta(minutes=5)  # how long a PR with no checks listed waits for its first
MERGEABLE = "MERGEABLE"
CONFLICTING = "CONFLICTING"


@dataclass(frozen=True)
class PrChecks:
    """What the guard reads of a PR whose window reported no CI."""

    url: str
    none: bool = False  # GitHub lists no check on its head
    mergeable: str = ""  # MERGEABLE, CONFLICTING or UNKNOWN
    head_at: str = ""  # its newest commit's time
    error: str = ""  # why it could not be read


def time_of(text: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def grace_problem(seen: PrChecks, reported_at: str, moment: datetime) -> str | None:
    """Why GitHub may still list a check of the last push, or None."""
    times = [time_of(reported_at), time_of(seen.head_at)]
    known = [when for when in times if when is not None]
    if len(known) == len(times) and moment - max(known) >= NO_CHECKS_GRACE:
        return None
    minutes = NO_CHECKS_GRACE.total_seconds() / 60
    return (
        f"the report or the head commit is under {minutes:.0f} minutes old, and GitHub may still list its "
        f"checks: run `bosun pr-wait {seen.url} --until ready`, then make this call again"
    )


def problem(seen: PrChecks | None, url: str, reported_at: str, moment: datetime) -> str | None:
    """Why <seen>, the PR at <url> as GitHub has it, does not bear out its window's report of no CI
    (<reported_at>), or None: it gets no checks."""
    if seen is None or seen.url != url:
        return f"bosun did not read {url} on GitHub to see that it has none"
    if seen.error:
        return f"bosun could not read {url} on GitHub to see that it has none ({seen.error})"
    if not seen.none:
        return "GitHub lists checks on it: its window waits for them and reports again with what they show"
    if seen.mergeable == CONFLICTING:
        return (
            "it conflicts with its base, and GitHub runs no checks on such a PR: its window takes the base "
            "in and reports again"
        )
    if seen.mergeable != MERGEABLE:
        return "GitHub has not said yet that it can merge it: make this call again in a minute"
    return grace_problem(seen, reported_at, moment)
