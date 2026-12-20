"""Unit tests for a yes on a condition ("yes, once X"): `bosun ledger approve --once` and `--met`, `bosun
learn approve-once`, and how the lists show such an item (approved once <condition>, apart from what waits on
me): learn:2026-12-13/3evxd5, after a conditional yes recorded only as a note was asked again the next
morning."""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agent_state
import approvals
import learn
import ledger
from test_approvals import PR, TOUCH, ApprovalsTestCase, run, typed


LEARN = "learn:2026-12-10/aaaaaa"
PLAN = "Rebase on main, re-run the VM part, then propose the merge"
CONDITION = "the Slack connector is enabled"
WORDS = "Approved, once the slack connector is enabled"


def listed(*argv: str) -> str:
    return str(run("list", *argv))


class ApproveOnceTest(ApprovalsTestCase):
    def once(self, item_id: str = PR, words: str = WORDS, condition: str = CONDITION) -> str:
        return str(run("approve", item_id, "--quote", words, "--once", condition))

    def test_a_yes_on_a_condition_is_no_yes_yet_and_never_waits_on_me(self) -> None:
        run("propose", PR, PLAN)
        said = self.once()
        self.assertIn(f"approved once {CONDITION}", said)
        self.assertIn(f"bosun ledger approve '{PR}' --met", said)
        item = self.item(PR)
        self.assertNotIn("approval", item["proposal"])  # nothing to carry out, nothing for the guard
        self.assertEqual(item["history"][-1]["event"], approvals.APPROVED_ONCE_EVENT)
        self.assertEqual(item["history"][-1][approvals.CONDITION_KEY], CONDITION)
        self.assertTrue(approvals.approved_once(item))
        self.assertFalse(approvals.needs_you_now(item))
        self.assertEqual(approvals.label_now(item), f"approved once {CONDITION}")

    def test_the_lists_show_it_apart_as_fyi_never_as_pending(self) -> None:
        run("upsert", "mypr:acme/exporter#103", "--kind", "my-pr", "--title", "Footer")
        run("propose", "mypr:acme/exporter#103", "Merge it once green")
        run("propose", PR, PLAN)
        self.once()
        rows = listed("--open").splitlines()
        header = rows.index(ledger.ONCE_HEADER)
        self.assertTrue(rows[-1].startswith(PR) and f"| approved once {CONDITION}: {PLAN}" in rows[-1])
        self.assertTrue(all(not row.startswith(PR) for row in rows[:header]))
        self.assertNotIn("PENDING", rows[-1])
        self.assertTrue(any("PENDING: Merge it once green" in row for row in rows[:header]))
        markdown = ledger.render(ledger.load())
        awaiting = markdown.split("## Awaiting your approval")[1].split("##")[0]
        self.assertNotIn(PR, awaiting)
        self.assertIn(f"## Approved once a condition holds (FYI)\n\n- **{PR}**", markdown)
        self.assertNotIn(ledger.ONCE_HEADER, listed("--open", "--kind", "task"))

    def test_the_guard_lets_no_call_through_on_it(self) -> None:
        self.propose_touch()
        self.once()
        call = self.event("Bash", command=TOUCH)
        self.assertFalse(self.allowed(call))
        self.assertIn(
            f"is approved once {CONDITION}, which has not been found holding", self.denial(call) or ""
        )

    def test_a_changed_proposal_waits_on_me_again(self) -> None:
        run("propose", PR, PLAN)
        self.once()
        run("propose", PR, PLAN + ", and post the release note")
        self.assertFalse(approvals.approved_once(self.item(PR)))
        self.assertTrue(approvals.needs_you_now(self.item(PR)))

    def test_the_same_proposal_again_with_a_new_recap_keeps_it(self) -> None:
        run("propose", PR, PLAN)
        self.once()
        run("propose", PR, PLAN, "--recap", "What: the rebase\nWhy: main moved")
        self.assertTrue(approvals.approved_once(self.item(PR)))

    def test_a_later_plain_yes_takes_its_place(self) -> None:
        run("propose", PR, PLAN)
        self.once()
        run("approve", PR, "--quote", "Yes, go now")
        self.assertFalse(approvals.approved_once(self.item(PR)))
        self.assertEqual(self.item(PR)["proposal"]["approval"]["quote"], "Yes, go now")

    def test_once_met_a_plan_has_my_recorded_yes(self) -> None:
        run("propose", PR, PLAN)
        self.once()
        said = run("approve", PR, "--met", "the connector shows in claude mcp list")
        self.assertIn(f"bosun ledger resolve '{PR}' done", said)
        item = self.item(PR)
        self.assertEqual(item["proposal"]["approval"]["quote"], WORDS)
        self.assertEqual(approvals.proposal_status(item["proposal"]), approvals.APPROVED_UNUSED)
        self.assertEqual(approvals.label_now(item), approvals.APPROVED_TEXT_LABEL)
        self.assertEqual(item["history"][-1][approvals.ONCE_KEY], CONDITION)
        self.assertEqual(item["history"][-1]["met"], "the connector shows in claude mcp list")
        self.assertNotIn(ledger.ONCE_HEADER, listed("--open"))

    def test_once_met_a_call_waits_on_my_yes_in_the_moment(self) -> None:
        self.propose_touch()
        self.once()
        said = run("approve", PR, "--met", "the connector is on")
        self.assertIn("waits on my yes again", said)
        item = self.item(PR)
        self.assertNotIn("approval", item["proposal"])
        self.assertTrue(approvals.needs_you_now(item))
        self.assertIn(f"PENDING: {item['proposal']['action']}", listed("--open"))
        self.assertFalse(self.allowed(self.event("Bash", command=TOUCH)))

    def test_refusals(self) -> None:
        with self.assertRaisesRegex(ledger.LedgerError, "no pending proposal"):
            self.once()
        run("propose", PR, PLAN)
        with self.assertRaisesRegex(ledger.LedgerError, "no yes of mine waiting on a condition"):
            run("approve", PR, "--met", "it holds")
        with self.assertRaisesRegex(ledger.LedgerError, "--once takes the condition"):
            self.once(condition="  ")
        with self.assertRaisesRegex(ledger.LedgerError, "--quote takes my exact words"):
            run("approve", PR, "--once", CONDITION)
        self.once()
        with self.assertRaisesRegex(ledger.LedgerError, "--met takes no --quote"):
            run("approve", PR, "--met", "it holds", "--quote", "yes")
        run("approve", PR, "--met", "it holds")
        with self.assertRaisesRegex(ledger.LedgerError, "does not wait on me"):
            self.once()

    def test_from_a_session_my_words_are_checked(self) -> None:
        self.approving_in(agent_state.CallingSession("claude", 4242, self.transcript, True))
        run("propose", PR, PLAN)
        self.say(typed("what is on my plate today?", datetime.now(UTC)))
        with self.assertRaisesRegex(ledger.LedgerError, f"does not count as my approval of {PR}"):
            self.once()
        self.assertFalse(approvals.approved_once(self.item(PR)))
        self.say(typed(WORDS, datetime.now(UTC)))
        self.once()
        self.assertIn(approvals.VERIFIED_KEY, self.item(PR)["history"][-1])
        run("approve", PR, "--met", "it holds")
        item = self.item(PR)
        self.assertTrue(approvals.verified_when(item, item["proposal"]["approval"]))


