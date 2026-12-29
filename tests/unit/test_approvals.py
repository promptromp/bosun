"""Unit tests for approvals (lib/approvals.py, the ledger's propose/approve/approvals, and the
guard's --approvals and --permission-request hooks): exact matching, quote verification against
transcripts, single use, standing classes, and that nothing changes with the flag off."""

from __future__ import annotations

import contextlib
import io
import json
import shlex
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import activity
import agent_state
import approval_words
import approvals
import claude_state
import events
import guard
import ledger
import minted
import update_gate


PR = "mypr:acme/exporter#102"
PR_URL = "https://github.com/acme/exporter/pull/102"
MERGE = f"gh pr merge {PR_URL} --squash"
READY = f"gh pr ready {PR_URL}"
OTHER_PR = "mypr:acme/exporter#103"
CHANNEL = "C0000000001"
OTHER_CHANNEL = "C0000000009"
DM = "D0000000001"
THREAD = "1700000090.000090"
REVIEWER = "U0000000002"
STRANGER = "U0000000003"
SEND = "mcp__plugin_slack_slack__slack_send_message"
TEXT = f"<@{REVIEWER}> could you take another look at {PR_URL}? Fixed the footer."
TOUCH = "touch /tmp/acme-approved.txt"
QUOTE = "1 and 3 yes"
SENT_REF = f"https://acme.slack.com/archives/{CHANNEL}/p1700000100000100"


def run(*argv: str) -> Any:
    """A ledger command; it remembers the outreach it made (minted.made)."""
    return minted.run(*argv)


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def typed(text: str, moment: datetime, **extra: Any) -> dict[str, Any]:
    return {
        "type": "user",
        "timestamp": stamp(moment),
        "origin": {"kind": "human"},
        "promptSource": "typed",
        "message": {"role": "user", "content": text},
        **extra,
    }


def tool_result(text: str, moment: datetime) -> dict[str, Any]:
    return {
        "type": "user",
        "timestamp": stamp(moment),
        "message": {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "t1", "content": text}],
        },
    }


class ApprovalsTestCase(unittest.TestCase):
    """A scratch ledger with my PR, and a transcript file for the session. `ledger approve` runs from
    no agent's session (a terminal) unless a test says otherwise: the suite itself may run inside one,
    which must not count."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.approving_in(None)
        self.state = Path(self.tmp.name) / "state"
        ledger.configure(self.state)
        minted.forget()
        self.transcript = Path(self.tmp.name) / "session.jsonl"
        self.transcript.write_text("")
        run("upsert", PR, "--kind", "my-pr", "--title", "VAT breakdown", "--url", PR_URL)
        self.env = {
            "BOSUN_STATE_DIR": str(self.state),
            "BOSUN_ORCHESTRATOR": "orchestrator",
            "BOSUN_APPROVALS_ENABLED": "1",
            # touch stands in for an outward command (the headless check does the same)
            "BOSUN_APPROVALS_GATED_COMMANDS": "touch, acme-deploy run",
        }

    def approving_in(self, session: agent_state.CallingSession | None) -> None:
        """Run `ledger approve` from <session>, as the agent session that ran it; None: from a terminal."""
        patcher = mock.patch.object(agent_state, "calling_session", return_value=session)
        patcher.start()
        self.addCleanup(patcher.stop)

    @property
    def review_request_id(self) -> str:
        """The first outreach this test made for PR (a review request, in the standing tests)."""
        return minted.made(PR)

    def say(self, *entries: dict[str, Any]) -> None:
        with self.transcript.open("a") as fh:
            for entry in entries:
                fh.write(json.dumps(entry) + "\n")

    def item(self, item_id: str) -> dict[str, Any]:
        item: dict[str, Any] = json.loads(ledger.STORE.ledger_file.read_text())["items"][item_id]
        return item

    def propose_touch(self, item_id: str = PR, command: str = TOUCH) -> None:
        run("propose", item_id, "--run", command)

    def event(self, tool: str, **tool_input: Any) -> dict[str, Any]:
        return {"tool_name": tool, "tool_input": tool_input, "transcript_path": str(self.transcript)}

    def respond(self, mode: str, event: dict[str, Any], **env: str) -> dict[str, Any] | None:
        result = guard.respond(mode, event, {**self.env, **env})
        ledger.configure(self.state)  # the guard configured it the same way; keep tests explicit
        return result

    def allowed(self, event: dict[str, Any], **env: str) -> bool:
        return self.respond("--permission-request", event, **env) is not None

    def denial(self, event: dict[str, Any], **env: str) -> str | None:
        result = self.respond("--approvals", event, **env)
        return str(result["permissionDecisionReason"]) if result else None


class MatchingTest(unittest.TestCase):
    def test_slack_text_is_whitespace_normalized_but_otherwise_exact(self) -> None:
        spec = approvals.slack_spec(CHANNEL, "Hi  there,\nPR is up", THREAD)
        call = {"channel_id": CHANNEL, "thread_ts": THREAD, "message": "Hi there, PR is up\n"}
        self.assertTrue(approvals.call_matches(spec, SEND, call))
        self.assertFalse(approvals.call_matches(spec, SEND, {**call, "message": "hi there, PR is up"}))
        self.assertFalse(approvals.call_matches(spec, SEND, {**call, "message": "Hi there, PR is up!"}))

    def test_slack_channel_thread_and_broadcast_must_match(self) -> None:
        spec = approvals.slack_spec(CHANNEL, "ok", THREAD)
        call = {"channel_id": CHANNEL, "thread_ts": THREAD, "message": "ok"}
        self.assertFalse(approvals.call_matches(spec, SEND, {**call, "channel_id": OTHER_CHANNEL}))
        self.assertFalse(approvals.call_matches(spec, SEND, {**call, "thread_ts": ""}))
        self.assertFalse(approvals.call_matches(spec, SEND, {**call, "reply_broadcast": True}))
        top_level = approvals.slack_spec(CHANNEL, "ok")
        self.assertFalse(approvals.call_matches(top_level, SEND, call))
        self.assertTrue(approvals.call_matches(top_level, SEND, {"channel_id": CHANNEL, "message": "ok"}))
        # the same tool under another server name
        self.assertTrue(approvals.call_matches(spec, "mcp__claude_ai_Slack__slack_send_message", call))

    def test_commands_match_exactly(self) -> None:
        spec = approvals.run_spec(f"  {TOUCH} ")
        self.assertTrue(approvals.call_matches(spec, "Bash", {"command": TOUCH}))
        self.assertFalse(approvals.call_matches(spec, "Bash", {"command": f"{TOUCH} && rm -rf /tmp/x"}))
        self.assertFalse(approvals.call_matches(spec, "Bash", {"command": TOUCH.replace("touch", "touch  ")}))

    def test_mcp_tool_and_arguments_match_exactly(self) -> None:
        spec = approvals.mcp_spec("jira_add_comment", {"issue_key": "EXP-1", "comment": "done"})
        tool = "mcp__acme-tracker__jira_add_comment"
        self.assertTrue(approvals.call_matches(spec, tool, {"comment": "done", "issue_key": "EXP-1"}))
        self.assertFalse(approvals.call_matches(spec, tool, {"issue_key": "EXP-1", "comment": "done!"}))
        self.assertFalse(approvals.call_matches(spec, "mcp__acme-tracker__jira_edit_comment", spec["args"]))

    def test_the_hash_follows_the_compared_spec(self) -> None:
        one = approvals.slack_spec(CHANNEL, "a  b")
        self.assertEqual(approvals.spec_hash(one), approvals.spec_hash(approvals.slack_spec(CHANNEL, "a b")))
        self.assertNotEqual(
            approvals.spec_hash(one), approvals.spec_hash(approvals.slack_spec(CHANNEL, "a c"))
        )

    def test_terminal_states_agree_with_the_ledger(self) -> None:
        self.assertEqual(
            {kind: set(states) for kind, states in approvals.TERMINAL_STATES.items()},
            {kind: set(spec["terminal"]) for kind, spec in ledger.KINDS.items()},
        )


class QuoteRuleTest(unittest.TestCase):
    """What the code checks of my approval (approval_words.approval_quote_in, QUOTE_RULE): that the quote is
    my words, all of a prompt or at least MIN_QUOTE_CHARS of its whole words, outside quotation marks.
    Whether they say yes is the orchestrator's judgment (orchestrator/policy.md; evals/approvals/)."""

    def counts(self, quote: str, *prompts: str) -> bool:
        return approval_words.approval_quote_in(quote, prompts)

    def test_a_whole_prompt_or_enough_whole_words_of_one(self) -> None:
        prompt = "1 and 3 YES, 2 skip; also check why the exporter's CI is red today"
        self.assertTrue(self.counts("1 and 3 yes", prompt))
        self.assertTrue(self.counts("1 and 3", "  1 and\n3 "))
        self.assertTrue(self.counts("\uff59\uff45\uff53", "yes"))  # fullwidth letters are letters (NFKC)
        for quote in ("e", "today", "es, 2 skip", "1 and 3 ye", "yes"):
            with self.subTest(quote=quote):
                self.assertFalse(self.counts(quote, prompt))
        self.assertFalse(self.counts("yes and look", "yes", "and look"))  # across two prompts

    def test_quoted_text_is_someone_elses(self) -> None:
        self.assertFalse(self.counts("ok, ship it", 'Dana wrote "ok, ship it" on the PR'))
        self.assertFalse(self.counts("ok, ship it", "Dana wrote \u201cok, ship it\u201d on the PR"))
        self.assertFalse(self.counts("lgtm", "she said 'lgtm' to me"))
        self.assertTrue(self.counts("yes, send it", 'yes, send it to Dana: she asked for "the summary"'))
        self.assertTrue(self.counts("ok, it's fine to send it", "ok, it's fine to send it"))  # apostrophes

    def test_a_statement_needs_only_whole_words(self) -> None:
        """approval_words.words_in, which an ontology quote of my words uses: no length, and quoted text kept
        (a statement may quote a name)."""
        prompt = 'Yes: smoke tests gate every release, the job is "nightly-export".'
        self.assertTrue(approval_words.words_in("smoke  tests gate", [prompt]))
        self.assertTrue(approval_words.words_in("yes", ["other", prompt]))
        self.assertTrue(approval_words.words_in('the job is "nightly-export"', [prompt]))
        for quote in ("moke tests", "every relea", "e", ""):
            with self.subTest(quote=quote):
                self.assertFalse(approval_words.words_in(quote, [prompt]))

    def test_text_bosun_pasted_is_compared_as_typed(self) -> None:
        self.assertTrue(self.counts("yes", "<pasted_content>yes</pasted_content>"))
        self.assertFalse(self.counts("...", "..."))


