"""`bosun worktrees`: what lib/worktree_prune.py judges, read from git, gh and the processes, the offer the
morning run records as a decision, and its answer carried out (docs/commands.md, docs/day.md).

  list   [--json]     read-only: each worktree of the windows' worktrees folders, whether it may go and why
  offer  [--dry-run]  the morning run's: carry out an answered offer, then, with none open or kept, record one
                      decision offering to remove those that may go (nothing when none may); with --auto
                      (BOSUN_WORKTREE_PRUNE_AUTO=1) no decision: those that may go are removed at once, each
                      checked again first, and an offer still open is dropped
  apply               the check-in loop's: carry out an answered offer, each worktree checked again first

The windows' repositories come from the shell (`--repo <main working tree>=<worktrees folder>`,
lib/common.sh's window_repos) with the windows' folders (`--window <name>=<folder>`); every git, gh, lsof and
du call goes through one `Runner`, which the tests replace. The decision is recorded and read through `bosun
ledger` (`--bosun`), so it goes through the ledger's own checks and its update gate; the offer's state is
$BOSUN_STATE_DIR/worktree-prune.json, under worktree-prune.lock."""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import decisions
import disk_space
import findings
import worktree_prune as wp


GH_LIMIT = 1000  # the pull requests read per repository, newest first
SECONDS_PER_DAY = 86400
NOTE_KEPT = 5  # the kept worktrees an applied note names
NOTE_MAX = 480  # under the ledger's 500 characters for a note


@dataclass(frozen=True)
class Ran:
    code: int
    out: str


Runner = Callable[[Sequence[str], str | None], Ran]


