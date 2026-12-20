"""Which of the repo windows' worktrees are done and may go, and the one decision that offers to remove them
(`bosun worktrees`, docs/commands.md; the morning run's offer, docs/day.md). Pure: the rules over what
lib/worktree_prune_live.py read of each worktree, the decision's words, and what an answer means.

A worktree in a repo window's worktrees folder (`<repo>.worktrees/`, lib/common.sh's worktrees_folder) may go
when nothing in it would be lost and nobody works in it:
- on a branch: its newest pull request is merged or closed (an open one keeps it), it has no uncommitted or
  untracked file, its HEAD is the pull request's last push or behind it (no commit only this clone has), and
  no process runs in it (a window, a shell, a server) and no window is set to start there;
- detached (a build's checkout): named like one of BOSUN_WORKTREE_PRUNE_DETACHED's globs, untouched for
  BOSUN_WORKTREE_PRUNE_DETACHED_DAYS, its commit on a remote branch, clean and with nothing running in it.
A locked worktree (`git worktree lock`) always stays. Whatever could not be read keeps the worktree: a rule
that cannot be checked never removes one. Removing is `git worktree remove` without --force, which keeps the
branch and itself refuses a worktree with changes; the rules are checked again just before it.

With BOSUN_WORKTREE_PRUNE_AUTO=1 the morning run removes them itself, by the same rules and the same check
just before, and records no decision: the log says each one it removed and each it kept (AUTO_*)."""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import decisions


SUBJECT = "Remove the worktrees bosun found finished?"
REMOVE = "Remove them"
KEEP = "Keep them for now"
KEEP_DAYS = 7  # after "Keep them for now", no offer for this many days
DETAILS_MAX = 3900  # under the ledger's 4,000 characters for --details
STATE_FILE = "worktree-prune.json"
LOCK_FILE = "worktree-prune.lock"
MERGED, CLOSED, OPEN = "MERGED", "CLOSED", "OPEN"

# BOSUN_WORKTREE_PRUNE_AUTO=1: removed without a decision. An offer still open then is dropped with this note.
AUTO_SETTING = "BOSUN_WORKTREE_PRUNE_AUTO=1"
AUTO_DROPPED = f"bosun removes the worktrees that are done without asking now ({AUTO_SETTING})"

# What an answer to the offer means.
WAIT, DO_REMOVE, DO_KEEP, FORGET = "wait", "remove", "keep", "forget"


@dataclass(frozen=True)
class PullRequest:
    number: int
    state: str  # OPEN, MERGED or CLOSED, as gh says
    head_oid: str  # its last push


@dataclass(frozen=True)
class Worktree:
    """What was read of one worktree; None where it could not be read."""

    path: str
    repo: str  # the repository's main working tree
    head: str
    branch: str | None  # None: detached
    locked: bool = False
    changed: int | None = None  # uncommitted or untracked files, but for those in kept
    kept: tuple[str, ...] = ()  # untracked files whose copy bosun keeps (lib/findings.py): they go with it
    busy: str | None = None  # why someone works in it ("a process runs in it", a window), or None
    pr: PullRequest | None = None
    prs_read: bool = True  # whether the repository's pull requests could be read at all
    past_pr: bool | None = None  # its HEAD has commits beyond the pull request's last push
    on_remote: bool | None = None  # detached: its commit is on a remote branch
    idle_days: float | None = None  # detached: days since its HEAD or index last changed

    @property
    def name(self) -> str:
        return Path(self.path).name

    @property
    def shown(self) -> str:
        """<repo>.worktrees/<name>, as the folder shows it."""
        return f"{Path(self.path).parent.name}/{self.name}"


@dataclass(frozen=True)
class Rules:
    detached_globs: tuple[str, ...]
    detached_days: float

    @classmethod
    def from_settings(cls, globs: str, days: str) -> Rules:
        try:
            limit = float(days)
        except ValueError:
            limit = 2.0
        return cls(tuple(globs.split()), limit)


@dataclass(frozen=True)
class Verdict:
    worktree: Worktree
    removable: bool
    why: str  # why it may go, or why it stays


def files_text(count: int) -> str:
    return f"{count} uncommitted or untracked file{'s' if count != 1 else ''}"


