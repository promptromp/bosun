"""Unit tests for lib/delegate.py: task files, rendering and kind checks."""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agent_state
import delegate
import delegate_attach
import knowledge
import knowledge_query
import ledger
import workstreams
from knowledge_model import KnowledgeError


REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "tests" / "fixtures" / "knowledge" / "acme-import.jsonl"
TASK = """---
title: Do a thing
kinds: mention
may: do it
never: post
followup: nothing
---
Do the thing.
"""


_STATE = tempfile.TemporaryDirectory()
_STATE_ENV = mock.patch.dict("os.environ", {"BOSUN_STATE_DIR": _STATE.name})


def setUpModule() -> None:
    """Every test reads a scratch state folder (a hand-over looks for the items' phone photos there), never
    the real one; a test that needs its own sets it over this."""
    _STATE_ENV.start()


def tearDownModule() -> None:
    _STATE_ENV.stop()
    _STATE.cleanup()


def args(**overrides: object) -> argparse.Namespace:
    values: dict[str, object] = {
        "id": ["slack:C1/1"],
        "link": None,
        "requester": None,
        "ask": "the ask",
        "details": None,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


class TaskFileTest(unittest.TestCase):
    def write(self, text: str) -> Path:
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as tmp:
            tmp.write(text)
        self.addCleanup(Path(tmp.name).unlink)
        return Path(tmp.name)

    def test_parses_front_matter_and_body(self) -> None:
        task = delegate.parse_task_file(self.write(TASK))
        self.assertEqual(task["title"], "Do a thing")
        self.assertEqual(task["body"], "Do the thing.")

    def test_rejects_missing_front_matter_fields_and_body(self) -> None:
        with self.assertRaisesRegex(delegate.DelegateError, "missing front matter"):
            delegate.parse_task_file(self.write("no front matter"))
        with self.assertRaisesRegex(delegate.DelegateError, "missing followup"):
            delegate.parse_task_file(self.write(TASK.replace("followup: nothing\n", "")))
        with self.assertRaisesRegex(delegate.DelegateError, "missing body"):
            delegate.parse_task_file(self.write(TASK.replace("Do the thing.\n", "")))

    def test_the_repo_task_files_are_valid(self) -> None:
        types = delegate.load_task_types()
        self.assertEqual(set(types), {"review", "fix-my-pr", "new-work", "investigate"})
        self.assertEqual(len(delegate.list_types(types, markdown=True).splitlines()), len(types))

    def test_every_ledger_step_in_a_repo_task_file_is_a_valid_transition(self) -> None:
        """What a task file tells the repo session to record (a transition, or a report's --state) is a move
        each kind it takes allows from some state; outcomes are reports, never notes."""
        paths = sorted((REPO / "orchestrator" / "tasks").glob("[!_]*.md"))
        self.assertTrue(paths)
        for path in paths:
            text = path.read_text()
            declared = re.search(r"^kinds: (.+)$", text, re.MULTILINE)
            self.assertIsNotNone(declared, path.name)
            assert declared is not None
            kinds = list(ledger.KINDS) if declared.group(1).split() == ["any"] else declared.group(1).split()
            self.assertEqual([kind for kind in kinds if kind not in ledger.KINDS], [], path.name)
            self.assertNotIn("ledger note", text, f"{path.name}: report outcomes with ledger report")
            steps = re.findall(r"bosun ledger transition \S+ (\S+)", text)
            steps += re.findall(r"bosun ledger report \S+ --state (\S+)", text)
            for state, kind in ((state, kind) for state in steps for kind in kinds):
                with self.subTest(task=path.name, kind=kind, state=state):
                    moves = ledger.KINDS[kind]["transitions"]
                    self.assertTrue(any(state in ledger.allowed_targets(kind, s) for s in moves))


class SiteOverlayTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.site = Path(tmp.name)
        (self.site / "tasks").mkdir()
        patch = mock.patch.dict("os.environ", {"BOSUN_CONFIG_DIR": str(self.site)})
        patch.start()
        self.addCleanup(patch.stop)

    def test_site_types_are_added_and_replace_built_ins(self) -> None:
        (self.site / "tasks" / "deploy.md").write_text(TASK)
        (self.site / "tasks" / "review.md").write_text(TASK.replace("Do a thing", "Site review"))
        types = delegate.load_task_types()
        self.assertIn("deploy", types)
        self.assertEqual(types["review"]["title"], "Site review")
        self.assertIn("investigate", types)

    def test_site_common_rules_are_added_not_replacing(self) -> None:
        (self.site / "tasks" / "_common.md").write_text("Site rule: say hi.")
        rules = delegate.common_rules()
        self.assertTrue(rules.startswith(delegate.COMMON_FILE.read_text().strip()))
        self.assertTrue(rules.endswith("Site rule: say hi."))


class RenderTest(unittest.TestCase):
    def setUp(self) -> None:
        # No site's rules: a bosun window passes its BOSUN_CONFIG_DIR on, whose tasks/_common.md is real.
        clean = {k: v for k, v in os.environ.items() if k != "BOSUN_CONFIG_DIR"}
        patch = mock.patch.dict("os.environ", clean, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.types = delegate.load_task_types()

    def test_header_then_blocks_then_shared_rules(self) -> None:
        text = delegate.render(
            args(link="https://x", requester="Priya", details="my point"),
            [self.types["investigate"], self.types["new-work"]],
        )
        lines = text.splitlines()
        self.assertEqual(
            lines[:5],
            [
                "Ledger id: slack:C1/1",
                "Link: https://x",
                "Requester: Priya",
                "Ask: the ask",
                "Details: my point",
            ],
        )
        self.assertLess(text.index("Investigate"), text.index("New work"))
        self.assertTrue(text.rstrip().endswith(delegate.COMMON_FILE.read_text().strip()))

    def test_several_ids_and_optional_fields(self) -> None:
        text = delegate.render(args(id=["slack:C1/1", "slack:C1/2"]), [self.types["investigate"]])
        self.assertTrue(text.startswith("Ledger ids: slack:C1/1, slack:C1/2\nAsk: the ask"))


LEARNED = "learn:2026-03-02/aaaaaa"
SPAWNED = "task:2026-03-03/bbbbbb"


class ReplayFirstTest(unittest.TestCase):
    """A task that builds a change learning proposed to bosun's code says to replay the rule on its own case
    first: one was built with a 30-minute limit for two decisions 508 minutes apart."""

    def setUp(self) -> None:
        clean = {k: v for k, v in os.environ.items() if k != "BOSUN_CONFIG_DIR"}
        self.patch(mock.patch.dict("os.environ", clean, clear=True))
        self.ledger: dict[str, dict[str, Any]] = {
            LEARNED: self.item(LEARNED, "learning", "proposed", fields={"target": "repo-change"}),
            SPAWNED: self.item(
                SPAWNED, "task", "accepted", links=[{"rel": "spawned_from", "id": LEARNED, "at": "T0"}]
            ),
        }
        self.patch(mock.patch.object(delegate, "ledger", side_effect=self.answer))

    def patch(self, patcher: Any) -> None:
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def item(item_id: str, kind: str, state: str, **more: object) -> dict[str, Any]:
        return {"id": item_id, "kind": kind, "state": state, "title": "t", "fields": {}, **more}

    def answer(self, *argv: str) -> mock.Mock:
        found = self.ledger.get(argv[1])
        return completed(stdout=json.dumps(found)) if found else completed(1, stderr="ledger: no such item")

    def printed(self, *ids: str) -> str:
        named = [word for item_id in ids for word in ("--id", item_id)]
        with mock.patch("sys.stdout", io.StringIO()) as out:
            code = delegate.main(["new-work", *named, "--ask", "a limit on decisions", "--print"])
        self.assertEqual(code, 0)
        return out.getvalue()

    def test_a_task_spawned_from_a_repo_change_learning_starts_with_the_replay(self) -> None:
        text = self.printed(SPAWNED)
        self.assertIn(
            f"\nBefore you build {SPAWNED} (learning change {LEARNED}; its evidence: bosun ledger show "
            f"'{LEARNED}'): First replay the proposed rule on the case it was made for. If it would not have "
            "caught it, report that with an alternative before you build it.\n",
            text,
        )
        self.assertLess(text.index(delegate.REPLAY_FIRST), text.index("New work"))  # in the header

    def test_of_several_items_only_the_learned_ones_are_named(self) -> None:
        other = "task:2026-03-03/cccccc"
        self.ledger[other] = self.item(other, "task", "accepted")
        text = self.printed(SPAWNED, other)
        self.assertEqual(text.count(delegate.REPLAY_FIRST), 1)
        self.assertNotIn(f"build {other}", text)

    def test_other_tasks_say_nothing_of_it(self) -> None:
        cases = {
            "another target": self.item(LEARNED, "learning", "proposed", fields={"target": "setup"}),
            "a learning the ledger lost": None,
        }
        for why, source in cases.items():
            with self.subTest(why):
                self.ledger.pop(LEARNED, None)
                self.ledger.update({LEARNED: source} if source else {})
                self.assertNotIn(delegate.REPLAY_FIRST, self.printed(SPAWNED))
        self.ledger[SPAWNED]["links"] = [{"rel": "related", "id": LEARNED, "at": "T0"}]
        self.assertNotIn(delegate.REPLAY_FIRST, self.printed(SPAWNED))

    def test_a_task_moved_to_another_window_keeps_it(self) -> None:
        delegation = {"task": "new-work", "window": "old", "at": "T0", "ask": "a limit"}
        text = delegate.render_moved_task(SPAWNED, delegation, "more", "new")
        self.assertIn(delegate.REPLAY_FIRST, text)


class PackTest(unittest.TestCase):
    """A brief carries what the ontology says about its repo and area (BOSUN_KNOWLEDGE_ENABLED)."""

    ITEM: ClassVar[dict[str, Any]] = {
        "kind": "task",
        "state": "accepted",
        "fields": {"repo": "acme/invoice-exporter", "area": "release"},
    }

    def setUp(self) -> None:
        self.types = delegate.load_task_types()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.addCleanup(setattr, knowledge, "CLOCK", knowledge.clock)
        for patch in (
            mock.patch.object(agent_state, "calling_session", return_value=None),
            mock.patch.dict(
                "os.environ", {"BOSUN_CONFIG_DIR": str(self.tmp), "BOSUN_KNOWLEDGE_ENABLED": "1"}
            ),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.run_kg("import", str(FIXTURE), "--apply", "--auto-confirm")

    def run_kg(self, *argv: str) -> None:
        """`bosun kg` on the scratch knowledge base (delegate configures the module for its own reads)."""
        knowledge.configure(self.tmp / "knowledge", git=False, state_dir=str(self.tmp / "state"))
        args = knowledge.build_parser().parse_args(list(argv))
        args.func(args)

    def facts(self) -> list[dict[str, Any]]:
        return list(knowledge.load(knowledge.paths()).facts.values())

    def brief(self, items: dict[str, Any] | None = None) -> str:
        items = items if items is not None else {"task:2026-11-01/1": self.ITEM}
        pack = delegate.knowledge_pack(delegate.pack_targets_of(items))
        return delegate.render(args(id=list(items)), [self.types["new-work"]], pack=pack)

    def test_a_brief_carries_the_pack_for_its_repo_and_area(self) -> None:
        text = self.brief()
        opening = delegate.PACK_OPENING
        self.assertIn(f"\n\n{opening}\nKnowledge for invoice exporter (repo/invoice-exporter)", text)
        self.assertIn("Knowledge for Release process (process/release)", text)
        self.assertLess(text.index("New work"), text.index(opening))
        self.assertLess(text.index(opening), text.index(delegate.common_rules()))
        self.assertTrue(text.rstrip().endswith(delegate.common_rules()))
        confirmed = [f for f in self.facts() if f["status"] == "confirmed"]
        cited = [f for f in confirmed if f["subject"] in ("repo/invoice-exporter", "process/release")]
        self.assertGreaterEqual(len(cited), 3)
        for fact in cited:
            self.assertIn(f"[{fact['id']};", text)
        for fact in self.facts():
            if fact["status"] != "confirmed":
                self.assertNotIn(fact["id"], text)
        self.assertNotIn("U0000000002", text)

    def test_a_pack_is_logged_with_its_size(self) -> None:
        logs = self.tmp / "logs"
        with mock.patch.dict("os.environ", {"BOSUN_LOG_DIR": str(logs)}):
            pack = delegate.knowledge_pack(["repo/invoice-exporter", "process/release"])
        (log,) = logs.glob("delegate-*.log")
        (line,) = log.read_text().splitlines()
        facts = sum(1 for row in pack.splitlines() if row.startswith("- "))
        tokens = knowledge_query.estimate_tokens(pack)
        self.assertIn("pack for repo/invoice-exporter, process/release", line)
        self.assertIn(f": {facts} facts, ~{tokens} tokens", line)
        self.assertGreater(facts, 0)

    def test_the_rules_file_stays_within_300_tokens(self) -> None:
        rules = (Path(__file__).resolve().parents[2] / "orchestrator" / "knowledge.md").read_text()
        self.assertLessEqual(knowledge_query.estimate_tokens(rules), 300)

    def test_with_the_key_off_the_brief_is_unchanged(self) -> None:
        plain = delegate.render(args(id=["task:2026-11-01/1"]), [self.types["new-work"]])
        for off in ("0", ""):
            with mock.patch.dict("os.environ", {"BOSUN_KNOWLEDGE_ENABLED": off}):
                self.assertEqual(self.brief(), plain)
        with mock.patch.dict("os.environ", clear=False):
            os.environ.pop("BOSUN_KNOWLEDGE_ENABLED")
            self.assertEqual(self.brief(), plain)

    def test_no_confirmed_facts_no_section(self) -> None:
        unknown = {"task:2026-11-01/2": {**self.ITEM, "fields": {"repo": "acme/unknown", "area": "nothing"}}}
        text = self.brief(unknown)
        self.assertNotIn(delegate.PACK_OPENING, text)
        self.assertEqual(text, delegate.render(args(id=list(unknown)), [self.types["new-work"]]))
        self.run_kg("add-entity", "repo/fresh", "--name", "fresh")  # known, but nothing confirmed
        self.assertEqual(delegate.knowledge_pack(["acme/fresh"]), "")

    def test_the_brief_still_opens_as_a_hand_over(self) -> None:
        text = self.brief()
        self.assertTrue(text.startswith(delegate.HANDOVER_OPENINGS))
        self.assertEqual(delegate.handover_ids(text), ["task:2026-11-01/1"])

    def test_an_unreadable_ontology_adds_one_line_and_the_hand_over_goes_on(self) -> None:
        line = "(the ontology could not be read: {})"
        for error in (KnowledgeError("a file does not parse"), KeyError("fact"), TypeError("odd record")):
            with self.subTest(error=error), mock.patch.object(knowledge, "load", side_effect=error):
                pack = delegate.knowledge_pack(["acme/invoice-exporter"])
                self.assertEqual(pack, line.format(str(error)))
                self.assertIn(pack, self.brief())

    def test_a_long_error_is_cut_short_in_the_brief(self) -> None:
        error = KnowledgeError("x" * 5000)
        with mock.patch.object(knowledge, "load", side_effect=error):
            pack = delegate.knowledge_pack(["acme/invoice-exporter"])
        reason = pack.removeprefix("(the ontology could not be read: ").removesuffix(")")
        self.assertEqual(len(reason), delegate.UNREADABLE_REASON)
        self.assertTrue(reason.endswith("..."))

    def test_items_that_cannot_be_read_for_targets_are_one_line_too(self) -> None:
        line = "(the ontology could not be read: odd item)"
        items = {"task:2026-11-01/1": self.ITEM}
        with mock.patch.object(workstreams, "item_repos", side_effect=AttributeError("odd item")):
            self.assertEqual(delegate.brief_pack(items), line)
        with mock.patch.object(delegate, "ledger_item", side_effect=RuntimeError("odd item")):
            derived = {"task:2026-11-01/1": {**self.ITEM, "derived": {"workstream": {"id": "ws:x"}}}}
            self.assertEqual(delegate.brief_pack(derived), line)
        # ... and a command whose item reads oddly still renders its brief, with that line
        shown = json.dumps({"id": "task:2026-11-01/1", **self.ITEM})
        with (
            mock.patch.object(delegate, "ledger", mock.Mock(return_value=completed(stdout=shown))),
            mock.patch.object(delegate, "pack_targets_of", side_effect=TypeError("odd item")),
            mock.patch("sys.stdout", io.StringIO()) as out,
        ):
            code = delegate.main(["new-work", "--id", "task:2026-11-01/1", "--ask", "a", "--print"])
        self.assertEqual(code, 0)
        self.assertIn("\n\n(the ontology could not be read: odd item)\n\nIn every task:", out.getvalue())

    def test_the_whole_section_stays_within_the_pack_budget_opening_included(self) -> None:
        for number in range(120):
            self.run_kg("add-entity", f"system/tool-{number}", "--name", f"tool {number} " + "x" * 40)
            for subject in ("repo/invoice-exporter", "repo/pdf-renderer"):
                self.run_kg(
                    "propose",
                    subject,
                    "depends_on",
                    f"system/tool-{number}",
                    "--source",
                    f"ledger:{number}",
                    "--source",
                    f"report:{number}",
                )
        pack = delegate.knowledge_pack(["acme/invoice-exporter", "acme/pdf-renderer"])
        self.assertTrue(pack.startswith(delegate.PACK_OPENING))
        self.assertEqual(pack.count("more: kg lookup"), 2)
        self.assertLessEqual(knowledge_query.estimate_tokens(pack), knowledge_query.DEFAULT_PACK_TOKENS)

    def test_the_targets_are_the_repos_then_the_area_then_the_workstreams_area(self) -> None:
        items: dict[str, dict[str, Any]] = {
            "task:1": {
                "fields": {"repo": "acme/b", "area": "release"},
                "url": "https://github.com/acme/a/pull/1",
                "derived": {"workstream": {"id": "ws:search"}},
            },
            "task:2": {"fields": {"repo": "acme/b"}, "derived": {"workstream": {"id": "ws:search"}}},
            "ws:search": {"kind": "workstream", "fields": {"area": "search"}},
        }
        self.assertEqual(delegate.pack_targets_of(items), ["acme/a", "acme/b", "release", "search"])
        self.assertEqual(delegate.pack_targets_of({"x": {}}), [])
        self.assertEqual(
            delegate.pack_targets_of({"task:1": items["task:1"]}), ["acme/a", "acme/b", "release"]
        )

    def test_the_whole_command_prints_the_pack_only_with_the_key_on(self) -> None:
        item = json.dumps({"id": "task:2026-11-01/1", **self.ITEM})
        ledger = mock.Mock(return_value=completed(stdout=item))
        for key, expected in (("1", True), ("0", False)):
            with (
                self.subTest(key=key),
                mock.patch.dict("os.environ", {"BOSUN_KNOWLEDGE_ENABLED": key}),
                mock.patch.object(delegate, "ledger", ledger),
                mock.patch("sys.stdout", io.StringIO()) as out,
            ):
                code = delegate.main(["new-work", "--id", "task:2026-11-01/1", "--ask", "a", "--print"])
            self.assertEqual(code, 0)
            self.assertEqual(delegate.PACK_OPENING in out.getvalue(), expected)


class HandoverIdsTest(unittest.TestCase):
    """handover_ids reads back the ids from every hand-over this module renders (cost per task)."""

    def setUp(self) -> None:
        self.types = delegate.load_task_types()

    def test_round_trips(self) -> None:
        task = [self.types["investigate"]]
        cases = {
            "one id": (delegate.render(args(), task), ["slack:C1/1"]),
            "several": (
                delegate.render(args(id=["slack:C1/1", "slack:C1/2"]), task),
                ["slack:C1/1", "slack:C1/2"],
            ),
            "in a subagent": (
                delegate.render(args(), task, preamble=delegate.subagent_preamble("sonnet", "high")),
                ["slack:C1/1"],
            ),
            "an update": (
                delegate.render_update(
                    "task:2026-03-03/1", {"task": "new-work", "at": "2026-03-03T09:00:00Z"}, "more"
                ),
                ["task:2026-03-03/1"],
            ),
        }
        for name, (text, expected) in cases.items():
            with self.subTest(name):
                self.assertTrue(text.startswith(delegate.HANDOVER_OPENINGS))
                self.assertEqual(delegate.handover_ids(text), expected)

    def test_other_prompts_name_no_ids(self) -> None:
        for text in ("please fix the footer", "see\nLedger id: task:2026-03-03/1", ""):
            with self.subTest(text):
                self.assertEqual(delegate.handover_ids(text), [])


class CheckIdsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.types = delegate.load_task_types()

    @staticmethod
    def item(kind: str, state: str = "new", item_id: str = "slack:C1/1") -> dict[str, str]:
        return {"id": item_id, "kind": kind, "state": state}

    def test_kind_must_match_the_type(self) -> None:
        with mock.patch.object(delegate, "ledger_item", return_value=self.item("mention")):
            with self.assertRaisesRegex(delegate.DelegateError, "take review-request items"):
                delegate.check_ids(["slack:C1/1"], [self.types["review"]])
            delegate.check_ids(["slack:C1/1"], [self.types["investigate"]])

    def test_outreach_is_never_the_work_item(self) -> None:
        outreach = self.item("outreach", "replied", "out:mypr:acme/exporter#102/3")
        with (
            mock.patch.object(delegate, "ledger_item", return_value=outreach),
            self.assertRaisesRegex(delegate.DelegateError, r"is outreach, not a work item.*ledger spawn"),
        ):
            delegate.check_ids([outreach["id"]], [self.types["new-work"]])

    def test_a_task_is_handed_over_only_once_accepted(self) -> None:
        for state, refused in (
            ("proposed", True),
            ("declined", True),
            ("accepted", False),
            ("delegated", False),
        ):
            task = self.item("task", state, "task:2026-10-16/1")
            with self.subTest(state=state), mock.patch.object(delegate, "ledger_item", return_value=task):
                if refused:
                    with self.assertRaisesRegex(delegate.DelegateError, "only an accepted task"):
                        delegate.check_ids([task["id"]], [self.types["new-work"]])
                else:
                    delegate.check_ids([task["id"]], [self.types["new-work"]])

    def test_missing_items_are_rejected(self) -> None:
        missing = mock.Mock(returncode=1, stdout="")
        with (
            mock.patch("delegate.subprocess.run", return_value=missing),
            self.assertRaisesRegex(delegate.DelegateError, "upsert it first"),
        ):
            delegate.check_ids(["slack:C1/404"], [self.types["investigate"]])


class ModelEffortTest(unittest.TestCase):
    def setUp(self) -> None:
        self.types = delegate.load_task_types()

    def test_type_defaults(self) -> None:
        self.assertEqual(
            delegate.task_model_effort([self.types["review"]], None, None), ("session", "policy")
        )
        self.assertEqual(
            delegate.task_model_effort([self.types["fix-my-pr"]], None, None), ("session", "session")
        )

    def test_combined_types_run_in_the_session_if_one_needs_it(self) -> None:
        both = [self.types["investigate"], self.types["new-work"]]
        self.assertEqual(delegate.task_model_effort(both, None, None), ("session", "session"))

    def test_overrides_win(self) -> None:
        self.assertEqual(
            delegate.task_model_effort([self.types["review"]], "sonnet", "high"), ("sonnet", "high")
        )

    def test_subagent_preamble(self) -> None:
        text = delegate.subagent_preamble("session", "medium")
        self.assertIn('one Agent tool call with effort "medium"', text)
        self.assertNotIn("model", text.split("passing")[0])
        self.assertIn('effort "high" and model "sonnet"', delegate.subagent_preamble("sonnet", "high"))

    def run_main(self, argv: list[str], harness: str = "claude") -> tuple[mock.MagicMock, str]:
        with (
            mock.patch.object(delegate, "check_ids"),
            mock.patch.object(delegate, "check_not_awaiting"),
            mock.patch.object(delegate, "window_harness", return_value=harness),
            mock.patch("delegate.subprocess.run", return_value=mock.Mock(returncode=0, stdout="")) as run,
            mock.patch("sys.stdout", io.StringIO()) as out,
        ):
            self.assertEqual(delegate.main(argv), 0)
        return run, out.getvalue()

    def test_a_window_on_another_agent_gets_the_task_itself(self) -> None:
        run, _ = self.run_main(
            ["review", "--id", "review:a/b#1", "--ask", "a", "--window", "w"], harness="codex"
        )
        self.assertTrue(run.call_args_list[0].args[0][3].startswith("Ledger id: review:a/b#1"))

    def test_which_agent_a_window_runs(self) -> None:
        sessions = json.dumps(
            [
                {"name": "running", "harness": "claude", "agent": {"harness": "codex"}},
                {"name": "configured", "harness": "codex", "agent": None},
            ]
        )
        done = subprocess.CompletedProcess([], 0, sessions, "")
        with mock.patch("subprocess.run", return_value=done):
            self.assertEqual(delegate.window_harness("running"), "codex")
            self.assertEqual(delegate.window_harness("configured"), "codex")
            self.assertEqual(delegate.window_harness("unknown"), "claude")
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1, "", "")):
            self.assertEqual(delegate.window_harness("running"), "claude")

    def test_a_window_whose_agent_has_subagents_gets_the_preamble(self) -> None:
        args = argparse.Namespace(window="w", start=None)
        for harness, expected in (("claude", True), ("codex", False), ("acme-agent", False)):
            with mock.patch.object(delegate, "window_harness", return_value=harness):
                self.assertEqual(delegate.can_use_subagents(args), expected, harness)
        self.assertTrue(delegate.can_use_subagents(argparse.Namespace(window=None, start=None)))

    def test_an_unreadable_session_list_falls_back_to_the_default_agent(self) -> None:
        done = subprocess.CompletedProcess([], 0, "not json", "")
        with (
            mock.patch("subprocess.run", return_value=done),
            mock.patch.object(agent_state, "DEFAULT_HARNESS", "codex"),
        ):
            self.assertEqual(delegate.window_harness("w"), "codex")

    def test_a_running_window_gets_the_subagent_preamble(self) -> None:
        run, _ = self.run_main(["review", "--id", "review:a/b#1", "--ask", "a", "--window", "w"])
        sent = run.call_args_list[0].args[0]
        self.assertEqual(sent[:3], [delegate.BOSUN, "send", "w"])
        self.assertTrue(sent[3].startswith("Run this task in a subagent"))

    def test_session_tasks_go_straight_to_the_session(self) -> None:
        run, _ = self.run_main(["fix-my-pr", "--id", "mypr:a/b#1", "--ask", "a", "--window", "w"])
        self.assertTrue(run.call_args_list[0].args[0][3].startswith("Ledger id: mypr:a/b#1"))

    def test_a_new_window_starts_at_its_own_effort_unless_one_is_given(self) -> None:
        run, _ = self.run_main(["review", "--id", "review:a/b#1", "--ask", "a", "--new", "w", "/d"])
        sent = run.call_args_list[0].args[0]
        self.assertEqual(sent[:5], [delegate.BOSUN, "send", "--new", "w", "/d"])
        self.assertTrue(sent[-1].startswith("Ledger id:"))
        run, _ = self.run_main(
            ["review", "--id", "review:a/b#1", "--ask", "a", "--effort", "high", "--new", "w", "/d"]
        )
        self.assertEqual(
            run.call_args_list[0].args[0][:5], [delegate.BOSUN, "send", "--new", "--effort", "high"]
        )

    def test_print_shows_what_a_running_window_would_get(self) -> None:
        _, out = self.run_main(
            ["review", "--id", "review:a/b#1", "--ask", "a", "--effort", "high", "--print"]
        )
        self.assertTrue(
            out.startswith('Run this task in a subagent: make one Agent tool call with effort "high"')
        )

    def test_the_subagent_preamble_says_what_a_subagent_cannot_do(self) -> None:
        preamble = delegate.subagent_preamble("sonnet", "high")
        self.assertIn("without worktree isolation", preamble)
        self.assertIn("cannot call ReadNotifications", preamble)
        self.assertIn(
            "returns the content of any findings or report file as text, for you to write", preamble
        )
        self.assertTrue(preamble.endswith("\n\n---"))

    def test_the_subagent_preamble_keeps_its_waits_in_the_foreground(self) -> None:
        # An idle subagent wakes the parent session each time; a foreground wait does not.
        preamble = delegate.subagent_preamble("sonnet", "high")
        self.assertIn("in the foreground", preamble)
        self.assertIn("timeout 540 bash -c 'until <check>; do sleep 60; done'", preamble)
        self.assertIn("never to end its turn while it waits", preamble)

    def test_the_shared_rules_tell_subagents_to_wait_in_the_foreground(self) -> None:
        rules = delegate.COMMON_FILE.read_text()
        self.assertIn("a subagent waits in the foreground", rules)
        self.assertIn("never ends its turn while waiting", rules)


class SubagentRulesTest(unittest.TestCase):
    """A task run in a subagent ends with the subagent's own rules, word for word from _common.md."""

    def setUp(self) -> None:
        self.task = [delegate.load_task_types()["investigate"]]
        self.preamble = delegate.subagent_preamble("sonnet", "high")

    def test_a_task_in_a_subagent_ends_with_its_rules_from_the_file(self) -> None:
        text = delegate.render(args(), self.task, preamble=self.preamble)
        self.assertTrue(text.endswith(delegate.subagent_rules()))
        tail = text[text.rindex(delegate.SUBAGENT_CLOSING) :]
        common = delegate.COMMON_FILE.read_text().splitlines()
        for opening in delegate.SUBAGENT_RULE_OPENINGS:
            (line,) = [line for line in common if line.startswith(opening)]
            self.assertIn(f"\n{line}", tail)  # the file's line, as it is written there
        self.assertIn("timeout 540 bash -c 'until <check>; do sleep 60; done'", tail)
        self.assertIn("never chain `sleep N; <command>`", tail)
        self.assertLess(text.index(delegate.common_rules()), text.index(delegate.SUBAGENT_CLOSING))

    def test_a_moved_task_in_a_subagent_ends_with_them_too(self) -> None:
        delegation = {"task": "investigate", "window": "old", "at": "T0"}
        with mock.patch.object(delegate, "window_has_subagents", return_value=True):
            text = delegate.render_moved_task("task:2026-03-03/1", delegation, "more", "new")
        self.assertTrue(text.startswith("Run this task in a subagent"))
        self.assertTrue(text.endswith(delegate.subagent_rules()))

    def test_a_task_for_the_window_itself_has_no_subagent_part(self) -> None:
        text = delegate.render(args(), self.task)
        self.assertNotIn(delegate.SUBAGENT_CLOSING, text)
        self.assertTrue(text.endswith(delegate.common_rules()))

    def test_a_rule_gone_from_the_file_is_an_error_not_a_task_without_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            common = Path(tmp) / "_common.md"
            common.write_text("- Deleting files stops unattended work: move them aside.\n")
            with (
                mock.patch.object(delegate, "COMMON_FILE", common),
                self.assertRaisesRegex(delegate.DelegateError, "A subagent waits differently"),
            ):
                delegate.render(args(), self.task, preamble=self.preamble)

    def test_a_rule_keeps_its_indented_lines(self) -> None:
        text = "- One: first\n  second\n- Two: other\n"
        self.assertEqual(delegate.common_rule(text, "- One:"), "- One: first\n  second")
        self.assertEqual(delegate.common_rule(text, "- Two:"), "- Two: other")
        self.assertIsNone(delegate.common_rule(text, "- Three:"))


DELEGATION = {
    "id": "slack:C1/1",
    "state": "new",
    "window": "exports",
    "task": "new-work",
    "at": "T0",
    "updates": 0,
}


def completed(returncode: int = 0, stdout: str = "", stderr: str = "") -> mock.Mock:
    return mock.Mock(returncode=returncode, stdout=stdout, stderr=stderr)


class RecordDelegationTest(unittest.TestCase):
    def run_main(self, argv: list[str], record: mock.Mock) -> tuple[mock.Mock, str]:
        with (
            mock.patch.object(delegate, "check_ids"),
            mock.patch.object(delegate, "check_not_awaiting"),
            mock.patch.object(delegate, "window_harness", return_value="claude"),
            mock.patch.object(delegate, "send", return_value=0) as send,
            mock.patch.object(delegate, "ledger", record),
            mock.patch("sys.stderr", io.StringIO()) as err,
        ):
            self.assertEqual(delegate.main(argv), 0)
        return send, err.getvalue()

    def test_each_item_records_the_window(self) -> None:
        record = mock.Mock(return_value=completed())
        argv = [
            "investigate,new-work",
            "--id",
            "slack:C1/1",
            "--id",
            "slack:C1/2",
            "--ask",
            "a",
            "--window",
            "w",
        ]
        self.run_main(argv, record)
        self.assertEqual(
            [c.args for c in record.call_args_list],
            [
                ("record-delegation", item, "--window", "w", "--task", "investigate,new-work", "--ask", "a")
                for item in ("slack:C1/1", "slack:C1/2")
            ],
        )

    def test_new_and_start_windows_are_recorded_too(self) -> None:
        for target, window in ((["--new", "fresh", "/d"], "fresh"), (["--start", "idle"], "idle")):
            record = mock.Mock(return_value=completed())
            self.run_main(["investigate", "--id", "slack:C1/1", "--ask", "a", *target], record)
            with self.subTest(target=target):
                self.assertEqual(record.call_args.args[3], window)

    def test_a_ledger_failure_after_delivery_only_warns(self) -> None:
        record = mock.Mock(return_value=completed(1, stderr="ledger: locked"))
        _, err = self.run_main(["investigate", "--id", "slack:C1/1", "--ask", "a", "--window", "w"], record)
        self.assertIn("delivered, but the ledger did not record the window for slack:C1/1", err)

    def test_nothing_is_recorded_for_print_or_a_failed_send(self) -> None:
        record = mock.Mock(return_value=completed())
        with mock.patch("sys.stdout", io.StringIO()):
            self.run_main(["investigate", "--id", "slack:C1/1", "--ask", "a", "--print"], record)
        with (
            mock.patch.object(delegate, "check_ids"),
            mock.patch.object(delegate, "check_not_awaiting"),
            mock.patch.object(delegate, "send", return_value=1),
            mock.patch.object(delegate, "ledger", record),
        ):
            self.assertEqual(
                delegate.main(["investigate", "--id", "slack:C1/1", "--ask", "a", "--window", "w"]), 1
            )
        record.assert_not_called()


class UpdateTest(unittest.TestCase):
    def ledger_answers(self, delegation: mock.Mock) -> mock.Mock:
        """A fake `bosun ledger`: <delegation> for `delegation`, success for the rest."""
        return mock.Mock(
            side_effect=lambda *a: delegation if a[0] == "delegation" else completed(stdout="ok: update 1")
        )

    def update(
        self, argv: list[str], ledger: mock.Mock, sent: int = 0, stdin: str = ""
    ) -> tuple[mock.Mock, str]:
        with (
            mock.patch.object(delegate, "ledger", ledger),
            mock.patch.object(delegate, "send", return_value=sent) as send,
            mock.patch("sys.stdin", io.StringIO(stdin)),
            mock.patch("sys.stdout", io.StringIO()) as out,
        ):
            self.assertEqual(delegate.main(["--update", "slack:C1/1", *argv]), 0)
        return send, out.getvalue()

    def test_goes_to_the_recorded_window_framed_with_the_id(self) -> None:
        ledger = self.ledger_answers(completed(stdout=json.dumps(DELEGATION)))
        send, _ = self.update(["--details", "-"], ledger, stdin="match the ERP connector fields\n")
        window, text = send.call_args.args
        self.assertEqual(window, "exports")
        self.assertTrue(
            text.startswith(
                "Update to ledger item slack:C1/1 (the new-work task handed to this window at T0)"
            )
        )
        self.assertIn("\n\nmatch the ERP connector fields\n\n", text)
        self.assertIn("pass this update on to it", text)
        self.assertEqual(
            ledger.call_args.args, ("record-update", "slack:C1/1", "--text", "match the ERP connector fields")
        )

    def test_an_item_never_handed_over_goes_to_the_task_that_produced_it(self) -> None:
        """The ledger answers for the producing task (`delegation --follow-produces`): the update goes to its
        window, framed with its id and recorded on it, and stderr says which task it used."""
        task = "task:2026-01-05/abc123"
        ledger = self.ledger_answers(completed(stdout=json.dumps({**DELEGATION, "id": task})))
        with mock.patch("sys.stderr", io.StringIO()) as err:
            send, _ = self.update(["--details", "merge main"], ledger)
        self.assertEqual(ledger.call_args_list[0].args, ("delegation", "slack:C1/1", "--follow-produces"))
        window, text = send.call_args.args
        self.assertEqual(window, "exports")
        self.assertTrue(text.startswith(f"Update to ledger item {task} "))
        about = f"About slack:C1/1, which {task} produced:\n\nmerge main"
        self.assertIn(about, text)
        self.assertEqual(ledger.call_args.args, ("record-update", task, "--text", about))
        self.assertIn(f"slack:C1/1 was never handed over; the update goes to {task}", err.getvalue())

    def test_a_move_does_not_follow_the_produces_link(self) -> None:
        refused = completed(1, stderr="ledger: slack:C1/1 was never handed to a repo session\n")
        ledger = self.ledger_answers(refused)
        with self.assertRaisesRegex(delegate.DelegateError, "never handed"):
            self.update(["--details", "x", "--window", "other"], ledger)
        self.assertEqual(ledger.call_args_list[0].args, ("delegation", "slack:C1/1"))

    def test_an_attachment_goes_to_the_items_window_and_into_the_update(self) -> None:
        ledger = self.ledger_answers(completed(stdout=json.dumps(DELEGATION)))
        copy = Path("/Users/me/Development/exporter.worktrees/.bosun-attachments/x/shot.png")
        lines = delegate_attach.lines([copy])
        with mock.patch.object(delegate, "attach_files", return_value=[copy]) as attach:
            send, _ = self.update(
                ["--details", "check it against this", "--attach", "/Users/me/shot.png"], ledger
            )
        attach.assert_called_once_with(["/Users/me/shot.png"], ["slack:C1/1"], "exports", None)
        self.assertIn(f"\n\ncheck it against this\n\n{lines}", send.call_args.args[1])
        self.assertEqual(ledger.call_args.args[-1], f"check it against this\n\n{lines}")

    def test_an_update_not_delivered_takes_its_copies_back(self) -> None:
        ledger = self.ledger_answers(completed(stdout=json.dumps(DELEGATION)))
        copy = Path("/Users/me/x.png")
        with (
            mock.patch.object(delegate, "attach_files", return_value=[copy]),
            mock.patch.object(delegate_attach, "remove") as remove,
            self.assertRaisesRegex(delegate.DelegateError, "not delivered"),
        ):
            self.update(["--details", "x", "--attach", "/Users/me/shot.png"], ledger, sent=1)
        remove.assert_called_once_with([copy])

    def test_print_shows_the_update_without_sending_or_recording(self) -> None:
        ledger = self.ledger_answers(completed(stdout=json.dumps(DELEGATION)))
        send, out = self.update(["--details", "more", "--print"], ledger)
        send.assert_not_called()
        self.assertTrue(out.startswith("Update to ledger item slack:C1/1"))
        self.assertEqual(ledger.call_count, 1)

    def test_the_ledger_refusal_is_passed_on(self) -> None:
        refused = completed(1, stderr="ledger: slack:C1/1 is done; a finished item takes no updates\n")
        with self.assertRaisesRegex(delegate.DelegateError, "^slack:C1/1 is done; a finished item"):
            self.update(["--details", "x"], self.ledger_answers(refused))

    def test_an_undelivered_update_is_not_recorded(self) -> None:
        ledger = self.ledger_answers(completed(stdout=json.dumps(DELEGATION)))
        with self.assertRaisesRegex(delegate.DelegateError, "handed to window exports at T0"):
            self.update(["--details", "x"], ledger, sent=1)
        self.assertEqual([c.args[0] for c in ledger.call_args_list], ["delegation"])

    def test_takes_only_details(self) -> None:
        for argv, message in [
            (["--details", "x", "--again"], "takes only --details"),
            (["--details", "x", "--start", "w"], "takes only --details"),
            (["--details", "x", "--id", "slack:C1/2"], "takes only --details"),
            (["--details", "x", "--ask", "a"], "takes only --details"),
            ([], "needs the update text"),
        ]:
            with self.subTest(argv=argv), self.assertRaisesRegex(delegate.DelegateError, message):
                delegate.main(["--update", "slack:C1/1", *argv])

    def test_empty_stdin_is_refused(self) -> None:
        ledger = self.ledger_answers(completed(stdout=json.dumps(DELEGATION)))
        with self.assertRaisesRegex(delegate.DelegateError, "read nothing from stdin"):
            self.update(["--details", "-"], ledger, stdin="  \n")


REPLIED: dict[str, Any] = {
    "id": "out:slack:C1/1/1",
    "kind": "outreach",
    "state": "replied",
    "fields": {
        "parent": "slack:C1/1",
        "channel": "slack",
        "purpose": "decision",
        "to": "the ERP connector team",
        "subject": "new field or match their contract?",
        "options": ["a) new field", "b) match the contract"],
        "answer": "b: match the contract",
        "reply_ref": "https://acme.slack.com/archives/C0000000001/p1700000200000200",
    },
}


class ReplyHandoverTest(unittest.TestCase):
    """`delegate --update <out-id>` hands an outreach reply to the window holding its parent."""

    @staticmethod
    def ledger_answers(item: dict[str, Any], delegation: mock.Mock) -> mock.Mock:
        def answer(*arguments: str) -> mock.Mock:
            if arguments[0] == "show":
                return completed(stdout=json.dumps(item))
            if arguments[0] == "delegation":
                return delegation
            return completed(stdout=f"ok: {arguments[0]}")

        return mock.Mock(side_effect=answer)

    def update(self, argv: list[str], ledger: mock.Mock) -> tuple[int, mock.Mock, str]:
        with (
            mock.patch.object(delegate, "ledger", ledger),
            mock.patch.object(delegate, "send", return_value=0) as send,
            mock.patch("sys.stdout", io.StringIO()) as out,
        ):
            code = delegate.main(["--update", REPLIED["id"], *argv])
        return code, send, out.getvalue()

    def test_the_reply_goes_to_the_parents_window_and_the_outreach_is_applied(self) -> None:
        ledger = self.ledger_answers(REPLIED, completed(stdout=json.dumps(DELEGATION)))
        code, send, _ = self.update([], ledger)
        self.assertEqual(code, 0)
        window, text = send.call_args.args
        self.assertEqual(window, "exports")
        self.assertTrue(text.startswith("Update to ledger item slack:C1/1 (the new-work task"))
        self.assertIn("Reply to out:slack:C1/1/1 (decision by slack to the ERP connector team", text)
        self.assertIn("Options were: a) new field | b) match the contract", text)
        self.assertIn("Reply: b: match the contract (reference: https://", text)
        calls = [c.args for c in ledger.call_args_list]
        self.assertEqual(calls[2][:2], ("record-update", "slack:C1/1"))
        self.assertEqual(calls[3][:3], ("transition", "out:slack:C1/1/1", "applied"))
        self.assertIn("reply handed to window exports", calls[3][4])

    def test_details_are_added_and_print_only_shows_it(self) -> None:
        ledger = self.ledger_answers(REPLIED, completed(stdout=json.dumps(DELEGATION)))
        _, send, out = self.update(["--details", "start with the mapper", "--print"], ledger)
        send.assert_not_called()
        self.assertIn("Continue the work on slack:C1/1 that waited on it.\n\nstart with the mapper", out)
        self.assertEqual([c.args[0] for c in ledger.call_args_list], ["show", "delegation"])

    def test_refusals(self) -> None:
        not_delegated = completed(1, stderr="ledger: slack:C1/1 was never handed to a repo session\n")
        for item, delegation, argv, message in [
            ({**REPLIED, "state": "sent"}, None, [], "is sent; only outreach with a reply"),
            (
                {**REPLIED, "fields": {**REPLIED["fields"], "parent": None}},
                None,
                [],
                "belongs to no work item",
            ),
            (REPLIED, not_delegated, [], "no window holds slack:C1/1 \\(slack:C1/1 was never handed"),
            (REPLIED, None, ["--window", "w"], "goes to the window holding its parent"),
        ]:
            ledger = self.ledger_answers(item, delegation or completed(stdout=json.dumps(DELEGATION)))
            with self.subTest(message=message), self.assertRaisesRegex(delegate.DelegateError, message):
                self.update(argv, ledger)

    def test_an_undelivered_reply_changes_nothing(self) -> None:
        ledger = self.ledger_answers(REPLIED, completed(stdout=json.dumps(DELEGATION)))
        with (
            mock.patch.object(delegate, "ledger", ledger),
            mock.patch.object(delegate, "send", return_value=1),
            self.assertRaisesRegex(delegate.DelegateError, "stays replied"),
        ):
            delegate.main(["--update", REPLIED["id"]])
        self.assertEqual([c.args[0] for c in ledger.call_args_list], ["show", "delegation"])


DECIDED = {
    "id": "decision:slack:C1/1/k2p9wd",
    "kind": "decision",
    "state": "decided",
    "title": "Round per line or once?",
    "fields": {
        "parent": "slack:C1/1",
        "subject": "Round per line or once?",
        "options": ["6a: per line", "6b: once"],
        "answer": "6b: once",
        "reply_ref": "phone: answer-record-1",
    },
}


class DecisionHandoverTest(unittest.TestCase):
    """`delegate --update <decision id>` hands my answer to the window holding its parent, as a reply."""

    ledger_answers = staticmethod(ReplyHandoverTest.ledger_answers)

    def decide(self, item: dict[str, Any], argv: list[str] | None = None) -> tuple[int, mock.Mock, mock.Mock]:
        ledger = self.ledger_answers(item, completed(stdout=json.dumps(DELEGATION)))
        with (
            mock.patch.object(delegate, "ledger", ledger),
            mock.patch.object(delegate, "send", return_value=0) as send,
            mock.patch("sys.stdout", io.StringIO()),
        ):
            code = delegate.main(["--update", item["id"], *(argv or [])])
        return code, send, ledger

    def test_my_answer_goes_to_the_parents_window_and_the_decision_is_applied(self) -> None:
        code, send, ledger = self.decide(DECIDED)
        self.assertEqual(code, 0)
        window, text = send.call_args.args
        self.assertEqual(window, "exports")
        self.assertIn("Decision decision:slack:C1/1/k2p9wd (Round per line or once?)", text)
        self.assertIn("My choice: 6b: once (from phone: answer-record-1)", text)
        calls = [c.args for c in ledger.call_args_list]
        self.assertEqual(calls[2][:2], ("record-update", "slack:C1/1"))
        self.assertEqual(calls[3][:3], ("transition", DECIDED["id"], "applied"))

    def test_an_open_decision_is_not_handed_over(self) -> None:
        with self.assertRaisesRegex(delegate.DelegateError, "only a decision I answered"):
            self.decide({**DECIDED, "state": "open"})

    def test_a_decision_is_never_the_work_itself(self) -> None:
        with self.assertRaisesRegex(delegate.DelegateError, "is a decision, not a work item"):
            delegate.check_work_item(DECIDED)


class RedelegateTest(unittest.TestCase):
    """`delegate` refuses an item whose last hand-over awaits a report, unless --again."""

    ARGV = ("investigate", "--id", "slack:C1/1", "--ask", "a", "--window", "w")

    def main(self, argv: list[str], delegation: mock.Mock) -> tuple[int, mock.Mock, mock.Mock]:
        record = mock.Mock(side_effect=lambda *a: delegation if a[0] == "delegation" else completed())
        with (
            mock.patch.object(delegate, "check_ids"),
            mock.patch.object(delegate, "ledger", record),
            mock.patch.object(delegate, "send", return_value=0) as send,
            mock.patch("sys.stdout", io.StringIO()),
        ):
            return delegate.main(argv), send, record

    def test_refused_while_awaiting_a_report(self) -> None:
        awaiting = completed(stdout=json.dumps({**DELEGATION, "awaiting_report": True}))
        with self.assertRaises(delegate.DelegateError) as caught:
            self.main(list(self.ARGV), awaiting)
        message = str(caught.exception)
        for text in (
            "handed to window exports at T0 (new-work)",
            "--update 'slack:C1/1'",
            "--window <window>",
            "--again",
        ):
            self.assertIn(text, message)

    def test_again_hands_it_over(self) -> None:
        awaiting = completed(stdout=json.dumps({**DELEGATION, "awaiting_report": True}))
        code, send, record = self.main([*self.ARGV, "--again"], awaiting)
        self.assertEqual(code, 0)
        send.assert_called_once()
        self.assertNotIn("delegation", [c.args[0] for c in record.call_args_list])

    def test_allowed_after_a_report_or_without_a_delegation(self) -> None:
        reported = completed(stdout=json.dumps({**DELEGATION, "awaiting_report": False}))
        never = completed(1, stderr="ledger: slack:C1/1 was never handed to a repo session")
        for delegation in (reported, never):
            with self.subTest(delegation=delegation.stdout or delegation.stderr):
                code, send, _ = self.main(list(self.ARGV), delegation)
                self.assertEqual(code, 0)
                send.assert_called_once()

    def test_print_does_not_check(self) -> None:
        awaiting = completed(stdout=json.dumps({**DELEGATION, "awaiting_report": True}))
        code, send, _ = self.main([*self.ARGV[:-2], "--print"], awaiting)
        self.assertEqual(code, 0)
        send.assert_not_called()

    def test_the_task_header_is_recorded(self) -> None:
        argv = [*self.ARGV, "--link", "https://x/1", "--requester", "Dana", "--details", "focus"]
        _, _, record = self.main(argv, completed(1))
        self.assertEqual(
            record.call_args.args[-6:],
            ("--link", "https://x/1", "--requester", "Dana", "--details", "focus"),
        )


MOVABLE = {**DELEGATION, "task": "investigate", "ask": "why?", "link": "https://x/1", "awaiting_report": True}


class MoveTest(unittest.TestCase):
    """`delegate --update <id> --window <new>` moves the item."""

    def move(
        self, argv: list[str], sends: list[int], delegation: dict[str, Any] = MOVABLE, harness: str = "claude"
    ) -> tuple[mock.Mock, mock.Mock, str, str]:
        shown = {"id": "slack:C1/1", "kind": "mention", "state": "triaged", "fields": {}}
        answers = {"delegation": json.dumps(delegation), "show": json.dumps(shown)}
        record = mock.Mock(side_effect=lambda *a: completed(stdout=answers.get(a[0], "ok: moved")))
        with (
            mock.patch.object(delegate, "ledger", record),
            mock.patch.object(delegate, "send", side_effect=sends) as send,
            mock.patch.object(delegate, "window_harness", return_value=harness),
            mock.patch("sys.stdout", io.StringIO()) as out,
            mock.patch("sys.stderr", io.StringIO()) as err,
        ):
            self.assertEqual(
                delegate.main(["--update", "slack:C1/1", "--details", "the old window is stuck", *argv]), 0
            )
        return send, record, out.getvalue(), err.getvalue()

    def test_the_whole_task_goes_to_the_new_window_and_the_old_one_is_told(self) -> None:
        send, record, _, err = self.move(["--window", "fresh"], sends=[0, 0])
        (window, text), (flag, item, old, notice) = (c.args for c in send.call_args_list)
        self.assertEqual(window, "fresh")
        self.assertTrue(text.startswith("Run this task in a subagent"))  # investigate runs at medium effort
        self.assertIn("Ledger item slack:C1/1 moves to this window from window exports", text)
        self.assertIn("Update: the old window is stuck", text)
        self.assertIn("Ledger id: slack:C1/1\nLink: https://x/1\nAsk: why?", text)
        self.assertIn("Investigate (no code change)", text)
        self.assertEqual((flag, item, old), ("--id", "slack:C1/1", "exports"))
        self.assertIn("has moved to window fresh. Stop working on it here", notice)
        self.assertEqual(
            record.call_args.args,
            (
                "record-move",
                "slack:C1/1",
                "--window",
                "fresh",
                "--text",
                "the old window is stuck",
                "--notified",
            ),
        )
        self.assertEqual(err, "")

    def test_a_task_moved_to_an_agent_without_subagents_runs_at_its_settings(self) -> None:
        for harness in ("codex", "agy"):
            send, _, _, _ = self.move(["--window", "fresh"], sends=[0, 0], harness=harness)
            text = send.call_args_list[0].args[1]
            self.assertTrue(text.startswith("Ledger item slack:C1/1 moves to this window"), harness)
            self.assertNotIn("Run this task in a subagent", text, harness)

    def test_an_item_a_window_took_on_itself_moves_with_the_shared_rules_only(self) -> None:
        direct = {"window": "exports", "task": delegate.DIRECT_TASK, "at": "T0", "updates": 0}
        send, record, _, err = self.move(["--window", "fresh"], sends=[0, 0], delegation=direct)
        text = send.call_args_list[0].args[1]
        self.assertTrue(text.startswith("Ledger item slack:C1/1 moves to this window from window exports"))
        self.assertIn("where it was taken on at T0", text)
        self.assertIn("Ledger id: slack:C1/1\nAsk: (not recorded; see bosun ledger show slack:C1/1)", text)
        self.assertTrue(text.endswith(delegate.common_rules()))
        self.assertNotIn("Investigate (no code change)", text)
        self.assertEqual(record.call_args.args[0], "record-move")
        self.assertEqual(err, "")

    def test_the_direct_task_is_the_ledger_s(self) -> None:
        self.assertEqual(delegate.DIRECT_TASK, ledger.DIRECT_TASK)

    def test_a_moved_task_does_not_get_the_pack_again(self) -> None:
        with (
            mock.patch.dict("os.environ", {"BOSUN_KNOWLEDGE_ENABLED": "1"}),
            mock.patch.object(delegate, "knowledge_pack", side_effect=AssertionError("asked for a pack")),
        ):
            send, _, _, _ = self.move(["--window", "fresh"], sends=[0, 0])
        self.assertNotIn(delegate.PACK_OPENING, send.call_args_list[0].args[1])

    def test_an_old_window_that_cannot_be_told_is_recorded_and_reported(self) -> None:
        _, record, _, err = self.move(["--window", "fresh"], sends=[0, 1])
        self.assertNotIn("--notified", record.call_args.args)
        self.assertIn("window exports was not told to stop", err)

    def test_nothing_changes_if_the_new_window_does_not_take_it(self) -> None:
        with self.assertRaisesRegex(delegate.DelegateError, "not delivered to fresh .*stays with exports"):
            self.move(["--window", "fresh"], sends=[1])

    def test_the_same_window_is_refused(self) -> None:
        with self.assertRaisesRegex(delegate.DelegateError, "already delegated to exports; drop --window"):
            self.move(["--window", "exports"], sends=[])


class MainTest(unittest.TestCase):
    def test_details_from_stdin(self) -> None:
        with (
            mock.patch.object(delegate, "check_ids"),
            mock.patch.object(delegate, "check_not_awaiting"),
            mock.patch("sys.stdin", io.StringIO("Dana's $(point)\n")),
            mock.patch("sys.stdout", io.StringIO()) as out,
        ):
            self.assertEqual(
                delegate.main(
                    ["investigate", "--id", "slack:C1/1", "--ask", "a", "--details", "-", "--print"]
                ),
                0,
            )
        self.assertIn("Details: Dana's $(point)", out.getvalue())

    def test_argument_errors(self) -> None:
        for argv, message in [
            (["nope", "--id", "x", "--ask", "a", "--print"], "unknown task type"),
            (["investigate", "--ask", "a", "--print"], "at least one --id"),
            (["investigate", "--id", "x", "--ask", "a\nb", "--print"], "one line"),
            (["investigate", "--id", "x", "--ask", "a" * 301, "--print"], "one line"),
            (["investigate", "--id", "x", "--ask", "a"], "say where"),
        ]:
            with self.subTest(argv=argv), self.assertRaisesRegex(delegate.DelegateError, message):
                delegate.main(argv)

    def test_options_are_never_abbreviated(self) -> None:
        # an agy window's approval compares the window-starting options by their exact words
        for argv in (["x", "--ne", "w", "/work"], ["x", "--new=w"], ["x", "--sta=w"], ["x", "--star", "w"]):
            with (
                self.subTest(argv=argv),
                mock.patch("sys.stderr", io.StringIO()),
                self.assertRaises(SystemExit) as raised,
            ):
                delegate.build_parser().parse_args(argv)
            self.assertEqual(raised.exception.code, 2)
        self.assertEqual(delegate.build_parser().parse_args(["x", "--start", "w"]).start, "w")


if __name__ == "__main__":
    unittest.main()


class PolicyEffortTest(unittest.TestCase):
    """`effort: policy`: the session picks the subagent's effort by its effort policy; a level wins."""

    def setUp(self) -> None:
        self.types = delegate.load_task_types()

    def test_reviews_and_investigations_leave_it_to_the_policy(self) -> None:
        for name in ("review", "investigate"):
            with self.subTest(name=name):
                self.assertEqual(self.types[name]["effort"], "policy")
                self.assertEqual(
                    delegate.task_model_effort([self.types[name]], None, None), ("session", "policy")
                )

    def test_the_preamble_carries_the_policy_not_a_level(self) -> None:
        text = delegate.subagent_preamble("session", "policy")
        self.assertIn("one Agent tool call with the effort the effort policy below picks for this task", text)
        self.assertNotIn('effort "', text)
        self.assertIn("Routine work:", text)
        self.assertNotIn("effort policy below", delegate.subagent_preamble("session", "high"))

    def test_a_site_effort_policy_replaces_bosuns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(delegate.effort_policy_file().name, "effort.md")
            Path(tmp, "effort.md").write_text("Always pass effort low.\n")
            with mock.patch.dict(os.environ, {"BOSUN_CONFIG_DIR": tmp}):
                self.assertEqual(delegate.effort_policy_file(), Path(tmp, "effort.md"))
                text = delegate.subagent_preamble("session", "policy")
            self.assertIn("Always pass effort low.", text)
            self.assertNotIn("Routine work:", text)

    def test_an_override_or_a_named_level_wins(self) -> None:
        review = self.types["review"]
        self.assertEqual(delegate.task_model_effort([review], None, "high"), ("session", "high"))
        fixed = {**review, "effort": "low"}
        self.assertEqual(delegate.task_model_effort([review, fixed], None, None), ("session", "low"))

    def test_a_level_that_is_none_of_them_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "odd.md")
            path.write_text(
                "---\ntitle: t\nkinds: any\nmay: m\nnever: n\nfollowup: f\neffort: hard\n---\nbody\n"
            )
            with self.assertRaisesRegex(delegate.DelegateError, "policy"):
                delegate.parse_task_file(path)