def run(argv: Sequence[str], cwd: str | None = None) -> Ran:
    """A command for its answer: no terminal as its input, its output read whole."""
    try:
        done = subprocess.run(
            list(argv),
            cwd=cwd,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=300,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Ran(127, str(exc))
    return Ran(done.returncode, done.stdout)


@dataclass
class World:
    """Where the worktrees are and how to read them."""

    repos: list[tuple[str, str]]  # (main working tree, worktrees folder)
    windows: list[tuple[str, str]]  # (window, folder)
    rules: wp.Rules
    runner: Runner = run
    now: Callable[[], float] = time.time
    measure: disk_space.Measure = disk_space.folder_bytes
    state_dir: Path | None = None  # bosun's, whose findings folder holds the files reports kept
    cwds: list[str] | None = field(default=None, init=False)  # every process's folder, read once
    kept: list[Path] | None = field(default=None, init=False)  # every copy in the findings folder, read once

    def git(self, cwd: str, *args: str) -> Ran:
        return self.runner(["git", "-C", cwd, "--no-optional-locks", *args], None)


# ---- reading -------------------------------------------------------------------------------------


def real(path: str) -> str:
    return os.path.realpath(path)


def inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def worktree_entries(world: World, top: str) -> list[dict[str, str]]:
    """`git worktree list --porcelain`'s entries: worktree, HEAD, branch (or detached), locked, prunable."""
    listed = world.git(top, "worktree", "list", "--porcelain")
    if listed.code != 0:
        return []
    entries: list[dict[str, str]] = []
    for block in listed.out.strip().split("\n\n"):
        entry: dict[str, str] = {}
        for line in block.splitlines():
            key, _, value = line.partition(" ")
            entry[key] = value
        if "worktree" in entry:
            entries.append(entry)
    return entries


def pull_requests(world: World, top: str) -> dict[str, wp.PullRequest] | None:
    """Each branch's newest pull request from this repository (an open one first), or None when gh failed."""
    listed = world.runner(
        [
            "gh",
            "pr",
            "list",
            "--state",
            "all",
            "--limit",
            str(GH_LIMIT),
            "--json",
            "number,state,headRefName,headRefOid,isCrossRepository,updatedAt",
        ],
        top,
    )
    try:
        prs = json.loads(listed.out) if listed.code == 0 else None
    except json.JSONDecodeError:
        prs = None
    return newest_by_branch(prs) if isinstance(prs, list) else None


def newest_by_branch(prs: list[Any]) -> dict[str, wp.PullRequest]:
    """gh's pull requests, the one to judge each branch by: an open one first, then the newest; none from a
    fork, whose branch name is no branch of ours."""
    chosen: dict[str, tuple[tuple[bool, str], wp.PullRequest]] = {}
    for branch, rank, found in filter(None, map(ranked, prs)):
        if branch not in chosen or rank > chosen[branch][0]:
            chosen[branch] = (rank, found)
    return {branch: pr for branch, (_rank, pr) in chosen.items()}


def ranked(pr: Any) -> tuple[str, tuple[bool, str], wp.PullRequest] | None:
    """One of gh's pull requests as (its branch, its rank, it); None for a fork's or a branchless one."""
    if not isinstance(pr, dict) or pr.get("isCrossRepository") or not pr.get("headRefName"):
        return None
    rank = (pr.get("state") == wp.OPEN, str(pr.get("updatedAt") or ""))
    found = wp.PullRequest(int(pr.get("number") or 0), str(pr.get("state")), str(pr.get("headRefOid") or ""))
    return str(pr["headRefName"]), rank, found


def process_folders(world: World) -> list[str] | None:
    """Every process's current folder (lsof), or None when lsof gave nothing: then every worktree counts as
    busy."""
    if world.cwds is None:
        listed = world.runner(["lsof", "-nP", "-a", "-d", "cwd", "-Fn"], None)
        # lsof exits 1 when it could not look at some process (another user's): what it listed still counts.
        folders = [real(line[1:]) for line in listed.out.splitlines() if line.startswith("n/")]
        world.cwds = folders
    return world.cwds or None


def busy(world: World, path: str) -> str | None:
    folders = process_folders(world)
    if folders is None:
        return "what runs in it could not be read (lsof)"
    for name, folder in world.windows:
        if inside(real(folder), path):
            return f"the window {name} works in it"
    if any(inside(folder, path) for folder in folders):
        return "a process runs in it"
    return None


def status_entries(out: str) -> list[tuple[str, str]]:
    """`git status --porcelain -z`'s entries as (status, path): a rename's or copy's origin is no entry."""
    entries: list[tuple[str, str]] = []
    fields = iter(out.split("\0"))
    for item in fields:
        status, name = item[:2], item[3:]
        if not name:
            continue
        entries.append((status, name))
        if item[0] in "RC":
            next(fields, None)
    return entries


def kept_copies(world: World) -> list[Path]:
    if world.kept is None:
        world.kept = list(findings.kept_files(world.state_dir)) if world.state_dir else []
    return world.kept


def kept_file(world: World, path: str, entry: tuple[str, str]) -> str | None:
    """<entry>'s file when it is untracked and bosun keeps a copy of its bytes, else None."""
    status, name = entry
    if status != "??" or name.endswith("/") or world.state_dir is None:
        return None
    file = Path(path, name)
    if file.is_symlink() or not file.is_file():
        return None
    return name if findings.copy_of(world.state_dir, file, kept_copies(world)) else None


def changed_files(world: World, path: str) -> tuple[int | None, tuple[str, ...]]:
    """How many files are uncommitted or untracked (None: unread), but for those bosun keeps a copy of,
    which are the second."""
    status = world.git(path, "status", "--porcelain", "-z", "--untracked-files=normal")
    if status.code != 0:
        return None, ()
    entries = status_entries(status.out)
    kept = tuple(name for entry in entries if (name := kept_file(world, path, entry)))
    return len(entries) - len(kept), kept


def past_pr(world: World, top: str, head: str, pr: wp.PullRequest | None) -> bool | None:
    """Whether HEAD has commits the pull request's last push does not (None: that push is not in this
    clone)."""
    if pr is None or not pr.head_oid:
        return None
    if head == pr.head_oid:
        return False
    code = world.git(top, "merge-base", "--is-ancestor", head, pr.head_oid).code
    return {0: False, 1: True}.get(code)


def on_remote(world: World, top: str, head: str) -> bool | None:
    found = world.git(
        top, "for-each-ref", "--contains", head, "--count=1", "--format=%(refname)", "refs/remotes"
    )
    return bool(found.out.strip()) if found.code == 0 else None


def idle_days(world: World, path: str) -> float | None:
    """Days since the worktree's HEAD or index last changed (its git folder's files), or the folder itself."""
    try:
        pointer = Path(path, ".git").read_text().strip()
    except OSError:
        return None
    if not pointer.startswith("gitdir: "):
        return None
    gitdir = Path(path, pointer.removeprefix("gitdir: "))
    times = []
    for candidate in (gitdir / "HEAD", gitdir / "index", Path(path)):
        with contextlib.suppress(OSError):
            times.append(candidate.stat().st_mtime)
    return (world.now() - max(times)) / SECONDS_PER_DAY if times else None


def read_worktree(
    world: World, top: str, entry: Mapping[str, str], prs: dict[str, wp.PullRequest] | None
) -> wp.Worktree:
    path = real(entry["worktree"])
    head = entry.get("HEAD", "")
    branch = entry["branch"].removeprefix("refs/heads/") if "branch" in entry else None
    worktree = wp.Worktree(path, top, head, branch, locked="locked" in entry, prs_read=prs is not None)
    changed, kept = changed_files(world, path)
    worktree = replace(worktree, busy=busy(world, path), changed=changed, kept=kept)
    if branch is not None:
        pr = (prs or {}).get(branch)
        return replace(worktree, pr=pr, past_pr=past_pr(world, top, head, pr))
    return replace(worktree, on_remote=on_remote(world, top, head), idle_days=idle_days(world, path))


def read_all(world: World) -> list[wp.Worktree]:
    """Every worktree in the windows' worktrees folders (not the main working tree, nor one git calls
    prunable)."""
    worktrees = []
    for top, folder in world.repos:
        entries = [
            entry
            for entry in worktree_entries(world, top)
            if "prunable" not in entry
            and inside(real(entry["worktree"]), real(folder))
            and real(entry["worktree"]) != real(folder)
        ]
        if not entries:
            continue
        prs = pull_requests(world, top) if any("branch" in entry for entry in entries) else {}
        worktrees += [read_worktree(world, real(top), entry, prs) for entry in entries]
    return worktrees


# ---- the offer's state ---------------------------------------------------------------------------


class Busy(Exception):
    """Another bosun worktrees holds the offer's lock."""


@contextlib.contextmanager
def locked_state(state_dir: Path, wait: bool = True) -> Iterator[dict[str, Any]]:
    """The offer's state, read and written under its lock: the morning run and the check-in loop may meet.
    Without <wait>, Busy when another holds it."""
    state_dir.mkdir(parents=True, exist_ok=True)
    with (state_dir / wp.LOCK_FILE).open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError as exc:
            raise Busy from exc
        path = state_dir / wp.STATE_FILE
        try:
            state = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            state = {}
        state = state if isinstance(state, dict) else {}
        before = json.dumps(state, sort_keys=True)
        yield state
        if json.dumps(state, sort_keys=True) != before:
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(state, indent=2, sort_keys=True))
            tmp.replace(path)