def kept_for_use(worktree: Worktree) -> str | None:
    """Why it stays whatever kind it is: locked, in use, or with changes (or those unreadable)."""
    if worktree.locked:
        return "locked (git worktree lock)"
    if worktree.busy:
        return worktree.busy
    if worktree.changed is None:
        return "its status could not be read"
    if worktree.changed:
        return files_text(worktree.changed)
    return None


def branch_verdict(worktree: Worktree) -> Verdict:
    pr = worktree.pr
    if not worktree.prs_read:
        return Verdict(worktree, False, "the pull requests could not be read")
    if pr is None:
        return Verdict(worktree, False, "no pull request")
    if pr.state == OPEN:
        return Verdict(worktree, False, f"open pull request #{pr.number}")
    if worktree.past_pr is None:
        return Verdict(worktree, False, f"whether it has commits beyond #{pr.number}'s last push is unknown")
    if worktree.past_pr:
        return Verdict(worktree, False, f"commits beyond pull request #{pr.number}'s last push")
    return Verdict(worktree, True, f"pull request #{pr.number} {pr.state.lower()}")


def detached_verdict(worktree: Worktree, rules: Rules) -> Verdict:
    if not any(fnmatch.fnmatchcase(worktree.name, glob) for glob in rules.detached_globs):
        return Verdict(worktree, False, "detached, not named like BOSUN_WORKTREE_PRUNE_DETACHED")
    if worktree.idle_days is None:
        return Verdict(worktree, False, "detached, its age could not be read")
    if worktree.idle_days < rules.detached_days:
        return Verdict(worktree, False, f"detached, touched {worktree.idle_days:.1f} days ago")
    if not worktree.on_remote:
        return Verdict(worktree, False, "detached, its commit is on no remote branch")
    return Verdict(
        worktree, True, f"detached, untouched for {worktree.idle_days:.0f} days, its commit pushed"
    )


def kept_text(count: int) -> str:
    many = count != 1
    return f"{count} file{'s' if many else ''} bosun keeps a copy of go{'' if many else 'es'} with it"


def judge(worktree: Worktree, rules: Rules) -> Verdict:
    """Whether <worktree> may go, and why or why not."""
    if why := kept_for_use(worktree):
        return Verdict(worktree, False, why)
    verdict = detached_verdict(worktree, rules) if worktree.branch is None else branch_verdict(worktree)
    if verdict.removable and worktree.kept:
        return replace(verdict, why=f"{verdict.why}; {kept_text(len(worktree.kept))}")
    return verdict


def plan(worktrees: Iterable[Worktree], rules: Rules) -> list[Verdict]:
    """Each worktree's verdict, the removable ones first, each group by path."""
    verdicts = [judge(worktree, rules) for worktree in worktrees]
    return sorted(verdicts, key=lambda v: (not v.removable, v.worktree.path))


def listing(verdicts: Sequence[Verdict]) -> str:
    """`bosun worktrees`' text: what may go and why, then what stays and why."""
    if not verdicts:
        return "no worktrees in the windows' worktrees folders"
    removable = [v for v in verdicts if v.removable]
    kept = [v for v in verdicts if not v.removable]
    lines = [f"may go ({len(removable)}):"] + [f"  {v.worktree.shown}: {v.why}" for v in removable]
    lines += [f"stays ({len(kept)}):"] + [f"  {v.worktree.shown}: {v.why}" for v in kept]
    return "\n".join(lines)


def as_json(verdicts: Sequence[Verdict]) -> list[dict[str, Any]]:
    return [
        {
            "path": v.worktree.path,
            "repo": v.worktree.repo,
            "branch": v.worktree.branch,
            "head": v.worktree.head,
            "removable": v.removable,
            "why": v.why,
            "kept": list(v.worktree.kept),
        }
        for v in verdicts
    ]


