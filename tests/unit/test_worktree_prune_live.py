"""lib/worktree_prune_live.py over real git repositories in a temp folder; gh, lsof and the ledger faked."""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import time
import unittest
import unittest.mock
from collections.abc import Sequence
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from typing import Any

import findings
import worktree_prune as wp
import worktree_prune_live as live


TODAY = date(2026, 1, 5)
RULES = wp.Rules(("tf-*",), 2.0)


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL
    )
    return done.stdout.strip()


class Fakes:
    """gh's pull requests, lsof's folders and the ledger's decision as a test sets them; real git."""

    def __init__(self) -> None:
        self.prs: list[dict[str, Any]] | None = []
        self.cwds: list[str] = ["/"]  # lsof always lists some process: this one, at least
        self.decision: dict[str, Any] = {}
        self.calls: list[list[str]] = []

    def __call__(self, argv: Sequence[str], cwd: str | None) -> live.Ran:
        argv = list(argv)
        self.calls.append(argv)
        if argv[0] == "gh":
            return live.Ran(0, json.dumps(self.prs)) if self.prs is not None else live.Ran(1, "")
        if argv[0] == "lsof":
            return live.Ran(0, "".join(f"p1\nfcwd\nn{folder}\n" for folder in self.cwds))
        if argv[0] == "bosun":
            return self.ledger(argv[2:])
        return live.run(argv, cwd)

    def ledger(self, args: list[str]) -> live.Ran:
        if args[0] == "decide":
            self.decision = {"id": "decision:2026-01-05/abcd", "state": "open", "fields": {}}
            return live.Ran(0, "decision:2026-01-05/abcd\nrecorded")
        if args[0] == "show":
            return live.Ran(0, json.dumps(self.decision))
        if args[0] == "decisions":  # as decisions.line has it: id [state] subject  options: ...
            if not self.decision:
                return live.Ran(0, "")
            decision = self.decision
            return live.Ran(0, f"{decision['id']} [{decision['state']}] {wp.SUBJECT}  options: ...\n")
        if args[0] == "transition":
            self.decision["state"] = args[2]
            return live.Ran(0, "ok")
        return live.Ran(2, "")


class WorktreesCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(os.path.realpath(tmp.name))
        origin, self.repo = root / "origin.git", root / "acme"
        self.folder = root / "acme.worktrees"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(origin), str(self.repo)], check=True, capture_output=True)
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com")):
            git(self.repo, "config", key, value)
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "first")
        git(self.repo, "push", "-q", "origin", "HEAD:main")
        self.fakes = Fakes()
        self.state_dir = root / "state"
        self.world = live.World(
            [(str(self.repo), str(self.folder))], [], RULES, runner=self.fakes, measure=lambda _p: 2 * 10**9
        )
        self.ledger = live.Ledger("bosun", runner=self.fakes)
        self.world.state_dir = self.state_dir

    def branch(self, name: str, state: str = wp.MERGED, pushed: bool = True) -> Path:
        """A worktree on a new branch with one commit, and its pull request in <state>."""
        path = self.folder / name
        git(self.repo, "worktree", "add", "-q", "-b", name, str(path))
        git(path, "commit", "-q", "--allow-empty", "-m", name)
        head = git(path, "rev-parse", "HEAD")
        if pushed:
            git(path, "push", "-q", "origin", f"HEAD:{name}")
        assert self.fakes.prs is not None
        self.fakes.prs.append(
            {
                "number": len(self.fakes.prs) + 1,
                "state": state,
                "headRefName": name,
                "headRefOid": head,
                "isCrossRepository": False,
                "updatedAt": "2026-01-01T00:00:00Z",
            }
        )
        return path

    def detached(self, name: str, days_old: float) -> Path:
        path = self.folder / name
        git(self.repo, "worktree", "add", "-q", "--detach", str(path), "origin/main")
        gitdir = Path(git(path, "rev-parse", "--absolute-git-dir"))
        old = time.time() - days_old * 86400
        for touched in (gitdir / "HEAD", gitdir / "index", path):
            if touched.exists():
                os.utime(touched, (old, old))
        return path

    def verdicts(self) -> dict[str, tuple[bool, str]]:
        self.world.cwds = None
        self.world.kept = None
        return {
            Path(v.worktree.path).name: (v.removable, v.why)
            for v in wp.plan(live.read_all(self.world), RULES)
        }