@dataclass(frozen=True)
class Ledger:
    """`bosun ledger`, as the command line has it."""

    bosun: str
    runner: Runner = run

    def call(self, *args: str) -> Ran:
        return self.runner([self.bosun, "ledger", *args], None)

    def item(self, item_id: str) -> dict[str, Any] | None:
        """The ledger item, or None when it could not be read."""
        shown = self.call("show", item_id)
        try:
            item = json.loads(shown.out) if shown.code == 0 else None
        except json.JSONDecodeError:
            return None
        return item if isinstance(item, dict) else None

    def decision(self, decision_id: str) -> tuple[str, str] | None:
        """The decision's state and answer, or None when it could not be read."""
        item = self.item(decision_id)
        if item is None:
            return None
        return str(item.get("state") or ""), str((item.get("fields") or {}).get("answer") or "")


# ---- carrying out an answer ------------------------------------------------------------------------


def remove(world: World, entries: Sequence[Mapping[str, str]]) -> tuple[list[str], list[str]]:
    """The offered worktrees that still may go, removed (`git worktree remove`, never --force), then each
    repository's `git worktree prune`; what was removed, and what stayed and why."""
    current = {v.worktree.path: v for v in wp.plan(read_all(world), world.rules)}
    removed: list[str] = []
    kept: list[str] = []
    repos: set[str] = set()
    for entry in entries:
        verdict = current.get(entry.get("path", ""))
        shown = verdict.worktree.shown if verdict else entry.get("path", "")
        if why := wp.still_removable(entry, verdict):
            kept.append(f"{shown}: {why}")
            continue
        if why := discard_kept(world, verdict):
            kept.append(f"{shown}: {why}")
            continue
        gone = world.git(entry["repo"], "worktree", "remove", entry["path"])
        if gone.code == 0:
            removed.append(shown)
            repos.add(entry["repo"])
        else:
            kept.append(f"{shown}: git worktree remove refused it")
    for repo in sorted(repos):
        world.git(repo, "worktree", "prune")
    return removed, kept