def details(removable: Sequence[Verdict], size: str) -> str:
    """The decision's details: its first line (the phone's card) says how many and how much, then each one,
    cut to fit with how many more there are."""
    count = len(removable)
    first = (
        f"{count} worktree{'s are' if count != 1 else ' is'} done{f' ({size})' if size else ''}: "
        "remove them to free the space?"
    )
    tail = [
        "",
        (
            f"{REMOVE}: bosun removes them itself soon after your answer, each checked again first (git "
            "worktree remove, never --force; their branches stay). Nothing to hand over."
        ),
        f"{KEEP}: nothing is removed, and no offer for {KEEP_DAYS} days.",
    ]
    lines = [first, ""]
    budget = DETAILS_MAX - sum(len(line) + 1 for line in [first, "", *tail]) - 60
    for index, verdict in enumerate(removable):
        line = f"- {verdict.worktree.shown}: {verdict.why}"
        if budget - len(line) - 1 < 0:
            lines.append(f"- and {count - index} more (bosun worktrees lists them)")
            break
        lines.append(line)
        budget -= len(line) + 1
    return "\n".join(lines + tail)


def answer_action(state: str, answer: str) -> str:
    """What an offer's decision, in <state> with <answer>, asks bosun to do: wait while open, remove or keep
    on the options, and forget the offer when it was dropped or answered in words (which the orchestrator
    reads)."""
    if state == decisions.OPEN:
        return WAIT
    if state in (decisions.DECIDED, decisions.APPLIED):
        # As the option it names: one recorded before `ledger decided` did so kept "(recommended)".
        chosen = decisions.as_option(answer, (REMOVE, KEEP))
        if chosen == REMOVE:
            return DO_REMOVE
        if chosen == KEEP:
            return DO_KEEP
    return FORGET


def lost_offers(listing: str) -> list[str]:
    """The offers `bosun ledger decisions` lists as answered and not yet carried out. Each one the state no
    longer holds lost its answer: before `ledger decided` took the option itself, an answer copied as "Remove
    them (recommended)" was read as words, and its offer forgotten."""
    marked = f" [{decisions.DECIDED}] {SUBJECT}"
    return [line.split(" ", 1)[0] for line in listing.splitlines() if marked in line]


def answered_names(details: str) -> set[str]:
    """The worktrees an offer's details named (`- <shown>: <why>`): a lost answer removes only those."""
    return {
        line[2:].split(": ", 1)[0] for line in details.splitlines() if line.startswith("- ") and ": " in line
    }


def split_named(named: Iterable[str], verdicts: Sequence[Verdict]) -> tuple[list[Verdict], list[str]]:
    """Of the worktrees <named>, those that may go now, and why each other one stays."""
    by_name = {v.worktree.shown: v for v in verdicts}
    going: list[Verdict] = []
    staying: list[str] = []
    for name in sorted(named):
        verdict = by_name.get(name)
        if verdict is not None and verdict.removable:
            going.append(verdict)
        else:
            staying.append(f"{name}: {verdict.why if verdict else 'no longer there'}")
    return going, staying


def offered(verdicts: Sequence[Verdict]) -> list[dict[str, str]]:
    """What the state file keeps of an offer's worktrees: what is removed later is these, unchanged."""
    return [{"path": v.worktree.path, "repo": v.worktree.repo, "head": v.worktree.head} for v in verdicts]


def nothing_text(auto: bool) -> str:
    return f"no worktree may go: nothing to {'remove' if auto else 'offer'}"


def dry_run_text(count: int, size: str, auto: bool) -> str:
    how = "remove without asking" if auto else "offer to remove"
    return f"dry-run: would {how} {count} worktree(s) ({size or 'size unknown'})"


def auto_report(removed: Sequence[str], kept: Sequence[str], size: str) -> str:
    """What the morning run removed without asking, for its log: one line per worktree, then the count."""
    lines = [f"removed (without asking, {AUTO_SETTING}): {shown}" for shown in removed]
    lines += [f"kept, changed since bosun looked: {why}" for why in kept]
    count = len(removed)
    summary = f"removed {count} worktree{'s' if count != 1 else ''}{f' ({size})' if size and count else ''}"
    return "\n".join([*lines, summary + (f"; kept {len(kept)}" if kept else "")])


def still_removable(entry: Mapping[str, str], verdict: Verdict | None) -> str | None:
    """Why an offered worktree no longer goes (it moved on, or a rule now keeps it), or None."""
    if verdict is None:
        return "no longer there"
    if verdict.worktree.head != entry.get("head"):
        return "its HEAD moved since the offer"
    return None if verdict.removable else verdict.why