class LearningOnceTest(ApprovalsTestCase):
    def setUp(self) -> None:
        super().setUp()
        run("upsert", LEARN, "--kind", "learning", "--title", "Alerts reach me on Slack")
        run("propose", LEARN, "set BOSUN_ALERT_SLACK_USER in bosun.env")

    def test_learn_approve_once_then_met_lets_apply_go_without_a_quote(self) -> None:
        args = argparse.Namespace(id=LEARN, quote=WORDS, once=CONDITION)
        config = argparse.Namespace(learn_dir=Path(self.tmp.name) / "learn")
        self.assertEqual(learn.cmd_approve_once(config, args), 0)  # type: ignore[arg-type]
        self.assertTrue(approvals.approved_once(self.item(LEARN)))
        lines = learn.waiting_lines()
        self.assertEqual(lines[0], "waiting for your approval: none")
        self.assertIn(f"  {LEARN}: Alerts reach me on Slack (approved once {CONDITION})", lines)
        self.approving_in(agent_state.CallingSession("claude", 4242, self.transcript, True))
        with self.assertRaisesRegex(ledger.LedgerError, "takes my words of yes"):
            ledger.learning_yes(LEARN, None)  # not yet: the condition has not been found holding
        said = run("approve", LEARN, "--met", "the connector is on")
        self.assertIn(f"bosun learn apply '{LEARN}'", said)
        self.assertEqual(ledger.learning_yes(LEARN, None), f"my yes once {CONDITION}: '{WORDS}'")
        self.assertEqual(
            learn.waiting_lines(),
            [
                "waiting for your approval: none",
                learn.MADE_HEADER,
                f"  {LEARN}: Alerts reach me on Slack ({approvals.APPROVED_TEXT_LABEL})",
            ],
        )

    def test_a_plain_learning_proposal_still_waits_for_me(self) -> None:
        self.assertEqual(
            learn.waiting_lines(), ["waiting for your approval:", f"  {LEARN}: Alerts reach me on Slack"]
        )