class GatedTest(unittest.TestCase):
    def gated(self, tool: str, **tool_input: Any) -> bool:
        return guard.outward_call({"tool_name": tool, "tool_input": tool_input}) is not None

    def test_outward_calls_are_gated(self) -> None:
        for tool in [
            SEND,
            "mcp__claude_ai_Slack__slack_schedule_message",
            "mcp__plugin_slack_slack__slack_add_reaction",
            "mcp__plugin_slack_slack__slack_create_canvas",
            "mcp__acme-tracker__jira_transition_issue",
            "mcp__acme-tracker__confluence_add_comment",
            "mcp__acme-ci__restart_build",
            "mcp__acme-ci__promote_build",
        ]:
            with self.subTest(tool=tool):
                self.assertTrue(self.gated(tool))
        for command in [
            "gh pr merge https://github.com/acme/exporter/pull/1 --squash",
            "gh pr ready 1",
            "gh pr update-branch https://github.com/acme/exporter/pull/1",
            "gh api repos/acme/exporter/pulls/1",
            "cd /tmp && git push origin main",
            "gh pr view 1 && gh pr comment 1 --body hi",
            "timeout 120 gh pr merge https://github.com/acme/exporter/pull/1 --squash 2>&1 | tail -2",
            "env GH_DEBUG=1 nohup git push origin main",
            # git's own options before the subcommand, a full path, a substitution, a shell wrapper
            "git -C /Users/me/Development/exporter push origin HEAD:main",
            "git -c core.sshCommand=ssh --git-dir=/x/.git push origin main",
            "/usr/bin/git push origin main",
            "echo `gh pr merge 1 --squash`",
            'echo "$(gh pr comment 1 --body hi)"',
            "bash -c 'gh pr merge 1 --squash'",
            'eval "git push origin main"',
            # the other outward gh commands
            "gh pr create --fill",
            "gh issue comment 3 --body hi",
            "gh issue create --title t --body b",
            "gh issue edit 3 --add-label bug",
            "gh issue close 3",
            "gh release create v1.2.0",
            "gh workflow run ci.yml",
            "gh run rerun 12345",
        ]:
            with self.subTest(command=command):
                self.assertTrue(self.gated("Bash", command=command))

    def test_reads_are_not_gated(self) -> None:
        for tool in [
            "mcp__plugin_slack_slack__slack_read_thread",
            "mcp__acme-tracker__jira_get_issue",
            "mcp__acme-deploy__get_build",
        ]:
            with self.subTest(tool=tool):
                self.assertFalse(self.gated(tool))
        for command in [
            "gh pr view 1 --json state",
            "bosun ledger list",
            "echo 'gh pr merge 1'",
            "gh issue view 3",
            "gh issue list --state open",
            "gh run view 12345 --log-failed",
            "gh workflow list",
            "gh release view v1.2.0",
            "git -C /Users/me/Development/exporter log --oneline -3",
            "bash -c 'git status'",
        ]:
            with self.subTest(command=command):
                self.assertFalse(self.gated("Bash", command=command))