class ReadTest(WorktreesCase):
    def test_each_rule_read_from_the_real_worktrees(self) -> None:
        self.branch("done")
        self.branch("open", state=wp.OPEN)
        (self.branch("dirty") / "notes.txt").write_text("mine\n")
        ahead = self.branch("ahead")
        git(ahead, "commit", "-q", "--allow-empty", "-m", "after the push")
        busy = self.branch("busy")
        self.fakes.cwds = ["/", str(busy / "sub")]
        self.detached("tf-old", days_old=3)
        self.detached("tf-new", days_old=0.5)
        self.assertEqual(
            self.verdicts(),
            {
                "done": (True, "pull request #1 merged"),
                "open": (False, "open pull request #2"),
                "dirty": (False, "1 uncommitted or untracked file"),
                "ahead": (False, "commits beyond pull request #4's last push"),
                "busy": (False, "a process runs in it"),
                "tf-old": (True, "detached, untouched for 3 days, its commit pushed"),
                "tf-new": (False, "detached, touched 0.5 days ago"),
            },
        )

    def test_the_main_working_tree_and_worktrees_elsewhere_are_never_listed(self) -> None:
        git(self.repo, "worktree", "add", "-q", "-b", "elsewhere", str(self.repo.parent / "elsewhere"))
        self.assertEqual(self.verdicts(), {})

    def test_a_window_set_to_start_in_one_keeps_it(self) -> None:
        path = self.branch("windowed")
        self.world.windows = [("exporter", str(path))]
        self.assertEqual(self.verdicts(), {"windowed": (False, "the window exporter works in it")})

    def test_nothing_can_go_when_gh_or_lsof_fail(self) -> None:
        self.branch("done")
        self.fakes.prs = None
        self.assertEqual(self.verdicts(), {"done": (False, "the pull requests could not be read")})
        self.fakes.prs = []
        self.world.runner = lambda argv, cwd: live.Ran(1, "") if argv[0] == "lsof" else self.fakes(argv, cwd)
        self.assertEqual(self.verdicts(), {"done": (False, "what runs in it could not be read (lsof)")})

    def test_a_locked_worktree_stays(self) -> None:
        path = self.branch("done")
        git(self.repo, "worktree", "lock", str(path))
        self.assertEqual(self.verdicts(), {"done": (False, "locked (git worktree lock)")})