def discard_kept(world: World, verdict: wp.Verdict | None) -> str | None:
    """The files of <verdict>'s worktree that bosun keeps a copy of, deleted so that `git worktree remove`
    (never --force) takes it: each compared with its copy again first. Why it stays when one is not."""
    if verdict is None or world.state_dir is None:
        return None
    for name in verdict.worktree.kept:
        file = Path(verdict.worktree.path, name)
        if findings.copy_of(world.state_dir, file) is None:
            return f"{name} changed since bosun kept its copy"
    for name in verdict.worktree.kept:
        Path(verdict.worktree.path, name).unlink(missing_ok=True)
    return None


def outcome_note(removed: Sequence[str], kept: Sequence[str]) -> str:
    note = f"bosun removed {len(removed)} worktree{'s' if len(removed) != 1 else ''}"
    if kept:
        note += f"; kept {len(kept)} that changed since the offer: " + "; ".join(kept[:NOTE_KEPT])
        note += f" and {len(kept) - NOTE_KEPT} more" if len(kept) > NOTE_KEPT else ""
    return note[:NOTE_MAX]


def apply(world: World, ledger: Ledger, state_dir: Path, today: date, wait: bool = True) -> str:
    """Carry out an answered offer; what happened, in one line. Without <wait>, it leaves it for the next time
    when another run holds the offer's lock."""
    try:
        return carry_out(world, ledger, state_dir, today, wait)
    except Busy:
        return "another bosun worktrees runs: next time"


def carry_out(world: World, ledger: Ledger, state_dir: Path, today: date, wait: bool) -> str:
    with locked_state(state_dir, wait) as state:
        offer = state.get("offer")
        if not isinstance(offer, dict) or not offer.get("decision"):
            return "no offer waits"
        read = ledger.decision(str(offer["decision"]))
        if read is None:
            return f"could not read {offer['decision']}; trying again later"
        decision_state, answer = read
        action = wp.answer_action(decision_state, answer)
        if action == wp.WAIT:
            return f"{offer['decision']} waits for your answer"
        state["offer"] = None
        if action == wp.FORGET:
            return f"{offer['decision']} was dropped or answered in words: nothing removed"
        if action == wp.DO_KEEP:
            state["kept_until"] = (today + timedelta(days=wp.KEEP_DAYS)).isoformat()
            note = f"kept; no offer before {state['kept_until']}"
        else:
            removed, kept = remove(world, offer.get("worktrees") or [])
            state["last"] = {
                "at": datetime.now().isoformat(timespec="seconds"),
                "removed": removed,
                "kept": kept,
            }
            note = outcome_note(removed, kept)
        if decision_state == "decided":
            ledger.call("transition", str(offer["decision"]), "applied", "--note", note)
        return f"{offer['decision']}: {note}"


def no_offer_now(state: Mapping[str, Any], today: date, auto: bool = False) -> str | None:
    """Why no offer is made today: one is open (but for <auto>, which drops it), or you kept them lately."""
    if not auto and isinstance(state.get("offer"), dict):
        return f"{state['offer'].get('decision')} is still open: no new offer"
    if str(state.get("kept_until") or "") > today.isoformat():
        return f"you kept them: no offer before {state['kept_until']}"
    return None


