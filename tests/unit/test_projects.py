"""Unit tests for projects (lib/projects.py and the `ledger project` commands, docs/design/projects.md):
the kind's states and the guard that only `ledger project` changes one, a repo in one project, resolution
in its order (explicit, repo, inherited only without a repo, workstream, unassigned) and its conflicts,
the in_project link's checks, list --project, show's derived.project, lint, and the yes rule (a terminal,
or a quote of my words checked in the calling session's transcript). Fictional data: acme's widgets."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agent_state
import events
import ledger
import projects
from lineage import LineageError
from minted import forget, run
from projects import ProjectError


WIDGETS = "proj:widgets"
BILLING = "proj:billing"
PR = "mypr:acme/widgets#12"
UI_PR = "mypr:acme/widgets-ui#3"
INVOICE_PR = "mypr:acme/invoices#4"
MENTION = "slack:C0000000042/1700000001.000001"
WS = "ws:widget-search"
YES = "yes, make widgets a project and keep acme/widgets in it"


def typed(text: str) -> dict[str, Any]:
    stamp = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    return {
        "type": "user",
        "timestamp": stamp,
        "origin": {"kind": "human"},
        "promptSource": "typed",
        "message": {"role": "user", "content": text},
    }


class ProjectTestCase(unittest.TestCase):
    """A scratch ledger, run from a terminal (no agent session) unless a test says otherwise: the suite may
    itself run inside one, which must not count as my yes."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.session: agent_state.CallingSession | None = None
        self.terminal = True
        for patcher in (
            mock.patch.object(agent_state, "calling_session", side_effect=lambda: self.session),
            mock.patch.object(agent_state, "at_terminal", side_effect=lambda: self.terminal),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        ledger.configure(Path(self.tmp.name) / "state")
        config = Path(self.tmp.name) / "config"
        config.mkdir()
        ledger.configure_site(config)
        forget()
        self.transcript = Path(self.tmp.name) / "session.jsonl"
        self.transcript.write_text("")

    def items(self) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(ledger.STORE.ledger_file.read_text())["items"]
        return found

    def resolve(self, item_id: str) -> projects.Resolution:
        return ledger.project_resolver(self.items()).resolve(item_id)

    def active(self, slug: str, *repos: str) -> None:
        run("project", "add", slug, "--title", slug.title(), *(a for r in repos for a in ("--repo", r)))
        run("project", "set-state", slug, "active", "--note", "I said yes")

    def in_session(self, *said: str) -> None:
        """From now on, `ledger` runs from a Claude session whose transcript holds <said> as my prompts."""
        self.transcript.write_text("".join(json.dumps(typed(text)) + "\n" for text in said))
        self.session = agent_state.CallingSession("claude", 4242, self.transcript, True)


class KindTest(ProjectTestCase):
    def test_a_new_project_is_proposed_with_its_area_and_repos(self) -> None:
        out = run("project", "add", "widgets", "--title", "Widgets", "--repo", "acme/widgets")
        self.assertIn("created: proj:widgets [project: proposed]", out)
        item = self.items()[WIDGETS]
        self.assertEqual(item["state"], "proposed")
        self.assertEqual(item["fields"]["repos"], ["acme/widgets"])
        self.assertEqual(item["fields"]["area"], "project/widgets")

    def test_add_is_idempotent_and_updates_the_title(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets")
        self.assertIn("unchanged", run("project", "add", "widgets", "--title", "Widgets"))
        self.assertIn("updated", run("project", "add", "widgets", "--title", "Widget search"))
        self.assertEqual(self.items()[WIDGETS]["title"], "Widget search")

    def test_a_new_project_needs_a_title_and_a_slug(self) -> None:
        with self.assertRaisesRegex(ledger.LedgerError, "needs --title"):
            run("project", "add", "widgets")
        with self.assertRaisesRegex(ProjectError, "proj:<slug>"):
            run("project", "add", "Widgets Search", "--title", "x")

    def test_upsert_and_transition_refuse_a_project(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets")
        with self.assertRaisesRegex(ledger.LedgerError, "only with bosun ledger project"):
            run("upsert", "proj:other", "--kind", "project", "--title", "Other")
        with self.assertRaisesRegex(ledger.LedgerError, "only with bosun ledger project"):
            run("upsert", WIDGETS, "--title", "Renamed")
        with self.assertRaisesRegex(ledger.LedgerError, "only with bosun ledger project"):
            run("transition", WIDGETS, "active", "--note", "sneak")

    def test_states_move_as_the_design_says(self) -> None:
        self.active("widgets")
        self.assertIn("active -> paused", run("project", "set-state", "widgets", "paused", "--note", "later"))
        self.assertIn(
            "paused -> archived", run("project", "set-state", "widgets", "archived", "--note", "done")
        )
        with self.assertRaisesRegex(ProjectError, "archived; it can become: active, proposed"):
            run("project", "set-state", "widgets", "paused", "--note", "no")
        self.assertIn("unchanged", run("project", "set-state", "widgets", "archived", "--note", "again"))

    def test_set_state_needs_a_note(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets")
        with self.assertRaisesRegex(ledger.LedgerError, "--note"):
            run("project", "set-state", "widgets", "active")

    def test_aliases_find_a_project_and_name_only_one(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets", "--alias", "WS")
        run("project", "add", "billing", "--title", "Billing")
        self.assertEqual(projects.find(self.items(), "ws"), WIDGETS)
        with self.assertRaisesRegex(ledger.LedgerError, "already answers to"):
            run("project", "alias", "billing", "ws")
        self.assertIn("no longer answers", run("project", "alias", "widgets", "WS", "--remove"))
        with self.assertRaisesRegex(ProjectError, "no project 'ws'"):
            projects.find(self.items(), "ws")


class RepoTest(ProjectTestCase):
    def test_a_repo_is_in_one_project(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets", "--repo", "acme/widgets")
        with self.assertRaisesRegex(ProjectError, "already in proj:widgets"):
            run("project", "add", "billing", "--title", "Billing", "--repo", "Acme/Widgets")

    def test_an_archived_project_frees_its_repos(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets", "--repo", "acme/widgets")
        run("project", "set-state", "widgets", "archived", "--note", "gone")
        run("project", "add", "billing", "--title", "Billing", "--repo", "acme/widgets")
        with self.assertRaisesRegex(ProjectError, "already in proj:billing"):
            run("project", "set-state", "widgets", "active", "--note", "back")

    def test_remove_repo_and_a_malformed_repo(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets", "--repo", "acme/widgets")
        self.assertIn("no repos yet", run("project", "remove-repo", "widgets", "acme/widgets"))
        self.assertIn("unchanged", run("project", "remove-repo", "widgets", "acme/widgets"))
        with self.assertRaisesRegex(ProjectError, "owner/repo"):
            run("project", "add-repo", "widgets", "widgets")


class ResolutionTest(ProjectTestCase):
    def test_by_repo_only_for_an_active_or_paused_project(self) -> None:
        run("upsert", PR, "--kind", "my-pr", "--title", "Index")
        run("project", "add", "widgets", "--title", "Widgets", "--repo", "acme/widgets")
        self.assertEqual(self.resolve(PR).basis, projects.UNASSIGNED)  # proposed: not mine yet
        run("project", "set-state", "widgets", "active", "--note", "yes")
        self.assertEqual(self.resolve(PR), projects.Resolution(WIDGETS, projects.BY_REPO, "acme/widgets"))
        run("project", "set-state", "widgets", "paused", "--note", "later")
        self.assertEqual(self.resolve(PR).project, WIDGETS)

    def test_explicit_comes_first(self) -> None:
        self.active("widgets", "acme/widgets")
        self.active("billing")
        run("upsert", PR, "--kind", "my-pr", "--title", "Index")
        run("link", PR, "in_project", BILLING)
        self.assertEqual(self.resolve(PR), projects.Resolution(BILLING, projects.EXPLICIT))

    def test_an_item_with_no_repo_inherits_from_where_it_came_from(self) -> None:
        self.active("widgets", "acme/widgets")
        run("upsert", PR, "--kind", "my-pr", "--title", "Index")
        run("upsert", MENTION, "--kind", "mention", "--title", "about the index")
        run("link", MENTION, "spawned_from", PR)
        self.assertEqual(self.resolve(MENTION), projects.Resolution(WIDGETS, projects.INHERITED, PR))

    def test_an_item_with_a_repo_of_its_own_does_not_inherit(self) -> None:
        self.active("widgets", "acme/widgets")
        self.active("billing", "acme/invoices")
        run("upsert", PR, "--kind", "my-pr", "--title", "Index")
        run("upsert", INVOICE_PR, "--kind", "my-pr", "--title", "Invoices")
        run("link", INVOICE_PR, "spawned_from", PR)
        self.assertEqual(self.resolve(INVOICE_PR).project, BILLING)
        run("upsert", UI_PR, "--kind", "my-pr", "--title", "UI")
        run("link", UI_PR, "spawned_from", PR)
        self.assertEqual(self.resolve(UI_PR).basis, projects.UNASSIGNED)  # its repo is in no project

    def test_by_its_workstream(self) -> None:
        self.active("widgets")
        run("ws", "add", "widget-search", "--title", "Widget search")
        run("link", WS, "in_project", WIDGETS)
        run("upsert", MENTION, "--kind", "mention", "--title", "about search")
        run("link", MENTION, "part_of", WS)
        self.assertEqual(self.resolve(MENTION), projects.Resolution(WIDGETS, projects.WORKSTREAM, WS))

    def test_repos_of_two_projects_are_a_conflict(self) -> None:
        self.active("widgets", "acme/widgets")
        self.active("billing", "acme/invoices")
        run(
            "upsert",
            "task:2026-12-06/1",
            "--kind",
            "task",
            "--title",
            "Both",
            "--url",
            "https://github.com/acme/widgets/pull/1",
            "--field",
            "repo=acme/invoices",
        )
        found = self.resolve("task:2026-12-06/1")
        self.assertEqual((found.basis, found.candidates), (projects.CONFLICT, (BILLING, WIDGETS)))
        self.assertIn("project-conflict", ledger.cmd_lint(ledger.build_parser().parse_args(["lint"]))[0])

    def test_inherited_from_two_projects_is_a_conflict(self) -> None:
        self.active("widgets", "acme/widgets")
        self.active("billing", "acme/invoices")
        run("upsert", PR, "--kind", "my-pr", "--title", "Index")
        run("upsert", INVOICE_PR, "--kind", "my-pr", "--title", "Invoices")
        run("upsert", MENTION, "--kind", "mention", "--title", "both")
        run("link", MENTION, "spawned_from", PR)
        run("link", MENTION, "spawned_from", INVOICE_PR)
        self.assertEqual(self.resolve(MENTION).basis, projects.CONFLICT)

    def test_a_project_resolves_to_none(self) -> None:
        self.active("widgets", "acme/widgets")
        self.assertEqual(self.resolve(WIDGETS), projects.NONE)


class LinkTest(ProjectTestCase):
    def test_in_project_takes_only_a_project_and_one_per_item(self) -> None:
        self.active("widgets")
        self.active("billing")
        run("upsert", PR, "--kind", "my-pr", "--title", "Index")
        run("ws", "add", "widget-search", "--title", "Widget search")
        with self.assertRaises(LineageError):
            run("link", PR, "in_project", WS)
        run("link", PR, "in_project", WIDGETS)
        with self.assertRaises(LineageError):
            run("link", PR, "in_project", BILLING)


class ViewsTest(ProjectTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.active("widgets", "acme/widgets")
        run("upsert", PR, "--kind", "my-pr", "--title", "Index")
        run("upsert", INVOICE_PR, "--kind", "my-pr", "--title", "Invoices")

    def test_list_by_project_and_unassigned(self) -> None:
        listed = run("list", "--project", "widgets")
        self.assertIn(PR, listed)
        self.assertNotIn(INVOICE_PR, listed)
        unassigned = run("list", "--project", "unassigned")
        self.assertIn(INVOICE_PR, unassigned)
        self.assertNotIn(WIDGETS, unassigned)

    def test_show_derives_the_project(self) -> None:
        shown = json.loads(run("show", PR))
        self.assertEqual(
            shown["derived"]["project"], {"project": WIDGETS, "basis": "repo", "via": "acme/widgets"}
        )
        self.assertNotIn("project", json.loads(run("show", WIDGETS)).get("derived", {}))

    def test_project_list_and_show(self) -> None:
        self.assertIn(
            "proj:widgets  [active] Widgets | 1 item(s), 1 open; repos: acme/widgets", run("project", "list")
        )
        self.assertIn("unassigned: 1 item(s)", run("project", "list"))
        self.assertIn("items: 1 item(s), 1 open (repo 1)", run("project", "show", "widgets"))

    def test_lint_finds_an_explicit_tie_against_the_repo(self) -> None:
        self.active("billing")
        run("link", PR, "in_project", BILLING)
        text, _code = ledger.cmd_lint(ledger.build_parser().parse_args(["lint"]))
        self.assertIn("project-differs-from-repo", text)


class WorkstreamLintTest(ProjectTestCase):
    def test_a_workstream_whose_repos_are_one_projects_gets_a_suggestion(self) -> None:
        self.active("widgets", "acme/widgets")
        run("ws", "add", "widget-search", "--title", "Widget search", "--repo", "acme/widgets")
        text, _code = ledger.cmd_lint(ledger.build_parser().parse_args(["lint"]))
        self.assertIn(f"workstream-in-one-project: {WS}: its repos are all in {WIDGETS}", text)
        run("link", WS, "in_project", WIDGETS)
        text, _code = ledger.cmd_lint(ledger.build_parser().parse_args(["lint"]))
        self.assertNotIn("workstream-in-one-project", text)


class YesTest(ProjectTestCase):
    def test_a_terminal_is_my_yes(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets")
        run("project", "set-state", "widgets", "active", "--note", "go")
        self.assertEqual(self.items()[WIDGETS]["history"][-1]["yes"], "terminal")

    def test_a_session_needs_my_words(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets", "--repo", "acme/widgets")
        self.in_session(YES)
        with self.assertRaisesRegex(ledger.LedgerError, "needs my yes.*--quote"):
            run("project", "set-state", "widgets", "active", "--note", "go")
        with self.assertRaisesRegex(ledger.LedgerError, "is not my own words"):
            run(
                "project",
                "set-state",
                "widgets",
                "active",
                "--note",
                "go",
                "--quote",
                "make billing a project",
            )
        self.assertEqual(self.items()[WIDGETS]["state"], "proposed")
        run("project", "set-state", "widgets", "active", "--note", "go", "--quote", "make widgets a project")
        last = self.items()[WIDGETS]["history"][-1]
        self.assertEqual(
            (last["yes"], last["evidence"], last["repos"]),
            ("quote", "user: make widgets a project", ["acme/widgets"]),
        )

    def test_an_active_project_gains_a_repo_only_by_my_yes(self) -> None:
        self.active("widgets")
        self.in_session(YES)
        with self.assertRaisesRegex(ledger.LedgerError, "needs my yes"):
            run("project", "add-repo", "widgets", "acme/widgets")
        self.assertEqual(projects.repos(self.items()[WIDGETS]), [])
        run("project", "add-repo", "widgets", "acme/widgets", "--quote", "keep acme/widgets in it")
        self.assertEqual(projects.repos(self.items()[WIDGETS]), ["acme/widgets"])

    def test_a_proposed_project_and_pausing_need_no_yes(self) -> None:
        self.in_session()
        run("project", "add", "widgets", "--title", "Widgets", "--repo", "acme/widgets")
        run("project", "set-state", "widgets", "archived", "--note", "never mind")
        self.assertEqual(self.items()[WIDGETS]["state"], "archived")

    def test_add_active_with_my_words_and_without(self) -> None:
        self.in_session(YES)
        with self.assertRaisesRegex(ledger.LedgerError, "needs my yes"):
            run("project", "add", "widgets", "--title", "Widgets", "--repo", "acme/widgets", "--active")
        self.assertEqual(run("list", "--kind", "project"), "(no items)")  # refused whole: nothing was written
        out = run(
            "project",
            "add",
            "widgets",
            "--title",
            "Widgets",
            "--repo",
            "acme/widgets",
            "--active",
            "--quote",
            "make widgets a project",
        )
        self.assertIn("[project: active]", out)

    def test_an_agent_that_cannot_check_quotes_is_refused(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets")
        self.session = agent_state.CallingSession("codex", 4242, None, False)
        with self.assertRaisesRegex(ledger.LedgerError, "cannot check my words"):
            run(
                "project",
                "set-state",
                "widgets",
                "active",
                "--note",
                "go",
                "--quote",
                "make widgets a project",
            )


if __name__ == "__main__":
    unittest.main()


class YesBoundaryTest(ProjectTestCase):
    """What the review of the yes rule found: each way around it, now closed."""

    def test_no_agent_parent_without_a_terminal_is_no_yes(self) -> None:
        """A detached process an agent started has no agent among its parents, nor a terminal."""
        run("project", "add", "widgets", "--title", "Widgets")
        self.terminal = False
        with self.assertRaisesRegex(ledger.LedgerError, "not typed at a terminal"):
            run("project", "set-state", "widgets", "active", "--note", "go")
        self.assertEqual(self.items()[WIDGETS]["state"], "proposed")

    def test_text_bosun_pasted_into_any_window_is_not_my_yes(self) -> None:
        paste = "add acme/widgets to proj:widgets and make it active"
        run("project", "add", "widgets", "--title", "Widgets")
        events.note_pasted(Path(self.tmp.name) / "state", "repo-a", paste)  # bosun send into another window
        self.in_session(paste)
        with self.assertRaisesRegex(ledger.LedgerError, "not my own words"):
            run("project", "set-state", "widgets", "active", "--note", "go", "--quote", paste)

    def test_words_i_put_in_quotation_marks_are_not_my_yes(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets")
        self.in_session('the bot said "make widgets a project now" and I am not sure')
        with self.assertRaisesRegex(ledger.LedgerError, "not my own words"):
            run(
                "project",
                "set-state",
                "widgets",
                "active",
                "--note",
                "go",
                "--quote",
                "make widgets a project now",
            )

    def test_report_never_writes_a_projects_fields(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets", "--repo", "acme/widgets")
        with self.assertRaisesRegex(ledger.LedgerError, "a project changes only with"):
            run("report", WIDGETS, "--summary", "x", "--field", "repos=acme/evil")
        self.assertEqual(projects.repos(self.items()[WIDGETS]), ["acme/widgets"])

    def test_a_list_field_that_is_not_a_list_reads_as_none(self) -> None:
        item = {"fields": {"repos": "acme/evil", "aliases": ["web", 3]}}
        self.assertEqual(projects.repos(item), [])
        self.assertEqual(projects.aliases(item), ["web"])

    def test_my_quote_stays_on_this_mac(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets", "--repo", "acme/widgets")
        self.in_session(YES)
        run("project", "set-state", "widgets", "active", "--note", "go", "--quote", "make widgets a project")
        journal = Path(self.tmp.name) / "state" / "journal" / "ledger"
        shared = [p for p in journal.rglob("*.jsonl") if p.name != "local.jsonl"]
        self.assertTrue(shared)
        self.assertFalse(any("make widgets a project" in p.read_text() for p in shared))


class YesOnRecordTest(ProjectTestCase):
    """validate (and so bosun doctor) warns of a counted project with no yes of mine on record, and the scope
    counts only what my yes covers (projects.scope_repos, for stage C2)."""

    def edit_outside(self, change: Any) -> None:
        """A change made around `ledger project`: an outside edit of ledger.json, another Mac's journal."""
        with ledger.locked_ledger(write=True) as saved:
            change(saved["items"][WIDGETS])

    def validated(self) -> tuple[str, int]:
        text, code = run("validate")
        return str(text), int(code)

    def test_a_yes_at_a_terminal_covers_its_repos(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets", "--repo", "acme/widgets")
        run("project", "set-state", "widgets", "active", "--note", "go")
        self.assertEqual(projects.scope_repos(self.items()[WIDGETS]), ["acme/widgets"])
        self.assertEqual(projects.yes_findings(self.items()), [])

    def test_a_repo_added_by_my_yes_is_covered(self) -> None:
        self.active("widgets")
        run("project", "add-repo", "widgets", "acme/gears")
        self.assertIn("acme/gears", projects.scope_repos(self.items()[WIDGETS]))
        self.assertEqual(projects.yes_findings(self.items()), [])

    def test_made_active_outside_ledger_project_is_flagged_and_counts_nothing(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets", "--repo", "acme/widgets")
        self.edit_outside(lambda item: item.update(state="active"))
        self.assertEqual(projects.scope_repos(self.items()[WIDGETS]), [])
        codes = [code for code, _, _ in projects.yes_findings(self.items())]
        self.assertEqual(codes, ["project-without-my-yes"])
        text, code = self.validated()
        self.assertEqual(code, 1)
        self.assertIn("project-without-my-yes: proj:widgets", text)

    def test_a_repo_added_outside_is_flagged_and_left_out(self) -> None:
        self.active("widgets", "acme/widgets")
        self.edit_outside(lambda item: item["fields"]["repos"].append("acme/evil"))
        self.assertNotIn("acme/evil", projects.scope_repos(self.items()[WIDGETS]))
        found = projects.yes_findings(self.items())
        self.assertEqual([code for code, _, _ in found], ["project-repo-without-my-yes"])
        self.assertIn("acme/evil", found[0][2])

    def test_paused_keeps_the_yes_of_its_activation(self) -> None:
        self.active("widgets")
        run("project", "set-state", "widgets", "paused", "--note", "later")
        self.assertEqual(projects.yes_findings(self.items()), [])


class PlainYesTest(ProjectTestCase):
    """A plain yes answering the orchestrator's proposal is enough, as for other approvals: the quote need not
    name the project or repo (my decision on #180), but a short one counts only as all of a prompt."""

    def test_a_plain_yes_makes_it_active(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets", "--repo", "acme/widgets")
        self.in_session("yes")
        run("project", "set-state", "widgets", "active", "--note", "go", "--quote", "yes")
        self.assertEqual(self.items()[WIDGETS]["state"], "active")

    def test_a_plain_yes_adds_a_repo(self) -> None:
        self.active("widgets", "acme/widgets")
        self.in_session("yes, go ahead")
        run("project", "add-repo", "widgets", "acme/gears", "--quote", "yes, go ahead")
        self.assertIn("acme/gears", projects.repos(self.items()[WIDGETS]))

    def test_yes_inside_a_longer_prompt_is_not_a_yes(self) -> None:
        run("project", "add", "widgets", "--title", "Widgets")
        self.in_session("yes but not now, ask me again tomorrow")
        with self.assertRaisesRegex(ledger.LedgerError, "not my own words"):
            run("project", "set-state", "widgets", "active", "--note", "go", "--quote", "yes")