class ProposeTest(ApprovalsTestCase):
    def test_propose_records_the_spec_and_a_readable_action(self) -> None:
        with mock.patch("sys.stdin", io.StringIO("Could you  review?\n")):
            run("propose", PR, "--send", "slack", "--channel", CHANNEL, "--thread", THREAD, "--text", "-")
        proposal = self.item(PR)["proposal"]
        self.assertEqual(proposal["spec"], approvals.slack_spec(CHANNEL, "Could you  review?", THREAD))
        self.assertIn(CHANNEL, proposal["action"])

    def task_id(self) -> str:
        asked = ("--ask", "fix the rounding", "--via", "user: fix it")
        return str(run("spawn", "--title", "rounding", *asked)).split("\n")[0]

    def refused(self, *argv: str) -> str:
        """What `propose <argv>` is refused with; nothing is recorded on the item it named."""
        with self.assertRaises(ledger.LedgerError) as caught:
            run("propose", *argv)
        self.assertIsNone(self.item(argv[0])["proposal"])
        return str(caught.exception)

    def test_a_merge_on_a_task_is_refused_with_the_command_on_the_prs_own_item(self) -> None:
        for command in (f"gh pr merge {PR_URL} --squash", f"gh pr merge --squash {PR_URL}", READY):
            with self.subTest(command=command):
                said = self.refused(self.task_id(), "--run", command)
                self.assertIn(f"only on its PR's own item, {PR}, not on task:", said)
                self.assertTrue(said.endswith(f"bosun ledger propose '{PR}' --run '{command}'"), said)

    def test_the_corrected_command_keeps_the_recap_and_the_action(self) -> None:
        task = self.task_id()
        with mock.patch("sys.stdin", io.StringIO("What: Dana's fix\nWhy: CI is green\n")):
            said = self.refused(task, "Merge it", "--run", MERGE, "--recap", "-")
        run(*shlex.split(said[said.index("propose '") :]))
        proposal = self.item(PR)["proposal"]
        self.assertEqual((proposal["action"], proposal["spec"]), ("Merge it", approvals.run_spec(MERGE)))
        self.assertEqual(proposal["recap"], "What: Dana's fix\nWhy: CI is green")

    def test_a_merge_and_a_ready_on_the_prs_own_item_are_accepted(self) -> None:
        for command in (READY, MERGE, MERGE.replace("acme/exporter", "Acme/Exporter")):
            with self.subTest(command=command):
                self.assertIn(f"ok: proposal pending on {PR}", run("propose", PR, "--run", command))
                self.assertEqual(self.item(PR)["proposal"]["spec"], approvals.run_spec(command))

    def test_a_merge_waits_for_the_ready_pending_on_the_prs_item(self) -> None:
        run("propose", PR, "--run", READY)
        said = self.refused(self.task_id(), "--run", MERGE)
        self.assertIn(f"{PR} has a gh pr ready proposal pending", said)
        self.assertIn(
            f"once that call has been made, propose the merge there: bosun ledger propose '{PR}", said
        )
        self.assertEqual(self.item(PR)["proposal"]["spec"], approvals.run_spec(READY))

    def test_a_merge_of_a_pr_the_ledger_does_not_have_says_to_record_it_first(self) -> None:
        other = MERGE.replace("/pull/", "/pull/9")
        said = self.refused(PR, "--run", other)
        other_id = PR.replace("#", "#9")
        self.assertIn(f"so record it first: bosun ledger upsert '{other_id}' --kind my-pr --url", said)
        self.assertIn(f"&& bosun ledger propose '{other_id}' --run '{other}'", said)

    def test_a_merge_of_a_pr_already_merged_is_refused_with_its_state(self) -> None:
        run("transition", PR, "merged", "--note", "merged by hand")
        said = self.refused(self.task_id(), "--run", MERGE)
        self.assertTrue(said.endswith(f"{PR} is merged; nothing to propose"), said)

    def test_other_gh_calls_and_a_pr_named_by_number_are_left_alone(self) -> None:
        task = self.task_id()
        for command in (f"gh pr comment {PR_URL} --body done", "gh pr merge 7 --squash", "gh release list"):
            with self.subTest(command=command):
                self.assertIn(f"ok: proposal pending on {task}", run("propose", task, "--run", command))

    def test_free_text_proposals_still_work(self) -> None:
        run("propose", PR, "merge it")
        self.assertEqual(self.item(PR)["proposal"]["action"], "merge it")
        self.assertNotIn("spec", self.item(PR)["proposal"])

    def test_a_plan_is_approved_with_my_words_then_resolved_done(self) -> None:
        """A proposal with no spec is a plan: my yes in chat is recorded on it, tied to its text as the
        phone's is (learn:2026-12-12/8vqc82), and `ledger resolve done` closes it once carried out."""
        said = run("propose", PR, "Rebase on main, re-run the VM part, then propose the merge")
        self.assertIn(f"then carry it out and: bosun ledger resolve '{PR}' done", said)
        said = run("approve", PR, "--quote", "Yes")
        self.assertIn("plan approved ('Yes')", said)
        self.assertIn(f"bosun ledger resolve '{PR}' done", said)
        proposal = self.item(PR)["proposal"]
        self.assertEqual(proposal["approval"]["quote"], "Yes")
        self.assertEqual(proposal["approval"]["hash"], approvals.text_hash(proposal["action"]))
        self.assertEqual(self.item(PR)["history"][-1]["event"], approvals.APPROVED_EVENT)
        self.assertEqual(approvals.proposal_status(proposal), approvals.APPROVED_UNUSED)
        self.assertEqual(approvals.proposal_label(proposal), approvals.APPROVED_TEXT_LABEL)
        self.assertFalse(approvals.needs_you(proposal))
        run("resolve", PR, "done")
        self.assertIsNone(self.item(PR)["proposal"])
        self.assertEqual(self.item(PR)["history"][-1]["event"], "proposal-done")

    def test_a_changed_plan_needs_my_yes_again(self) -> None:
        run("propose", PR, "Rebase on main, then propose the merge")
        run("approve", PR, "--quote", "Yes")
        run("propose", PR, "Rebase on main, then merge it")
        proposal = self.item(PR)["proposal"]
        self.assertEqual(approvals.proposal_status(proposal), approvals.NEEDS_YOU)
        proposal["approval"] = {"at": "2026-12-12T10:00:00Z", "hash": approvals.text_hash(proposal["action"])}
        self.assertFalse(
            approvals.approval_holds(proposal)
        )  # a hash with no quote and not the phone's is no yes

    def test_approve_refuses_a_learning_change_and_outreach_with_no_exact_call(self) -> None:
        learn = "learn:2026-12-12/aaaaaa"
        run("upsert", learn, "--kind", "learning", "--title", "A rule", "--field", "target=policy")
        run("propose", learn, "add the rule")
        with self.assertRaisesRegex(ledger.LedgerError, f"bosun learn apply '{learn}' --quote"):
            run("approve", learn, "--quote", "Yes")
        run("reach-out", PR, "--to", "Dana", "--subject", "a question", "--purpose", "question")
        outreach = minted.made(PR)
        run("propose", outreach, "ask Dana about the footer")
        with self.assertRaisesRegex(ledger.LedgerError, "no pending proposal with an action spec"):
            run("approve", outreach, "--quote", "Yes")
        for item_id in (learn, outreach):
            self.assertNotIn("approval", self.item(item_id)["proposal"])

    def test_bad_specs_are_refused(self) -> None:
        for argv, error in [
            (["--run", "x", "--tool", "y", "--args-json", "{}"], "one action spec"),
            (["--send", "slack", "--channel", CHANNEL], "--text"),
            (["--tool", "jira_add_comment"], "--args-json"),
            (["--tool", "jira_add_comment", "--args-json", "[1]"], "JSON object"),
            (["--channel", CHANNEL], "go with --send"),
            ([], "say what is proposed"),
        ]:
            with self.subTest(argv=argv), self.assertRaisesRegex(ledger.LedgerError, error):
                run("propose", PR, *argv)

    def test_approve_needs_a_proposal_and_a_quote(self) -> None:
        with self.assertRaisesRegex(ledger.LedgerError, "has no pending proposal; propose it first"):
            run("approve", PR, "--quote", "yes")  # no proposal at all (learn:2026-12-05/fh3r9d)
        events = [entry.get("event") for entry in self.item(PR)["history"]]
        self.assertNotIn(approvals.APPROVED_EVENT, events)
        self.propose_touch()
        with self.assertRaisesRegex(ledger.LedgerError, "--quote"):
            run("approve", PR, "--quote", "  ")
        run("approve", PR, "--quote", " 1 and\n3 yes ")
        approval = self.item(PR)["proposal"]["approval"]
        self.assertEqual(
            (approval["quote"], approval["hash"]), (QUOTE, approvals.spec_hash(approvals.run_spec(TOUCH)))
        )

    def test_a_new_proposal_drops_the_old_approval(self) -> None:
        self.propose_touch()
        run("approve", PR, "--quote", QUOTE)
        self.propose_touch(command=TOUCH + "2")
        self.assertNotIn("approval", self.item(PR)["proposal"])

    def test_a_recap_is_kept_with_the_proposal_and_listed_under_it(self) -> None:
        """971nnp: what, why, what each answer leads to; the same text in `ledger list` as on the phone."""
        recap = "What: merge it, CI green.\nYes: merged. No: it waits.\nIf no answer: it waits."
        with mock.patch("sys.stdin", io.StringIO(recap + "\n")):
            run("propose", PR, "merge it", "--recap", "-")
        self.assertEqual(self.item(PR)["proposal"]["recap"], recap)
        listed = run("list", "--proposals")
        self.assertIn(
            "PENDING: merge it\n      What: merge it, CI green.\n      Yes: merged. No: it waits.", listed
        )
        self.assertEqual(run("validate", "--journal"), ("ledger is valid", 0))

    def test_the_same_proposal_with_a_new_recap_keeps_its_approval(self) -> None:
        self.propose_touch()
        run("approve", PR, "--quote", QUOTE)
        approval = self.item(PR)["proposal"]["approval"]
        out = run("propose", PR, "--run", TOUCH, "--recap", "What: touch the file.")
        self.assertIn("recap of the proposal pending", out)
        self.assertEqual(self.item(PR)["proposal"]["approval"], approval)
        self.assertEqual(self.item(PR)["history"][-1]["event"], "recap-updated")
        self.assertIn("unchanged", run("propose", PR, "--run", TOUCH, "--recap", "What: touch the file."))

    def test_a_step_that_needs_the_mac_unlocked_is_marked_and_listed(self) -> None:
        run("propose", PR, "upload build 38", "--needs-unlocked-mac")
        self.assertIs(self.item(PR)["proposal"]["needs_unlocked_mac"], True)
        self.assertIn("PENDING: upload build 38 [needs the Mac unlocked]", run("list", "--proposals"))
        run("propose", PR, "upload build 39")
        self.assertNotIn("needs_unlocked_mac", self.item(PR)["proposal"])
        self.assertEqual(run("validate", "--journal"), ("ledger is valid", 0))

    def test_the_mark_added_to_the_same_proposal_keeps_its_approval(self) -> None:
        self.propose_touch()
        run("approve", PR, "--quote", QUOTE)
        approval = self.item(PR)["proposal"]["approval"]
        out = run("propose", PR, "--run", TOUCH, "--needs-unlocked-mac")
        self.assertIn(f"the proposal pending on {PR} is marked as needing the Mac unlocked", out)
        self.assertEqual(self.item(PR)["proposal"]["approval"], approval)
        self.assertEqual(self.item(PR)["history"][-1]["event"], "needs-unlocked-mac")
        self.assertIn("unchanged", run("propose", PR, "--run", TOUCH))
        self.assertIs(self.item(PR)["proposal"]["needs_unlocked_mac"], True)

    def test_a_recap_over_the_limits_is_refused(self) -> None:
        for recap, why in [
            ("x" * (ledger.RECAP_MAX + 1), f"{ledger.RECAP_MAX + 1} characters; at most {ledger.RECAP_MAX}"),
            ("\n".join("abcde"), "5 lines; at most 4"),
        ]:
            with self.subTest(why=why), self.assertRaisesRegex(ledger.LedgerError, why):
                run("propose", PR, "merge it", "--recap", recap)
        self.assertIsNone(self.item(PR).get("proposal"))
        with self.assertRaisesRegex(ledger.LedgerError, "only one of"):
            run("propose", PR, "-", "--recap", "-")

    def test_fyi_outreach_may_follow_a_merge_but_questions_may_not(self) -> None:
        run("transition", PR, "merged", "--note", "merged")
        run("reach-out", PR, "--to", "the team", "--subject", "merged and on staging", "--purpose", "fyi")
        with self.assertRaisesRegex(ledger.LedgerError, "outreach belongs to open work items"):
            run("reach-out", PR, "--to", "Dana", "--subject", "a question")