def apply_first(world: World, ledger: Ledger, state_dir: Path, today: date) -> None:
    """An answered offer carried out before the next is made, saying what it did; then any whose answer was
    lost (carry_out_lost)."""
    done = apply(world, ledger, state_dir, today)
    if done != "no offer waits":
        print(done)
    carry_out_lost(world, ledger, state_dir)


def carry_out_lost(world: World, ledger: Ledger, state_dir: Path) -> None:
    """Each earlier offer answered "Remove them" whose state was forgotten (wp.lost_offers), carried out now:
    of the worktrees it named, those the rules still let go are removed, and the decision is applied."""
    with locked_state(state_dir) as state:
        if isinstance(state.get("offer"), dict):
            return  # the state holds an offer: apply carries out its answer
        listed = ledger.call("decisions")
        for decision_id in wp.lost_offers(listed.out) if listed.code == 0 else []:
            if said := carry_out_one_lost(world, ledger, state, decision_id):
                print(said)


def carry_out_one_lost(world: World, ledger: Ledger, state: dict[str, Any], decision_id: str) -> str | None:
    """Lost offer <decision_id> carried out when its answer is "Remove them"; what it did, or None."""
    fields = (ledger.item(decision_id) or {}).get("fields") or {}
    if decisions.as_option(str(fields.get("answer") or ""), (wp.REMOVE, wp.KEEP)) != wp.REMOVE:
        return None  # words, or a Keep: nothing to remove
    named = wp.answered_names(str(fields.get("details") or ""))
    going, staying = wp.split_named(named, wp.plan(read_all(world), world.rules))
    removed, kept = remove(world, wp.offered(going))
    kept += staying
    state["last"] = {"at": datetime.now().isoformat(timespec="seconds"), "removed": removed, "kept": kept}
    note = outcome_note(removed, kept)
    ledger.call("transition", decision_id, decisions.APPLIED, "--note", f"carried out late: {note}")
    return f"{decision_id} (answered, its offer lost before): {note}"


def keep_reported(ledger: Ledger) -> None:
    """A copy kept of each file a report named before reports kept them (`bosun ledger keep-findings`), so
    that a worktree held only by such a file may go; saying what it kept."""
    kept = ledger.call("keep-findings")
    if kept.code != 0:
        print(f"could not keep the files reports named: {kept.out.strip()[:200]}")
    elif not kept.out.startswith("ok:"):
        print(kept.out.strip())


def total_size(world: World, removable: list[wp.Verdict]) -> str:
    """What <removable> take on disk together ("about 4.2 GB"), "" when none could be measured."""
    sizes = [world.measure(Path(v.worktree.path)) for v in removable]
    total = sum(size for size in sizes if size)
    return f"about {disk_space.size_text(total)}" if total else ""


def offer(
    world: World, ledger: Ledger, state_dir: Path, today: date, dry_run: bool, auto: bool = False
) -> str:
    """The morning run's offer: one decision for the worktrees that may go, when none is open or kept. With
    <auto> (BOSUN_WORKTREE_PRUNE_AUTO=1) no decision: they are removed at once (remove_now)."""
    if not dry_run:
        apply_first(world, ledger, state_dir, today)
        keep_reported(ledger)
        world.kept = None  # the copies it made count from here
    with locked_state(state_dir) as state:
        if why := no_offer_now(state, today, auto):
            return why
    # Read without the lock: gh and du take minutes over a big folder, and the check-in loop's apply would
    # wait.
    removable = [v for v in wp.plan(read_all(world), world.rules) if v.removable]
    if not removable:
        return wp.nothing_text(auto)
    size = total_size(world, removable)
    if dry_run:
        return wp.dry_run_text(len(removable), size, auto)
    if auto:
        return remove_now(world, ledger, state_dir, removable, size)
    return record_offer(ledger, state_dir, today, removable, size)