class OfferAndApplyTest(WorktreesCase):
    def offer(self) -> str:
        with redirect_stdout(io.StringIO()):
            return live.offer(self.world, self.ledger, self.state_dir, TODAY, dry_run=False)

    def apply(self) -> str:
        return live.apply(self.world, self.ledger, self.state_dir, TODAY)

    def answer(self, choice: str) -> None:
        self.fakes.decision.update(state="decided", fields={"answer": choice})

    def test_nothing_is_offered_when_nothing_may_go(self) -> None:
        self.branch("open", state=wp.OPEN)
        self.assertEqual(self.offer(), "no worktree may go: nothing to offer")
        self.assertFalse(any(call[:3] == ["bosun", "ledger", "decide"] for call in self.fakes.calls))

    def test_a_dry_run_records_nothing(self) -> None:
        self.branch("done")
        said = live.offer(self.world, self.ledger, self.state_dir, TODAY, dry_run=True)
        self.assertEqual(said, "dry-run: would offer to remove 1 worktree(s) (about 2.0 GB)")
        self.assertFalse((self.state_dir / wp.STATE_FILE).exists())

    def test_remove_takes_only_what_is_still_unchanged_then_applies_the_decision(self) -> None:
        done = self.branch("done")
        moved = self.branch("moved")
        self.assertEqual(
            self.offer(), "decision:2026-01-05/abcd: offered to remove 2 worktree(s) (about 4.0 GB)"
        )
        [decide] = [call for call in self.fakes.calls if call[:3] == ["bosun", "ledger", "decide"]]
        self.assertIn(wp.SUBJECT, decide)
        self.assertEqual(self.offer(), "decision:2026-01-05/abcd is still open: no new offer")
        self.assertEqual(self.apply(), "decision:2026-01-05/abcd waits for your answer")
        git(moved, "commit", "-q", "--allow-empty", "-m", "more work")
        self.answer(wp.REMOVE)
        said = self.apply()
        self.assertFalse(done.exists())
        self.assertTrue(moved.exists())
        self.assertIn("bosun removed 1 worktree; kept 1 that changed since the offer", said)
        self.assertIn("acme.worktrees/moved:", said)
        self.assertEqual(self.fakes.decision["state"], "applied")
        self.assertIn("done", git(self.repo, "branch", "--list", "done"))  # the branch stays
        self.assertEqual(self.apply(), "no offer waits")

    def test_a_decision_the_orchestrator_already_applied_is_still_carried_out_once(self) -> None:
        done = self.branch("done")
        self.offer()
        self.fakes.decision.update(state="applied", fields={"answer": wp.REMOVE})
        self.assertIn("bosun removed 1 worktree", self.apply())
        self.assertFalse(done.exists())
        transitions = [call for call in self.fakes.calls if call[:3] == ["bosun", "ledger", "transition"]]
        self.assertEqual(transitions, [])  # applied already: not moved again

    def test_keep_holds_the_next_offer_for_a_week(self) -> None:
        self.branch("done")
        self.offer()
        self.answer(wp.KEEP)
        self.assertIn("kept; no offer before 2026-01-12", self.apply())
        self.assertTrue((self.folder / "done").exists())
        self.assertEqual(self.offer(), "you kept them: no offer before 2026-01-12")

    def test_an_answer_in_words_removes_nothing_and_ends_the_offer(self) -> None:
        self.branch("done")
        self.offer()
        self.answer("only the old ones")
        self.assertIn("answered in words: nothing removed", self.apply())
        self.assertTrue((self.folder / "done").exists())

    def lose_the_offer(self, answer: str, named: str) -> None:
        """sdrmtt: the decision answered, its offer forgotten by an apply that took the answer for words."""
        self.offer()
        state = json.loads((self.state_dir / wp.STATE_FILE).read_text())
        state["offer"] = None
        (self.state_dir / wp.STATE_FILE).write_text(json.dumps(state))
        details = f"1 worktree is done: remove them to free the space?\n\n- {named}: pull request #1 merged"
        self.fakes.decision.update(state="decided", fields={"answer": answer, "details": details})

    def test_an_answer_whose_offer_was_lost_is_carried_out_the_next_morning(self) -> None:
        done = self.branch("done")
        other = self.branch("other")
        self.lose_the_offer("Remove them (recommended)", "acme.worktrees/done")
        out = io.StringIO()
        with redirect_stdout(out):
            live.offer(self.world, self.ledger, self.state_dir, TODAY, dry_run=False)
        self.assertFalse(done.exists())
        self.assertTrue(other.exists())  # not named in that offer: offered anew, never removed unasked
        self.assertIn(
            "decision:2026-01-05/abcd (answered, its offer lost before): bosun removed 1", out.getvalue()
        )
        [applied] = [call for call in self.fakes.calls if call[:3] == ["bosun", "ledger", "transition"]]
        self.assertEqual(applied[3:5], ["decision:2026-01-05/abcd", "applied"])
        self.assertTrue(applied[6].startswith("carried out late: bosun removed 1 worktree"))

    def test_a_lost_answer_in_words_removes_nothing(self) -> None:
        done = self.branch("done")
        self.lose_the_offer("only the old ones", "acme.worktrees/done")
        with redirect_stdout(io.StringIO()):
            live.offer(self.world, self.ledger, self.state_dir, TODAY, dry_run=False)
        self.assertTrue(done.exists())

    def test_a_lost_answer_leaves_what_changed_since(self) -> None:
        done = self.branch("done")
        self.lose_the_offer("Remove them", "acme.worktrees/done")
        (done / "notes.txt").write_text("new work\n")
        out = io.StringIO()
        with redirect_stdout(out):
            live.offer(self.world, self.ledger, self.state_dir, TODAY, dry_run=False)
        self.assertTrue(done.exists())
        self.assertIn("bosun removed 0 worktrees; kept 1", out.getvalue())

    def test_apply_leaves_it_for_next_time_while_another_run_holds_the_lock(self) -> None:
        self.branch("done")
        self.offer()
        with live.locked_state(self.state_dir):
            said = live.apply(self.world, self.ledger, self.state_dir, TODAY, wait=False)
        self.assertEqual(said, "another bosun worktrees runs: next time")