class WindowFolderCase(unittest.TestCase):
    """A repository whose window's worktrees folder takes the copies, and a scratch state folder."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name))  # as git names the repository (/private/var on macOS)
        self.repo = self.root / "Development" / "acme-api"
        self.repo.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True, stdin=subprocess.DEVNULL)
        self.shot = self.root / "shot.png"
        self.shot.write_bytes(b"png")
        state = self.root / "state"
        state.mkdir()
        env = mock.patch.dict(
            "os.environ",
            {"BOSUN_STATE_DIR": str(state), "BOSUN_CONFIG_DIR": str(self.root / "config")},
        )
        env.start()
        self.addCleanup(env.stop)

    def entry(self, harness: str) -> dict[str, Any]:
        return {"name": "acme-api", "dir": str(self.repo), "harness": harness, "agent": {"harness": harness}}


class AttachTest(WindowFolderCase):
    """--attach: the file copied where the window reads it, and the task names the copy."""

    def test_profiles_say_which_agents_read_their_worktrees_folder(self) -> None:
        reads = {name: module.PROFILE.reads_worktrees_folder for name, module in agent_state.AGENTS.items()}
        self.assertEqual(reads, {"claude": True, "codex": True, "agy": False})

    def test_a_claude_window_gets_the_path_of_the_copy(self) -> None:
        with mock.patch.object(delegate, "window_entry", return_value=self.entry("claude")):
            copies = delegate.attach_files([str(self.shot)], ["task:2026-12-07/ab12cd"], "acme-api")
        text = delegate_attach.lines(copies)
        copy = (
            self.repo.with_name("acme-api.worktrees")
            / ".bosun-attachments"
            / "task-2026-12-07-ab12cd"
            / "shot.png"
        )
        self.assertEqual(text, f"{delegate_attach.HEADER}\n- {copy}")
        self.assertEqual(copy.read_bytes(), b"png")
        rendered = delegate.render(args(attached=text), [])
        self.assertIn(f"Ask: the ask\n{delegate_attach.HEADER}\n- {copy}", rendered)

    def test_a_hand_over_not_delivered_takes_its_copies_back(self) -> None:
        argv = ["investigate", "--id", "slack:C1/1", "--ask", "a", "--window", "acme-api"]
        folder = self.repo.with_name("acme-api.worktrees") / ".bosun-attachments" / "slack-C1-1"
        for sent, outcome in ((1, None), (OSError("tmux gone"), OSError)):
            with (
                self.subTest(sent=sent),
                mock.patch.object(delegate, "window_entry", return_value=self.entry("claude")),
                mock.patch.object(delegate, "check_ids", return_value={}),
                mock.patch.object(delegate, "check_not_awaiting"),
                mock.patch.object(delegate, "brief_pack", return_value=""),
                mock.patch.object(delegate, "send", side_effect=[sent]) as send,
                mock.patch.object(delegate, "record_delegation") as record,
            ):
                if outcome is None:
                    self.assertEqual(delegate.main([*argv, "--attach", str(self.shot)]), 1)
                else:
                    with self.assertRaises(outcome):
                        delegate.main([*argv, "--attach", str(self.shot)])
                self.assertIn(str(folder / "shot.png"), send.call_args.args[1])  # the task named the copy
                record.assert_not_called()
            self.assertFalse(folder.exists())  # a retry gets shot.png again, not shot-2.png

    def test_a_delivered_hand_over_keeps_its_copies(self) -> None:
        copy = self.root / "kept.png"
        copy.write_bytes(b"x")
        self.assertEqual(delegate.delivered([copy], lambda: 0), 0)
        self.assertTrue(copy.exists())

    def test_an_agy_window_or_an_unknown_window_is_refused_and_nothing_is_copied(self) -> None:
        for entry, why in (
            (self.entry("agy"), "Antigravity windows are not given their worktrees folder"),
            ({}, "lists no window acme-api"),
        ):
            with (
                self.subTest(why=why),
                mock.patch.object(delegate, "window_entry", return_value=entry),
                self.assertRaisesRegex(delegate.DelegateError, why),
            ):
                delegate.attach_files([str(self.shot)], ["task:x"], "acme-api")
        self.assertFalse(self.repo.with_name("acme-api.worktrees").exists())

    def test_an_attach_error_is_a_delegate_error(self) -> None:
        with (
            mock.patch.object(delegate, "window_entry", return_value=self.entry("codex")),
            self.assertRaisesRegex(delegate.DelegateError, "cannot attach .*nothing.png"),
        ):
            delegate.attach_files([str(self.root / "nothing.png")], ["task:x"], "acme-api")

    def test_attach_needs_a_window(self) -> None:
        for argv in (
            ["review", "--id", "task:x", "--ask", "a", "--print", "--attach", str(self.shot)],
            ["--update", "task:x", "--details", "d", "--print", "--attach", str(self.shot)],
            ["--update", "out:x", "--attach", str(self.shot)],
        ):
            with self.subTest(argv=argv), self.assertRaisesRegex(delegate.DelegateError, "needs the window"):
                parsed = delegate.build_parser().parse_args(argv)
                if parsed.update:
                    delegate.check_update_request(parsed)
                else:
                    delegate.check_request(parsed)


class PhotosTest(WindowFolderCase):
    """The photos sent from the phone with an item: copied to its window by every hand-over, refused for an
    agy window (decision:task:2026-12-08/1amcsr/hv7645)."""

    ITEM = "task:2026-12-08/ab12cd"

    def setUp(self) -> None:
        super().setUp()
        self.state = Path(os.environ["BOSUN_STATE_DIR"])
        self.photo("cmd-1-1.jpg")
        self.window_folder = (
            self.repo.with_name("acme-api.worktrees") / ".bosun-attachments" / "task-2026-12-08-ab12cd"
        )

    def photo(self, name: str) -> Path:
        folder = self.state / "phone-attachments" / "task-2026-12-08-ab12cd"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"\xff\xd8\xff" + name.encode())
        return folder / name

    def test_a_hand_over_copies_the_photos_and_lists_every_one(self) -> None:
        with mock.patch.object(delegate, "window_entry", return_value=self.entry("claude")):
            listed, made = delegate.copies_for([self.ITEM], "acme-api", None, [])
            self.assertEqual(listed, [self.window_folder / "cmd-1-1.jpg"])
            self.assertEqual(made, listed)
            self.assertEqual(listed[0].read_bytes(), b"\xff\xd8\xffcmd-1-1.jpg")
            again, made_again = delegate.copies_for([self.ITEM], "acme-api", None, [])
        self.assertEqual((again, made_again), (listed, []))  # a hand-over again lists them, copies nothing

    def test_an_update_lists_only_the_photos_new_to_the_window(self) -> None:
        with mock.patch.object(delegate, "window_entry", return_value=self.entry("codex")):
            delegate.copies_for([self.ITEM], "acme-api", None, [])
            self.photo("cmd-2-1.jpg")  # a reply's photo
            listed, made = delegate.copies_for([self.ITEM], "acme-api", None, [], update=True)
        self.assertEqual(listed, [self.window_folder / "cmd-2-1.jpg"])
        self.assertEqual(made, listed)

    def test_an_item_without_photos_takes_only_its_attachments(self) -> None:
        with mock.patch.object(delegate, "window_entry", return_value=self.entry("agy")):
            self.assertEqual(delegate.copies_for(["task:2026-12-08/zz9999"], "acme-api", None, []), ([], []))

    def test_an_agy_window_is_refused_before_anything_is_copied(self) -> None:
        argv = [
            "investigate",
            "--id",
            self.ITEM,
            "--ask",
            "a",
            "--window",
            "acme-api",
            "--attach",
            str(self.shot),
        ]
        with (
            mock.patch.object(delegate, "window_entry", return_value=self.entry("agy")),
            mock.patch.object(delegate, "check_ids", return_value={}),
            mock.patch.object(delegate, "check_not_awaiting"),
            mock.patch.object(delegate, "send") as send,
            self.assertRaisesRegex(
                delegate.DelegateError,
                f"{self.ITEM} has photos from the phone, and Antigravity windows .* hand it to a "
                "Claude Code or Codex window",
            ),
        ):
            delegate.main(argv)
        send.assert_not_called()
        self.assertFalse(self.repo.with_name("acme-api.worktrees").exists())

    def test_the_hand_over_names_the_photos_and_takes_them_back_when_not_delivered(self) -> None:
        argv = ["investigate", "--id", self.ITEM, "--ask", "a", "--window", "acme-api"]
        with (
            mock.patch.object(delegate, "window_entry", return_value=self.entry("claude")),
            mock.patch.object(delegate, "check_ids", return_value={}),
            mock.patch.object(delegate, "check_not_awaiting"),
            mock.patch.object(delegate, "brief_pack", return_value=""),
            mock.patch.object(delegate, "send", return_value=1) as send,
        ):
            self.assertEqual(delegate.main(argv), 1)
        self.assertIn(
            f"{delegate_attach.HEADER}\n- {self.window_folder / 'cmd-1-1.jpg'}", send.call_args.args[1]
        )
        self.assertFalse(self.window_folder.exists())