def remove_now(world: World, ledger: Ledger, state_dir: Path, removable: list[wp.Verdict], size: str) -> str:
    """<removable> removed without a decision, under the lock, each checked again first as an answered
    offer's are (remove); an offer still open is dropped first, since it would ask about what is gone. Its
    log lines."""
    with locked_state(state_dir) as state:
        if why := drop_open_offer(ledger, state):
            return why
        removed, kept = remove(world, wp.offered(removable))
        state["last"] = {"at": datetime.now().isoformat(timespec="seconds"), "removed": removed, "kept": kept}
    return wp.auto_report(removed, kept, size)


def drop_open_offer(ledger: Ledger, state: dict[str, Any]) -> str | None:
    """An offer the state holds, dropped when its decision is still open, and forgotten. Why nothing is
    removed now, when it could not be: unread, or answered since apply_first looked (the next apply carries
    it out)."""
    offer = state.get("offer")
    if not isinstance(offer, dict) or not offer.get("decision"):
        return None
    decision_id = str(offer["decision"])
    read = ledger.decision(decision_id)
    if read is None:
        return f"could not read {decision_id}; removing nothing until it is"
    if read[0] != decisions.OPEN:
        return f"{decision_id} was answered: the check-in loop carries it out"
    dropped = ledger.call("transition", decision_id, decisions.DROPPED, "--note", wp.AUTO_DROPPED)
    if dropped.code != 0:
        return f"could not drop {decision_id}: {dropped.out.strip()[:200]}"
    print(f"dropped {decision_id}: {wp.AUTO_DROPPED}")
    state["offer"] = None
    return None


def record_offer(ledger: Ledger, state_dir: Path, today: date, removable: list[wp.Verdict], size: str) -> str:
    """The decision for <removable>, recorded under the lock unless an offer came or was kept meanwhile."""
    with locked_state(state_dir) as state:
        if why := no_offer_now(state, today):
            return why
        made = ledger.call(
            "decide",
            "--subject",
            wp.SUBJECT,
            "--option",
            wp.REMOVE,
            "--option",
            wp.KEEP,
            "--recommend",
            wp.REMOVE,
            "--details",
            wp.details(removable, size),
        )
        decision_id = made.out.split("\n", 1)[0].strip()
        if made.code != 0 or not decision_id.startswith("decision:"):
            return f"could not record the decision: {made.out.strip()[:200]}"
        state["offer"] = {
            "decision": decision_id,
            "at": today.isoformat(),
            "worktrees": wp.offered(removable),
        }
        return f"{decision_id}: offered to remove {len(removable)} worktree(s) ({size or 'size unknown'})"


# ---- the command -----------------------------------------------------------------------------------


def pairs(values: Sequence[str] | None) -> list[tuple[str, str]]:
    found = []
    for value in values or []:
        left, sep, right = value.partition("=")
        if sep and left and right:
            found.append((left, right))
    return found


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bosun worktrees")
    parser.add_argument("command", nargs="?", default="list", choices=("list", "offer", "apply"))
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--auto", action="store_true", help="offer: remove at once, no decision")
    parser.add_argument("--repo", action="append")
    parser.add_argument("--window", action="append")
    parser.add_argument("--state-dir", default="")
    parser.add_argument("--bosun", default="bosun")
    parser.add_argument("--detached", default="")
    parser.add_argument("--detached-days", default="2")
    return parser


def main(argv: Sequence[str]) -> int:
    args = build_parser().parse_args(argv)
    rules = wp.Rules.from_settings(args.detached, args.detached_days)
    world = World(pairs(args.repo), pairs(args.window), rules)
    world.state_dir = Path(args.state_dir) if args.state_dir else None
    if args.command == "list":
        verdicts = wp.plan(read_all(world), rules)
        print(json.dumps(wp.as_json(verdicts), indent=2) if args.json else wp.listing(verdicts))
        return 0
    if not args.state_dir:
        print("bosun worktrees: --state-dir is needed", file=sys.stderr)
        return 2
    ledger = Ledger(args.bosun)
    today = date.today()
    if args.command == "apply":
        print(apply(world, ledger, Path(args.state_dir), today, wait=False))
    else:
        print(offer(world, ledger, Path(args.state_dir), today, args.dry_run, args.auto))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