class AutoRemoveTest(OfferAndApplyTest):
    """BOSUN_WORKTREE_PRUNE_AUTO=1: the morning run removes what may go itself, same rules, no decision."""

    def auto(self, dry_run: bool = False) -> tuple[str, str]:
        out = io.StringIO()
        with redirect_stdout(out):
            said = live.offer(self.world, self.ledger, self.state_dir, TODAY, dry_run=dry_run, auto=True)
        return said, out.getvalue()

    def decides(self) -> list[list[str]]:
        return [call for call in self.fakes.calls if call[:3] == ["bosun", "ledger", "decide"]]

    def test_removes_what_may_go_and_says_each_one_with_no_decision(self) -> None:
        done = self.branch("done")
        closed = self.branch("closed", state=wp.CLOSED)
        still_open = self.branch("still-open", state=wp.OPEN)
        said, _ = self.auto()
        self.assertFalse(done.exists())
        self.assertFalse(closed.exists())
        self.assertTrue(still_open.exists())
        self.assertEqual(self.decides(), [])
        lines = said.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith("removed (without asking, BOSUN_WORKTREE_PRUNE_AUTO=1): "))
        self.assertTrue(any(line.endswith("acme.worktrees/done") for line in lines))
        self.assertEqual(lines[-1], "removed 2 worktrees (about 4.0 GB)")
        self.assertIn("done", git(self.repo, "branch", "--list", "done"))  # the branch stays
        state = json.loads((self.state_dir / wp.STATE_FILE).read_text())
        self.assertEqual(len(state["last"]["removed"]), 2)

    def test_a_worktree_with_uncommitted_work_or_a_process_stays(self) -> None:
        dirty = self.branch("dirty")
        (dirty / "notes.txt").write_text("work in progress\n")
        busy = self.branch("busy")
        self.fakes.cwds.append(str(busy))
        said, _ = self.auto()
        self.assertTrue(dirty.exists())
        self.assertTrue(busy.exists())
        self.assertEqual(said, "no worktree may go: nothing to remove")

    def test_one_that_changed_after_the_look_stays_and_is_said(self) -> None:
        moved = self.branch("moved")
        real_read_all = live.read_all
        looks = []

        def read_then_move(world: live.World) -> list[wp.Worktree]:
            looks.append(1)
            found = real_read_all(world)
            if len(looks) == 1:  # a commit lands between the look and the removal's own check
                git(moved, "commit", "-q", "--allow-empty", "-m", "more work")
            return found

        with unittest.mock.patch.object(live, "read_all", read_then_move):
            said, _ = self.auto()
        self.assertTrue(moved.exists())
        self.assertIn("kept, changed since bosun looked: ", said)
        self.assertTrue(said.endswith("removed 0 worktrees; kept 1"))

    def test_a_dry_run_says_what_it_would_remove_and_removes_nothing(self) -> None:
        done = self.branch("done")
        said, _ = self.auto(dry_run=True)
        self.assertEqual(said, "dry-run: would remove without asking 1 worktree(s) (about 2.0 GB)")
        self.assertTrue(done.exists())

    def test_an_open_offer_is_dropped_first(self) -> None:
        done = self.branch("done")
        self.offer()
        said, out = self.auto()
        self.assertEqual(self.fakes.decision["state"], "dropped")
        self.assertIn("dropped decision:2026-01-05/abcd: ", out)
        self.assertFalse(done.exists())
        self.assertIn("removed 1 worktree", said)
        self.assertEqual(self.apply(), "no offer waits")

    def test_an_answered_offer_is_carried_out_as_answered(self) -> None:
        done = self.branch("done")
        self.offer()
        self.answer(wp.KEEP)
        said, out = self.auto()
        self.assertIn("kept; no offer before 2026-01-12", out)
        self.assertEqual(said, "you kept them: no offer before 2026-01-12")
        self.assertTrue(done.exists())