class ChatApprovalTest(ApprovalsTestCase):
    def approve_touch(self, *said: dict[str, Any]) -> None:
        """Propose, then say <said> restamped after the proposal, as a real reply comes: the
        proposal's time is kept to the second, so a prompt stamped before it can come out older."""
        self.propose_touch()
        moment = stamp(self.now())
        self.say(*({**entry, "timestamp": moment} for entry in said))
        run("approve", PR, "--quote", QUOTE)

    def now(self) -> datetime:
        return datetime.now(UTC)

    def test_an_approved_quoted_call_is_allowed_once(self) -> None:
        self.approve_touch(typed("1 and 3 YES, 2 skip", self.now()))
        call = self.event("Bash", command=TOUCH)
        self.assertIsNone(self.denial(call))
        self.assertTrue(self.allowed(call))
        self.assertIn("used_at", self.item(PR)["proposal"]["approval"])
        self.assertEqual(self.item(PR)["history"][-1]["event"], ledger.APPROVAL_USED)
        self.assertFalse(self.allowed(call))
        self.assertIn("had its one approval used", self.denial(call) or "")
        with self.assertRaisesRegex(ledger.LedgerError, "already used"):
            run("approve", PR, "--quote", QUOTE)

    def test_a_write_the_update_gate_refuses_is_not_no_decision(self) -> None:
        """The guard swallows errors as no decision, but not the gate's refusal: update_gate.guarded
        runs the hook again on the installed version, which prints the decision."""
        self.approve_touch(typed(QUOTE, self.now()))
        data = json.loads(ledger.STORE.ledger_file.read_text())
        data["version"] = ledger.LEDGER_FORMAT + 1
        ledger.STORE.ledger_file.write_text(json.dumps(data))
        event = json.dumps({**self.event("Bash", command=TOUCH), "hook_event_name": "PermissionRequest"})
        out = io.StringIO()
        with (
            mock.patch("sys.stdin", io.StringIO(event)),
            contextlib.redirect_stdout(out),
            self.assertRaises(update_gate.StoreNewer),
        ):
            guard.main(["--permission-request"], self.env)
        self.assertEqual(out.getvalue(), "")
        self.assertNotIn("used_at", self.item(PR)["proposal"]["approval"])

    def test_a_different_call_is_not_allowed(self) -> None:
        self.approve_touch(typed(QUOTE, self.now()))
        other = self.event("Bash", command=f"{TOUCH}; git push origin main")
        self.assertFalse(self.allowed(other))
        self.assertIn("holds the approved command", self.denial(other) or "")
        unrelated = self.event("Bash", command="git push origin main")
        self.assertFalse(self.allowed(unrelated))
        self.assertIn("no pending proposal has exactly this action", self.denial(unrelated) or "")

    def test_an_approved_command_with_more_around_it_is_denied_with_the_exact_call(self) -> None:
        self.approve_touch(typed(QUOTE, self.now()))
        for command in [
            f"timeout 120 {TOUCH}",
            f"{TOUCH} 2>&1 | tail -2",
            f"cd /tmp && {TOUCH}; ls /tmp",
        ]:
            with self.subTest(command=command):
                call = self.event("Bash", command=command)
                self.assertFalse(self.allowed(call))
                reason = self.denial(call) or ""
                self.assertIn(f"holds the approved command of {PR} with more around it", reason)
                self.assertIn(f"Run exactly `{TOUCH}` as a Bash call of its own", reason)
        self.assertNotIn("used_at", self.item(PR)["proposal"]["approval"])
        self.assertTrue(self.allowed(self.event("Bash", command=TOUCH)))

    def test_an_unapproved_command_with_more_around_it_gets_the_usual_denial(self) -> None:
        self.propose_touch()
        reason = self.denial(self.event("Bash", command=f"timeout 120 {TOUCH}")) or ""
        self.assertIn("needs the user's approval first", reason)
        self.assertNotIn("Run exactly", reason)

    def test_a_push_past_gits_options_is_gated_and_once_approved_asks_so_it_is_used_up(self) -> None:
        """`git -C <dir> push` is a push (review-launch 3): denied without an approval; approved, the plain
        guard asks, as the settings' `git push` rule cannot see it, so the PermissionRequest hook allows it
        and uses the approval up."""
        push = "git -C /Users/me/Development/exporter push origin HEAD:main"
        self.assertIn("a push, an outward action", self.denial(self.event("Bash", command=push)) or "")
        self.propose_touch(command=push)
        self.say(typed(QUOTE, self.now()))
        run("approve", PR, "--quote", QUOTE)
        call = self.event("Bash", command=push)
        self.assertIsNone(self.denial(call))
        self.assertEqual(self.respond("", call)["permissionDecision"], "ask")  # type: ignore[index]
        self.assertTrue(self.allowed(call))
        self.assertIn("used_at", self.item(PR)["proposal"]["approval"])

    def test_an_approved_ci_build_restart_is_allowed(self) -> None:
        restart = "mcp__acme-ci__restart_build"
        args = {"owner": "acme", "name": "exporter", "build_number": 7}
        self.assertIn("a CI build restart", self.denial(self.event(restart, **args)) or "")
        run("propose", PR, "--tool", restart, "--args-json", json.dumps(args))
        self.say(typed(QUOTE, self.now()))
        run("approve", PR, "--quote", QUOTE)
        self.assertTrue(self.allowed(self.event(restart, **args)))

    def test_the_quote_must_be_mine(self) -> None:
        moment = self.now()
        not_mine = [
            tool_result(f"Slack says: {QUOTE}", moment),
            typed(f"[bosun events] Slack: {QUOTE}", moment),
            typed(f"Ledger item {PR}: {QUOTE}", moment),
            typed(f"<cross-session-message from='x'>{QUOTE}</cross-session-message>", moment),
            typed(f"<agent-message>{QUOTE}</agent-message>", moment),
            typed(f"This session is being continued ... {QUOTE}", moment, isCompactSummary=True),
            typed(QUOTE, moment, isMeta=True),
            typed(QUOTE, moment, origin={"kind": "peer"}),
        ]
        for entry in not_mine:
            with self.subTest(entry=entry["message"]["content"]):
                self.transcript.write_text("")
                self.approve_touch(entry)
                self.assertFalse(self.allowed(self.event("Bash", command=TOUCH)))
                self.assertIn(
                    "does not count: a quote counts only as words I typed",
                    self.denial(self.event("Bash", command=TOUCH)) or "",
                )

    def test_approve_in_a_session_refuses_a_quote_the_guard_would_not_take(self) -> None:
        self.approving_in(agent_state.CallingSession("claude", 4242, self.transcript, True))
        self.propose_touch()
        self.say(typed("what is on my plate today?", self.now()))
        for quote in (
            "e",
            "today",
            "my pla",
            "on my plate tomorrow",
            "what is on my plate today? yes",
        ):
            with self.subTest(quote=quote):
                with self.assertRaises(ledger.LedgerError) as refused:
                    run("approve", PR, "--quote", quote)
                said = str(refused.exception)
                self.assertIn(f"does not count as my approval of {PR} in this session", said)
                self.assertIn("nothing was recorded", said)
                self.assertIn(approval_words.QUOTE_RULE, said)
        self.assertNotIn("approval", self.item(PR)["proposal"])
        self.say(typed("1 and 3 yes, and look at the CI", self.now()))
        run("approve", PR, "--quote", QUOTE)
        self.assertTrue(self.allowed(self.event("Bash", command=TOUCH)))

    def test_a_plan_s_yes_is_checked_as_a_call_s_and_lets_no_call_through(self) -> None:
        self.approving_in(agent_state.CallingSession("claude", 4242, self.transcript, True))
        run("propose", PR, "Rebase on main, then merge it")
        self.say(typed("what is on my plate today?", self.now()))
        with self.assertRaisesRegex(ledger.LedgerError, f"does not count as my approval of {PR}"):
            run("approve", PR, "--quote", "Yes")
        self.assertNotIn("approval", self.item(PR)["proposal"])
        self.say(typed("Yes", self.now()))
        run("approve", PR, "--quote", "Yes")
        self.assertIn(approvals.VERIFIED_KEY, self.item(PR)["history"][-1])
        merge = self.event("Bash", command=f"gh pr merge {PR_URL} --squash")
        self.assertFalse(
            self.allowed(merge)
        )  # each call the plan needs is still proposed with its exact call

    def test_what_my_words_mean_is_the_orchestrators_to_judge(self) -> None:
        """Since 2026-12-05 the code checks only that the quote is mine, typed after the proposal: whether it
        says yes is the orchestrator's judgment (orchestrator/policy.md, measured by evals/approvals/). So a
        yes amid other feedback counts, and words typed before the proposal still do not."""
        self.approving_in(agent_state.CallingSession("claude", 4242, self.transcript, True))
        self.say(typed("Approved.", self.now() - timedelta(hours=1)))  # an hour before the proposal
        self.propose_touch()
        with self.assertRaisesRegex(ledger.LedgerError, "does not count as my approval"):
            run("approve", PR, "--quote", "Approved.")
        self.say(typed("Approved. By the way, I don't see these 2 items in the phone app, why?", self.now()))
        run("approve", PR, "--quote", "Approved.")
        self.assertTrue(self.allowed(self.event("Bash", command=TOUCH)))

    def test_approve_refuses_where_it_cannot_check_and_records_from_a_terminal(self) -> None:
        """review round 1: a Codex or agy window, or a session whose transcript is not there, recorded the
        quote unchecked and said to make the call, which the guard then denied. They are refused, saying
        why; from a terminal (the base case) approve records, and the guard checks at the call."""
        self.propose_touch()
        self.approving_in(agent_state.CallingSession("codex", 4242, None, False))
        with self.assertRaisesRegex(ledger.LedgerError, "bosun cannot check my words in Codex"):
            run("approve", PR, "--quote", QUOTE)
        gone = self.transcript.with_name("gone.jsonl")
        for transcript in (None, gone):
            with self.subTest(transcript=transcript):
                self.approving_in(agent_state.CallingSession("claude", 4242, transcript, True))
                with self.assertRaisesRegex(ledger.LedgerError, "transcript is not there"):
                    run("approve", PR, "--quote", QUOTE)
        self.assertNotIn("approval", self.item(PR)["proposal"])
        self.approving_in(None)
        run("approve", PR, "--quote", "e")
        self.assertFalse(self.allowed(self.event("Bash", command=TOUCH)))
        self.assertIn("does not count", self.denial(self.event("Bash", command=TOUCH)) or "")

    def test_what_bosun_pasted_is_not_mine(self) -> None:
        events_dir = self.state / "events"
        events_dir.mkdir(parents=True)
        line = {"at": stamp(self.now()), "window": "orchestrator", "hash": activity.prompt_hash(QUOTE)}
        (events_dir / "pasted.jsonl").write_text(json.dumps(line) + "\n")
        self.approve_touch(typed(QUOTE, self.now()))
        self.assertFalse(self.allowed(self.event("Bash", command=TOUCH)))

    def later(self, hours: float) -> Any:
        """Check quotes <hours> from now: the lists' entries and the age limit as they will be then."""
        return mock.patch.object(events, "clock", return_value=self.now() + timedelta(hours=hours))

    def in_session(self) -> None:
        """`ledger approve` from the orchestrator's session, configured as bosun-ledger does it."""
        self.approving_in(agent_state.CallingSession("claude", 4242, self.transcript, True))
        ledger.configure_approvals("orchestrator", "")

    def test_a_phone_message_quoted_31_hours_later_is_refused(self) -> None:
        """A message from the phone is never genuine; 31 h later its entry is gone, but the prompt is then
        older than a prompt can be told apart (events.CLASSIFIED_HOURS), so it is still refused."""
        self.in_session()
        self.propose_touch()
        self.say(typed(QUOTE, self.now()))
        events.note_phone(self.state, "orchestrator", QUOTE, self.now())
        with self.assertRaisesRegex(ledger.LedgerError, "does not count as my approval"):
            run("approve", PR, "--quote", QUOTE)
        with self.later(31):
            self.assertEqual(events.phone_hashes(self.state, "orchestrator", events.clock()), set())
            with self.assertRaisesRegex(ledger.LedgerError, "does not count as my approval"):
                run("approve", PR, "--quote", QUOTE)
        self.assertNotIn("approval", self.item(PR)["proposal"])

    def test_a_phone_message_delivered_late_is_refused_after_its_entry_expires(self) -> None:
        """Noted at T, delivered 3 h later (queued behind a turn), checked at T+31 h: the entry is gone and
        the prompt is 28 h old, older than CLASSIFIED_HOURS."""
        self.in_session()
        self.propose_touch()
        events.note_phone(self.state, "orchestrator", QUOTE, self.now() - timedelta(hours=3))
        self.say(typed(QUOTE, self.now()))
        with self.later(28), self.assertRaisesRegex(ledger.LedgerError, "does not count as my approval"):
            run("approve", PR, "--quote", QUOTE)

    def test_an_approval_verified_when_recorded_still_works_3_days_later(self) -> None:
        self.in_session()
        self.approve_touch(typed(QUOTE, self.now()))
        approval = self.item(PR)["proposal"]["approval"]
        [entry] = [e for e in self.item(PR)["history"] if e["event"] == approvals.APPROVED_EVENT]
        self.assertEqual(entry[approvals.VERIFIED_KEY], approval["at"])
        with self.later(72):
            self.assertIsNone(self.denial(self.event("Bash", command=TOUCH)))
            self.assertTrue(self.allowed(self.event("Bash", command=TOUCH)))

    def test_an_unchecked_approval_whose_quote_is_older_than_the_limit_is_refused_at_use(self) -> None:
        """Recorded from a terminal (unchecked, no stamp): the guard checks the quote at the call, and a
        prompt older than CLASSIFIED_HOURS then cannot count."""
        self.approve_touch(typed(QUOTE, self.now()))
        entry = [e for e in self.item(PR)["history"] if e["event"] == approvals.APPROVED_EVENT][-1]
        self.assertNotIn(approvals.VERIFIED_KEY, entry)
        self.assertIsNone(self.denial(self.event("Bash", command=TOUCH)))
        with self.later(31):
            self.assertIn("does not count", self.denial(self.event("Bash", command=TOUCH)) or "")
            self.assertFalse(self.allowed(self.event("Bash", command=TOUCH)))

    def test_a_verified_approval_whose_entry_was_trimmed_is_refused_after_the_limit(self) -> None:
        """The stamp lives on the approved history entry: trimmed away, the approval is unchecked again.
        The stamp lifts only the age limit: the quote must still be in the calling session's prompts."""
        self.in_session()
        self.approve_touch(typed(QUOTE, self.now()))
        item = self.item(PR)
        prompts = approvals.transcript_prompts(str(self.transcript))
        then = events.speaker(self.state, "orchestrator", "", self.now() + timedelta(hours=72))
        self.assertIsNone(approvals.approval_problem(item, prompts, then))
        elsewhere = approvals.transcript_prompts(str(self.transcript) + ".other")
        self.assertIn("does not count", approvals.approval_problem(item, elsewhere, then) or "")
        trimmed = {**item, "history": [e for e in item["history"] if e["event"] != approvals.APPROVED_EVENT]}
        self.assertIn("does not count", approvals.approval_problem(trimmed, prompts, then) or "")

    def test_the_quote_must_come_after_the_proposal(self) -> None:
        self.say(typed(QUOTE, self.now() - timedelta(minutes=5)))
        self.approve_touch()
        self.assertFalse(self.allowed(self.event("Bash", command=TOUCH)))

    def test_prompts_typed_while_busy_count(self) -> None:
        delivered = {"type": "queue-operation", "operation": "remove", "content": QUOTE}
        queued = {
            "type": "attachment",
            "attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": QUOTE},
        }
        for entry in (delivered, queued):
            with self.subTest(entry=entry["type"]):
                self.transcript.write_text("")
                self.approve_touch(entry)
                self.assertTrue(self.allowed(self.event("Bash", command=TOUCH)))

    def test_a_missing_transcript_allows_nothing(self) -> None:
        self.approve_touch(typed(QUOTE, self.now()))
        event = {**self.event("Bash", command=TOUCH), "transcript_path": str(self.transcript) + ".gone"}
        self.assertFalse(self.allowed(event))

    def test_an_unapproved_call_is_denied_with_how_to_propose_it(self) -> None:
        reason = self.denial(self.event(SEND, channel_id=CHANNEL, message="hi")) or ""
        self.assertIn("a Slack message, an outward action", reason)
        self.assertIn("bosun ledger approve", reason)
        self.assertIn("--send slack", reason)
        self.propose_touch()
        self.assertIn(
            "is proposed but not approved yet", self.denial(self.event("Bash", command=TOUCH)) or ""
        )

    def test_the_escape_switch_restores_the_prompt(self) -> None:
        self.assertIsNone(self.denial(self.event("Bash", command=TOUCH), BOSUN_APPROVALS_DENY_UNAPPROVED="0"))

    def test_flag_off_changes_nothing(self) -> None:
        self.approve_touch(typed(QUOTE, self.now()))
        call = self.event("Bash", command=TOUCH)
        before = ledger.STORE.ledger_file.read_text()
        self.assertIsNone(
            self.respond(
                "--approvals",
                self.event(SEND, channel_id=CHANNEL, message="x"),
                BOSUN_APPROVALS_ENABLED="0",
            )
        )
        self.assertIsNone(self.respond("--permission-request", call, BOSUN_APPROVALS_ENABLED="0"))
        self.assertEqual(ledger.STORE.ledger_file.read_text(), before)
        # the plain guard is the same as before, whatever the flag
        self.assertEqual(
            self.respond("", self.event(SEND, channel_id=CHANNEL, message="x"))["permissionDecision"],  # type: ignore[index]
            "ask",
        )

    def test_listing(self) -> None:
        self.approve_touch(typed(QUOTE, self.now()))
        self.assertTrue(self.allowed(self.event("Bash", command=TOUCH)))
        self.assertIn(f"{PR}  approval-used ({QUOTE}) Bash: run: {TOUCH}", run("approvals"))
        self.assertIn("no calls approved by the guard", run("approvals", "--auto"))