class KeptFindingsTest(OfferAndApplyTest):
    """A worktree held only by files bosun keeps a copy of (lib/findings.py) may go, and they go with it."""

    def keep(self, path: Path) -> Path:
        kept = findings.kept_results(
            self.state_dir, "task:2026-01-05/ab12cd", [str(path)], path.parent, path.parent
        )
        return Path(kept.results[0])

    def test_a_file_with_a_copy_does_not_hold_the_worktree_and_goes_with_it(self) -> None:
        done = self.branch("done")
        (done / "findings-ab12cd.md").write_text("what I found\n")
        self.assertEqual(self.verdicts()["done"], (False, "1 uncommitted or untracked file"))
        copy = self.keep(done / "findings-ab12cd.md")
        self.assertEqual(
            self.verdicts()["done"],
            (True, "pull request #1 merged; 1 file bosun keeps a copy of goes with it"),
        )
        self.offer()
        self.answer(wp.REMOVE)
        self.assertIn("bosun removed 1 worktree", self.apply())
        self.assertFalse(done.exists())
        self.assertEqual(copy.read_text(), "what I found\n")

    def test_any_other_file_still_holds_it(self) -> None:
        done = self.branch("done")
        (done / "findings-ab12cd.md").write_text("what I found\n")
        self.keep(done / "findings-ab12cd.md")
        (done / "notes.md").write_text("not reported\n")
        self.assertEqual(self.verdicts()["done"], (False, "1 uncommitted or untracked file"))

    def test_a_file_changed_after_its_copy_holds_it_again(self) -> None:
        done = self.branch("done")
        (done / "findings-ab12cd.md").write_text("what I found\n")
        self.keep(done / "findings-ab12cd.md")
        self.offer()
        (done / "findings-ab12cd.md").write_text("what I found, and more\n")
        self.answer(wp.REMOVE)
        self.world.kept = None
        said = self.apply()
        self.assertIn("kept 1 that changed since the offer", said)
        self.assertEqual((done / "findings-ab12cd.md").read_text(), "what I found, and more\n")

    def test_discarding_compares_each_file_with_its_copy_again(self) -> None:
        done = self.branch("done")
        (done / "findings-ab12cd.md").write_text("what I found\n")
        self.keep(done / "findings-ab12cd.md")
        [verdict] = [v for v in wp.plan(live.read_all(self.world), RULES) if v.removable]
        (done / "findings-ab12cd.md").write_text("changed under us\n")
        self.assertEqual(
            live.discard_kept(self.world, verdict), "findings-ab12cd.md changed since bosun kept its copy"
        )
        self.assertTrue((done / "findings-ab12cd.md").exists())

    def test_the_offer_first_keeps_what_reports_named(self) -> None:
        self.offer()
        self.assertIn(["bosun", "ledger", "keep-findings"], self.fakes.calls)

    def test_removing_without_asking_keeps_the_copy(self) -> None:
        done = self.branch("done")
        (done / "findings-ab12cd.md").write_text("what I found\n")
        copy = self.keep(done / "findings-ab12cd.md")
        with redirect_stdout(io.StringIO()):
            said = live.offer(self.world, self.ledger, self.state_dir, TODAY, dry_run=False, auto=True)
        self.assertIn("removed 1 worktree", said)
        self.assertFalse(done.exists())
        self.assertEqual(copy.read_text(), "what I found\n")


class StatusEntriesTest(unittest.TestCase):
    def test_a_rename_s_origin_is_no_entry_of_its_own(self) -> None:
        out = "R  new.md\0old.md\0?? findings.md\0 M lib/a.py\0?? build/\0"
        self.assertEqual(
            live.status_entries(out),
            [("R ", "new.md"), ("??", "findings.md"), (" M", "lib/a.py"), ("??", "build/")],
        )


if __name__ == "__main__":
    unittest.main()