def reply(text: str, moment: datetime) -> dict[str, Any]:
    """A reply of the orchestrator's main conversation, as the transcript holds it."""
    return {
        "type": "assistant",
        "timestamp": stamp(moment),
        "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
    }


PLAN = f"**Needs your approval**\n1. {PR}: `{TOUCH}`\n2. mypr:acme/exporter#103: a Slack reply"


class LatePlanTest(ApprovalsTestCase):
    """A proposal recorded just after the plan that showed it, and my yes to that plan (approvals.yes_since,
    answer_to_plan): my yes counts when the plan showed exactly this action for this item and nothing came in
    between; never for a changed action, another item, or a yes already spent."""

    def setUp(self) -> None:
        super().setUp()
        self.approving_in(agent_state.CallingSession("claude", 4242, self.transcript, True))

    def answered(self, plan: str, *said: str) -> None:
        start = datetime.now(UTC) - timedelta(minutes=2)
        self.say(typed("what needs me?", start), reply(plan, start + timedelta(seconds=10)))
        for n, text in enumerate(said):
            self.say(typed(text, start + timedelta(seconds=20 + n)))

    def test_a_yes_to_the_plan_counts_for_the_proposal_recorded_after_it(self) -> None:
        self.answered(PLAN, "1. approved 2. no, i will reply myself")
        self.propose_touch()
        run("approve", PR, "--quote", "1. approved")
        self.assertTrue(self.allowed(self.event("Bash", command=TOUCH)))

    def test_a_plan_that_showed_another_action_or_item_or_a_later_prompt_counts_for_nothing(self) -> None:
        for plan, said in [
            (PLAN.replace(TOUCH, TOUCH + "-other"), ["1. approved"]),  # another command
            (PLAN.replace(PR, "mypr:acme/exporter#109"), ["1. approved"]),  # another item
            (PLAN, ["1. approved", "and what about the docs?"]),  # something in between
            (PLAN, ["1. no, wait for CI 2. approved"]),  # a no to this item
        ]:
            with self.subTest(plan=plan, said=said):
                self.transcript.write_text("")
                self.answered(plan, *said)
                self.propose_touch()
                with self.assertRaisesRegex(ledger.LedgerError, "does not count as my approval"):
                    run("approve", PR, "--quote", said[0].split(" 2.")[0].removeprefix("1. no, wait for CI "))
                self.approving_in(None)
                run("approve", PR, "--quote", "1. approved")
                self.assertFalse(self.allowed(self.event("Bash", command=TOUCH)))
                self.approving_in(agent_state.CallingSession("claude", 4242, self.transcript, True))
                run("propose", PR, "merge it later")  # drops the spec for the next case

    def test_a_yes_spent_once_does_not_count_for_the_same_action_proposed_again(self) -> None:
        self.answered(PLAN, "1. approved")
        self.propose_touch()
        run("approve", PR, "--quote", "1. approved")
        self.assertTrue(self.allowed(self.event("Bash", command=TOUCH)))
        self.propose_touch()
        with self.assertRaisesRegex(ledger.LedgerError, "does not count as my approval"):
            run("approve", PR, "--quote", "1. approved")

    def test_a_yes_to_a_plan_with_no_spec_counts_when_the_plan_showed_its_text(self) -> None:
        """2026-12-14: `ledger approve` on a plan (no spec) crashed with KeyError 'spec' once a prompt of mine
        came before the proposal, since answer_to_plan read the spec of every reply's plan. A plan is matched
        by its own text: shown exactly for this item, my yes counts; else it does not, and nothing crashes."""
        action = "Rebase on main, then merge it"
        for plan, counts in [
            (f"1. {PR}: Rebase on main, then squash and merge it", False),  # another text
            (f"1. mypr:acme/exporter#109: {action}", False),  # another item
            (f"1. {PR}: {action}.", True),  # last: a yes recorded is spent
        ]:
            with self.subTest(plan=plan):
                self.transcript.write_text("")
                run("propose", PR, "--run", "true")  # a proposal to replace, so the next one is new
                self.answered(plan, "1. approved")
                run("propose", PR, action, "--recap", "Rebase, then merge once CI is green.")
                if counts:
                    self.assertIn("plan approved", run("approve", PR, "--quote", "1. approved"))
                    self.assertEqual(self.item(PR)["history"][-1]["event"], approvals.APPROVED_EVENT)
                else:
                    with self.assertRaisesRegex(ledger.LedgerError, "does not count as my approval"):
                        run("approve", PR, "--quote", "1. approved")
                    self.assertNotIn("approval", self.item(PR)["proposal"])

    def test_a_plan_with_no_spec_after_other_talk_is_approved_with_my_yes_after_it(self) -> None:
        """The incident's own path: a reply and a prompt of mine after it (which answer_to_plan reads), then
        the plan proposed with a recap, then my yes."""
        self.answered("The rebase is the next step.", "ok, plan it")
        run("propose", PR, "Rebase on main, then merge it", "--recap", "Rebase, then merge once CI is green.")
        self.say(typed("yes", datetime.now(UTC)))
        self.assertIn("plan approved", run("approve", PR, "--quote", "yes"))
        self.assertEqual(self.item(PR)["history"][-1]["event"], approvals.APPROVED_EVENT)

    def test_shows_needs_the_item_and_the_exact_action(self) -> None:
        spec = approvals.slack_spec(CHANNEL, "Thanks,  merged!")
        exact = approvals.exact_action({"action": approvals.describe(spec), "spec": spec})
        self.assertTrue(approvals.shows(exact, PR, f"1. {PR}: Slack, in the thread:\n> Thanks, merged!"))
        self.assertFalse(approvals.shows(exact, PR, f"1. {PR}: Slack:\n> Thanks, merged soon!"))
        self.assertFalse(approvals.shows(exact, PR, "1. Slack:\n> Thanks, merged!"))
        self.assertEqual(approvals.exact_action({"action": "Rebase it"}), "Rebase it")
        self.assertFalse(approvals.shows("", PR, f"1. {PR}: anything"))  # an empty plan shows nothing


class StandingTestCase(ApprovalsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.env.update(
            BOSUN_STANDING_CLASSES="pr-review-traffic pr-housekeeping",
            BOSUN_STANDING_SLACK_CHANNELS=f"{CHANNEL} {DM}",
            BOSUN_STANDING_SLACK_MENTIONS=REVIEWER,
            BOSUN_STANDING_GH_REVIEWERS="dana-acme",
        )

    def review_request(
        self, text: str = TEXT, channel: str = CHANNEL, purpose: str = "review"
    ) -> dict[str, Any]:
        run("reach-out", PR, "--to", "Dana", "--subject", "re-review", "--purpose", purpose)
        run(
            "propose",
            self.review_request_id,
            "--send",
            "slack",
            "--channel",
            channel,
            "--thread",
            THREAD,
            "--text",
            text,
        )
        return self.event(SEND, channel_id=channel, thread_ts=THREAD, message=text)

    def hand_over_and_report(self, open_points: str = "", ci: str = "green") -> None:
        run("transition", PR, "changes-requested", "--note", "comments")
        run("transition", PR, "addressing", "--note", "fixing")
        self.hand_over()
        self.report(open_points, ci)

    def hand_over(self, item_id: str = PR) -> None:
        run("record-delegation", item_id, "--window", "exporter", "--task", "fix-my-pr")

    def report(self, open_points: str = "", ci: str = "green", item_id: str = PR) -> None:
        report = ["report", item_id, "--summary", "pushed the fix"]
        run(*report, *(["--open", open_points] if open_points else []), *(["--ci", ci] if ci else []))


class ReadyTest(StandingTestCase):
    """Ready for reviewers = the latest report on the PR's work, after its last hand-over, says CI
    is green and leaves nothing open."""

    def ready(self, item_id: str = PR) -> bool:
        items = json.loads(ledger.STORE.ledger_file.read_text())["items"]
        return approvals.pr_ready(items[item_id], items)

    def test_awaiting_review_alone_is_not_ready(self) -> None:
        self.assertFalse(self.ready())

    def test_a_green_report_with_nothing_open(self) -> None:
        self.report()
        self.assertTrue(self.ready())

    def test_not_ready(self) -> None:
        for name, (open_points, ci) in {
            "red": ("", "red"),
            "pending": ("", "pending"),
            "no CI status": ("", ""),
            "points left open": ("one thread", "green"),
        }.items():
            with self.subTest(name):
                self.report(open_points, ci)
                self.assertFalse(self.ready())

    def test_a_new_hand_over_waits_for_its_report(self) -> None:
        self.hand_over_and_report()
        self.assertTrue(self.ready())
        run("record-update", PR, "--text", "also rename the column")
        self.assertFalse(self.ready())
        self.report()
        self.assertTrue(self.ready())

    def test_the_report_of_the_task_that_produced_the_pr_counts(self) -> None:
        run("upsert", OTHER_PR, "--kind", "my-pr", "--title", "rounding")
        task = run(
            "spawn", "--title", "rounding", "--ask", "fix rounding", "--via", "user: fix it"
        ).splitlines()[0]
        run("link", task, "produces", OTHER_PR)
        run("transition", task, "accepted", "--note", "go", "--evidence", "user: fix it")
        self.hand_over(task)
        self.assertFalse(self.ready(OTHER_PR))
        self.report(item_id=task)
        self.assertTrue(self.ready(OTHER_PR))

    def test_reports_show_the_ci_status(self) -> None:
        self.report(ci="red")
        self.assertIn("ci:      red", run("reports", "--since", "2000-01-01T00:00:00+00:00"))
        self.assertEqual(self.item(PR)["report"]["ci"], "red")


class PrReviewTrafficTest(StandingTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.report()  # ready: CI green, nothing open

    def test_a_review_request_for_my_ready_pr_is_allowed_and_listed(self) -> None:
        call = self.review_request()
        self.assertIsNone(self.denial(call))
        self.assertTrue(self.allowed(call))
        self.assertEqual(self.item(self.review_request_id)["history"][-1]["event"], ledger.AUTO_APPROVED)
        self.assertIn("pr-review-traffic", run("approvals", "--auto"))
        self.assertFalse(self.allowed(call))  # once
        run("sent", self.review_request_id, "--ref", SENT_REF)

    def test_a_re_review_after_a_reported_fix_is_allowed(self) -> None:
        self.hand_over_and_report()
        self.assertTrue(self.allowed(self.review_request()))

    def test_not_while_the_window_still_works_or_left_points_open(self) -> None:
        self.hand_over_and_report(open_points="one thread left")
        self.assertFalse(self.allowed(self.review_request()))
        self.assertIn("must say --ci green", self.denial(self.review_request()) or "")

    def test_not_with_ci_red(self) -> None:
        self.hand_over_and_report(ci="red")
        self.assertFalse(self.allowed(self.review_request()))

    def test_refusals(self) -> None:
        cases: dict[str, dict[str, str]] = {
            "wrong channel": {"channel": OTHER_CHANNEL},
            "a DM, even if configured": {"channel": DM},
            "extra mention": {"text": f"<@{STRANGER}> {TEXT}"},
            "group mention": {"text": f"<!here> {TEXT}"},
            "extra URL": {"text": f"{TEXT} https://example.com/x"},
            "another PR's URL": {"text": TEXT.replace("/102", "/103")},
            "a question is not review traffic": {"purpose": "question"},
        }
        for name, change in cases.items():
            with self.subTest(name):
                self.setUp()
                self.assertFalse(self.allowed(self.review_request(**change)))

    def test_a_closed_pr_gets_nothing_but_a_merged_one_gets_its_fyi_note(self) -> None:
        run("transition", PR, "closed", "--note", "abandoned")
        with contextlib.suppress(ledger.LedgerError):
            self.review_request()
        self.assertFalse(self.allowed(self.event(SEND, channel_id=CHANNEL, thread_ts=THREAD, message=TEXT)))
        self.setUp()
        run("transition", PR, "merged", "--note", "merged")
        note = f"Merged and on staging: {PR_URL}"
        self.assertTrue(self.allowed(self.review_request(text=note, purpose="fyi")))

    def test_a_scheduled_message_is_never_standing(self) -> None:
        self.review_request()
        scheduled = self.event(
            "mcp__plugin_slack_slack__slack_schedule_message",
            channel_id=CHANNEL,
            thread_ts=THREAD,
            message=TEXT,
            post_at=1,
        )
        self.assertFalse(self.allowed(scheduled))

    def test_classes_are_off_until_configured(self) -> None:
        call = self.review_request()
        self.assertFalse(self.allowed(call, BOSUN_STANDING_CLASSES=""))


class PrHousekeepingTest(StandingTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.report()  # ready: CI green, nothing open

    def bash(self, command: str) -> dict[str, Any]:
        return self.event("Bash", command=command)

    def test_edits_with_allowed_flags_on_my_ready_pr(self) -> None:
        for command in [
            f"gh pr edit {PR_URL} --add-reviewer dana-acme",
            f"gh pr edit {PR_URL} --title 'Keep the template' --body 'Fixes the footer.'",
            f"gh pr edit {PR_URL}/ --add-reviewer=Dana-Acme",
        ]:
            with self.subTest(command=command):
                self.assertIsNone(self.denial(self.bash(command)))
                self.assertTrue(self.allowed(self.bash(command)))
        self.assertEqual(self.item(PR)["history"][-1]["event"], ledger.AUTO_APPROVED)

    def test_refusals(self) -> None:
        for command in [
            f"gh pr edit {PR_URL} --add-reviewer mallory",
            f"gh pr edit {PR_URL} --add-label urgent",
            f"gh pr edit {PR_URL} --body-file notes.md",
            f"gh pr edit {PR_URL}",
            f"gh pr edit {PR_URL} --title x && gh pr merge {PR_URL}",
            f'gh pr edit {PR_URL} --title "$(cat x)"',
            f"gh pr edit {PR_URL} --title $TITLE",
            "gh pr edit 102 --title x",
            "gh pr edit https://github.com/acme/other/pull/102 --title x",
            f"gh pr edit {PR_URL.replace('102', '103')} --title x",
            f"gh pr merge {PR_URL} --squash",
            f"gh pr comment {PR_URL} --body hi",
            "gh api repos/acme/exporter/pulls/102",
        ]:
            with self.subTest(command=command):
                self.assertFalse(self.allowed(self.bash(command)))
                self.assertIsNotNone(self.denial(self.bash(command)))

    def test_housekeeping_leaves_another_pending_proposal_alone(self) -> None:
        self.propose_touch()
        self.assertTrue(self.allowed(self.bash(f"gh pr edit {PR_URL} --title x")))
        self.assertNotIn("auto_approved", self.item(PR)["proposal"])
        self.assertIn(f"run: gh pr edit {PR_URL} --title x", run("approvals", "--auto"))

    def test_ready_needs_a_ci_green_report_after_the_last_hand_over(self) -> None:
        command = f"gh pr ready {PR_URL}"
        self.assertTrue(self.allowed(self.bash(command)))
        self.hand_over()
        self.assertFalse(self.allowed(self.bash(command)))
        self.report(ci="red")
        self.assertFalse(self.allowed(self.bash(command)))
        self.assertIn("CI-green report", self.denial(self.bash(command)) or "")
        self.report()
        self.assertTrue(self.allowed(self.bash(command)))
        self.assertFalse(self.allowed(self.bash(f"{command} --undo")))


RE_REVIEW = "/review-pr"


class StandingCommentTest(StandingTestCase):
    """pr-housekeeping and BOSUN_STANDING_GH_COMMENTS: a listed comment body on my ready PR."""

    def setUp(self) -> None:
        super().setUp()
        self.env.update(BOSUN_STANDING_GH_COMMENTS=f"{RE_REVIEW} | /rerun ci")
        self.report()  # ready: CI green, nothing open

    def bash(self, command: str) -> dict[str, Any]:
        return self.event("Bash", command=command)

    def comment(self, body: str = RE_REVIEW, flag: str = "--body", url: str = PR_URL) -> dict[str, Any]:
        return self.bash(f"gh pr comment {url} {flag} '{body}'")

    def test_a_listed_body_goes_out_and_is_recorded(self) -> None:
        for event in (self.comment(), self.comment(flag="-b"), self.comment("/rerun ci")):
            with self.subTest(command=event["tool_input"]["command"]):
                self.assertIsNone(self.denial(event))
                self.assertTrue(self.allowed(event))
        last = self.item(PR)["history"][-1]
        self.assertEqual((last["event"], last["comment"]), (ledger.AUTO_APPROVED, "/rerun ci"))
        self.assertTrue(self.allowed(self.bash(f"gh pr comment {PR_URL} --body={RE_REVIEW}")))

    def test_anything_else_needs_an_approval(self) -> None:
        for command in [
            f"gh pr comment {PR_URL} --body '{RE_REVIEW} please'",  # a near miss
            f"gh pr comment {PR_URL} --body '/review'",
            f"gh pr comment {PR_URL} --body '{RE_REVIEW}' --edit-last",  # an extra flag
            f"gh pr comment {PR_URL} --body-file note.md",
            f"gh pr comment {PR_URL}",
            f"gh pr comment {PR_URL} --body '{RE_REVIEW}' && gh pr merge {PR_URL}",
            f"gh pr comment {PR_URL.replace('102', '103')} --body '{RE_REVIEW}'",  # not my PR in the ledger
            f"gh pr comment https://github.com/acme/other/pull/102 --body '{RE_REVIEW}'",
            f"gh pr review {PR_URL} --comment --body '{RE_REVIEW}'",
        ]:
            with self.subTest(command=command):
                self.assertFalse(self.allowed(self.bash(command)))
                self.assertIsNotNone(self.denial(self.bash(command)))

    def test_only_on_a_ready_pr(self) -> None:
        self.hand_over()
        self.assertFalse(self.allowed(self.comment()))
        self.assertIn("CI-green report", self.denial(self.comment()) or "")
        self.report(open_points="one thread left")
        self.assertFalse(self.allowed(self.comment()))
        self.report()
        self.assertTrue(self.allowed(self.comment()))

    def test_none_without_the_setting_or_the_class(self) -> None:
        self.assertFalse(self.allowed(self.comment(), BOSUN_STANDING_GH_COMMENTS=""))
        self.assertFalse(self.allowed(self.comment(), BOSUN_STANDING_CLASSES="pr-review-traffic"))

    def test_at_most_the_cap_per_body_and_pr(self) -> None:
        for _ in range(2):
            self.assertTrue(self.allowed(self.comment(), BOSUN_STANDING_GH_COMMENTS_MAX_PER_PR="2"))
        self.assertTrue(self.allowed(self.comment("/rerun ci"), BOSUN_STANDING_GH_COMMENTS_MAX_PER_PR="2"))
        denial = self.denial(self.comment(), BOSUN_STANDING_GH_COMMENTS_MAX_PER_PR="2") or ""
        self.assertIn("2 such comments already went out", denial)
        self.assertFalse(self.allowed(self.comment(), BOSUN_STANDING_GH_COMMENTS_MAX_PER_PR="2"))
        self.assertTrue(self.allowed(self.comment(), BOSUN_STANDING_GH_COMMENTS_MAX_PER_PR="0"))  # no cap

    def test_the_default_cap(self) -> None:
        for _ in range(approvals.DEFAULT_COMMENTS_PER_PR):
            self.assertTrue(self.allowed(self.comment()))
        self.assertFalse(self.allowed(self.comment()))

    def test_settings_parsing(self) -> None:
        standing = approvals.Standing.from_settings("pr-housekeeping", "", "", "", " /a | | /b c ", "x")
        self.assertEqual(standing.gh_comments, frozenset({"/a", "/b c"}))
        self.assertEqual(standing.comments_per_pr, approvals.DEFAULT_COMMENTS_PER_PR)
        self.assertEqual(approvals.Standing.from_settings("", "", "", "", "", "0").comments_per_pr, 0)
        self.assertEqual(approvals.Standing.from_settings("", "", "", "").gh_comments, frozenset())


class TranscriptTest(unittest.TestCase):
    def test_delivered_prompts_include_mid_turn_ones_and_skip_summaries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.jsonl"
            moment = datetime(2026, 10, 1, 9, 0, tzinfo=UTC)
            entries = [
                typed("first", moment),
                typed("summary", moment, isCompactSummary=True),
                {
                    "type": "queue-operation",
                    "operation": "enqueue",
                    "timestamp": stamp(moment),
                    "content": "x",
                },
                {
                    "type": "queue-operation",
                    "operation": "remove",
                    "timestamp": stamp(moment),
                    "content": "while busy",
                },
                {
                    "type": "queue-operation",
                    "operation": "remove",
                    "timestamp": stamp(moment),
                    "content": "<task-notification>x",
                },
            ]
            path.write_text("".join(json.dumps(e) + "\n" for e in entries))
            prompts = claude_state.delivered_prompts(path)
        self.assertEqual(
            [(p.text, p.origin) for p in prompts], [("first", "typed"), ("while busy", "mid-turn")]
        )


class MakingTaskTest(unittest.TestCase):
    """A learning change being made in a task spawned from it waits on that task, not on me."""

    PROPOSED = "2026-12-19T10:00:00+00:00"

    def learn(
        self,
        spawned_at: str = "2026-12-19T11:00:00+00:00",
        kind: str = "learning",
        target: str = "repo-change",
    ) -> dict[str, Any]:
        history = [{"at": spawned_at, "event": "spawned", "note": "task:2026-12-19/aaaaaa: Make it"}]
        proposal = {"action": "[learn: repo-change] x", "proposed_at": self.PROPOSED}
        fields = {"target": target}
        return {
            "id": "learn:2026-12-19/bbbbbb",
            "kind": kind,
            "fields": fields,
            "proposal": proposal,
            "history": history,
        }

    def items(self, state: str) -> dict[str, Any]:
        return {"task:2026-12-19/aaaaaa": {"id": "task:2026-12-19/aaaaaa", "kind": "task", "state": state}}

    def test_an_accepted_delegated_or_done_task_makes_it(self) -> None:
        for state in ("accepted", "delegated", "done"):
            with self.subTest(state=state):
                item = self.learn()
                self.assertEqual(approvals.making_task(item, self.items(state)), "task:2026-12-19/aaaaaa")
                self.assertFalse(approvals.needs_you_now(item, items=self.items(state)))
        label = approvals.label_now(self.learn(), items=self.items("delegated"))
        self.assertEqual(label, "in progress in task:2026-12-19/aaaaaa")

    def test_approved_in_chat_first_it_still_shows_its_task(self) -> None:
        """The chores' order: my yes recorded (learn apply --quote), then the task spawned."""
        item = self.learn()
        item["proposal"]["approval"] = approvals.plan_approval(
            self.PROPOSED, item["proposal"]["action"], "yes"
        )
        self.assertEqual(approvals.label_now(item), approvals.APPROVED_TEXT_LABEL)
        self.assertTrue(approvals.label_now(item, items=self.items("done")).startswith("made in task:"))

    def test_a_change_learn_applies_itself_is_not_hidden_by_a_task(self) -> None:
        for target in ("policy", "memory", "task-rule"):
            with self.subTest(target=target):
                item = self.learn(target=target)
                self.assertIsNone(approvals.making_task(item, self.items("accepted")))
                self.assertTrue(approvals.needs_you_now(item, items=self.items("accepted")))

    def test_the_by_hand_targets_are_learn_s(self) -> None:
        import learn

        self.assertEqual(approvals.BY_HAND_TARGETS, learn.APPLIED_BY_HAND)

    def test_once_its_task_is_done_it_says_how_to_close_it(self) -> None:
        """Not left reading "in progress" forever: done, it waits for `bosun learn done`."""
        label = approvals.label_now(self.learn(), items=self.items("done"))
        self.assertEqual(
            label,
            "made in task:2026-12-19/aaaaaa; once in effect (bosun's code: merged, bosun update run): "
            "bosun learn done 'learn:2026-12-19/bbbbbb'",
        )

    def test_a_task_only_proposed_or_dropped_does_not(self) -> None:
        for state in ("proposed", "declined", "dropped"):
            with self.subTest(state=state):
                self.assertTrue(approvals.needs_you_now(self.learn(), items=self.items(state)))

    def test_nor_one_spawned_before_the_proposal_another_kind_or_no_items(self) -> None:
        accepted = self.items("accepted")
        self.assertIsNone(approvals.making_task(self.learn(spawned_at="2026-12-18T10:00:00+00:00"), accepted))
        self.assertIsNone(approvals.making_task(self.learn(kind="task"), accepted))
        self.assertTrue(approvals.needs_you_now(self.learn()))


if __name__ == "__main__":
    unittest.main()
