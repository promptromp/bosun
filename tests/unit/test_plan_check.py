"""What a plan shows me for approval, checked against the ledger at the orchestrator's stop
(lib/plan_check.py), and the guard's Stop hook over it (`bosun guard --stop`)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import approvals
import claude_state
import guard
import plan_check
from test_approvals import PR, TOUCH, ApprovalsTestCase, run


MERGE = "gh pr merge https://github.com/acme/exporter/pull/111 --squash"
ROUNDING = "mypr:acme/exporter#111"
DANA = "out:2026-12-05/dana01"


def gated(code: str) -> bool:
    return code.startswith(("gh pr merge", "gh pr ready", "touch", "mcp__slack__send"))


LEARN = "learn:2026-12-09/kk23hd"
GH_API = "gh api repos/acme/exporter/pulls/111/comments"


def gated_or_api(code: str) -> bool:
    return gated(code) or code.startswith("gh api")


def proposed(spec: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"proposal": {"spec": spec, "proposed_at": "2026-12-05T10:00:00+00:00", **extra}}


ITEMS: dict[str, Any] = {
    ROUNDING: proposed(approvals.run_spec(MERGE)),
    DANA: proposed({"type": approvals.SLACK, "channel": "D0000000001", "text": "Hi Dana, can we drop it?"}),
    "mypr:acme/exporter#109": {},
}


def plan(*lines: str, after: str = "**FYI**\n- CI is green on #110") -> str:
    return "\n".join(["Here is the plan.", "", "**Needs your approval**", *lines, "", after])


class EntriesTest(unittest.TestCase):
    def test_numbered_entries_under_the_heading_only(self) -> None:
        reply = plan(
            f"1. {ROUNDING}: squash-merge it:",
            f"   `{MERGE}`",
            '2) out:2026-12-05/dana01: Slack DM to Dana: "Hi Dana, can we drop it?"',
            after="## Handled automatically\n3. not an entry: `gh pr merge 7`",
        )
        found = plan_check.entries(reply)
        self.assertEqual([e.number for e in found], ["1", "2"])
        self.assertEqual(found[0].code, [MERGE])
        self.assertEqual(plan_check.entries("**Handled automatically**\n1. `gh pr merge 7`"), [])

    def test_fenced_code_counts_as_its_code(self) -> None:
        reply = plan(f"1. {ROUNDING}: merge it", "   ```", f"   {MERGE}", "   ```")
        self.assertEqual(plan_check.entries(reply)[0].code, [MERGE])


class ProblemsTest(unittest.TestCase):
    def check(self, reply: str) -> list[str]:
        return [f"{p.number}: {p.what}" for p in plan_check.problems(reply, ITEMS, gated)]

    def test_recorded_as_shown_is_no_problem(self) -> None:
        reply = plan(
            f"1. {ROUNDING}: squash-merge it: `{MERGE}`",
            f'2. {DANA}: Slack DM to Dana: "Hi Dana, can we drop the shared password?"',  # shortened
            "3. task:2026-12-05/abc123: accept it and delegate it to exporter",  # no outward call
        )
        self.assertEqual(self.check(reply), [])

    def test_an_unrecorded_or_changed_call_is_a_problem(self) -> None:
        reply = plan(
            "1. mypr:acme/exporter#109: mark it ready: `gh pr ready 109`",  # no proposal
            "2. Mark #112 ready: `gh pr ready 112`",  # no id, and no item has this command
            f"3. {ROUNDING}: merge it: `{MERGE} --admin`",  # another command than the proposal's
            '4. Slack DM to Erik: "Hi Erik, the export is late today."',  # no id, and no item has this text
        )
        found = self.check(reply)
        self.assertEqual([line.split(":")[0] for line in found], ["1", "2", "3", "4"])
        self.assertIn("is not a pending proposal of mypr:acme/exporter#109", found[0])
        self.assertIn("`gh pr ready 112` is not any pending proposal", found[1])
        self.assertIn(f"`{MERGE} --admin` is not a pending proposal of {ROUNDING}", found[2])
        self.assertIn("its message is not any pending proposal", found[3])

    def test_an_entry_without_its_id_is_matched_by_its_exact_call(self) -> None:
        reply = plan(
            f"1. **Merge #111** through the queue: `{MERGE}`. Reply yes.",
            '2. Slack DM to Dana: "Hi Dana, can we drop it?"',
            '3. Slack DM to Dana: "Hi Dana, can we..."',  # shortened, still part of the recorded text
        )
        self.assertEqual(self.check(reply), [])

    def test_a_slack_item_or_a_mention_is_no_outward_call(self) -> None:
        items = {**ITEMS, "slack:C0000000001/1700000032.000032": {}}
        reply = plan(
            '1. Accept slack:C0000000001/1700000032.000032: Lena asked "can the export skip drafts?"',
            '2. task:2026-12-05/abc123: "Forget this Mac" on the phone; it reaches Slack later',
        )
        self.assertEqual(plan_check.problems(reply, items, gated), [])

    def test_the_heading_not_a_mention_of_it(self) -> None:
        reply = "Nothing below needs your approval yet.\n\n" + plan(f"1. merge it: `{MERGE} --admin`")
        self.assertEqual([e.number for e in plan_check.entries(reply)], ["1"])
        self.assertEqual(plan_check.entries("Nothing needs your approval.\n1. `gh pr merge 7`"), [])
        for heading in ("## Needs your approval", "**Needs your approval (2)**", "Needs your approval:"):
            self.assertEqual(len(plan_check.entries(f"{heading}\n1. `gh pr merge 7`")), 1, heading)

    def test_a_used_or_settled_proposal_is_not_pending(self) -> None:
        spec = approvals.run_spec(MERGE)
        used = proposed(spec, approval={"hash": approvals.spec_hash(spec), "used_at": "2026-12-05T10:05:00Z"})
        reply = plan(f"1. {ROUNDING}: `{MERGE}`")
        for item in ({}, used):
            with self.subTest(item=item):
                self.assertEqual(
                    [p.number for p in plan_check.problems(reply, {ROUNDING: item}, gated)], ["1"]
                )
        failed = proposed(spec, approval={"hash": "x", "used_at": "2026-12-05T10:05:00Z", "failed": True})
        self.assertEqual(plan_check.problems(reply, {ROUNDING: failed}, gated), [])  # needs me again

    def test_an_id_must_be_named_whole(self) -> None:
        self.assertEqual(plan_check.named_items(plan_check.Entry("1", f"{ROUNDING}0: merge"), ITEMS), [])
        self.assertEqual(
            plan_check.named_items(plan_check.Entry("1", f"`{ROUNDING}`: merge"), ITEMS), [ROUNDING]
        )

    def test_a_pending_learning_change_quoting_a_command_is_no_outward_call(self) -> None:
        """2026-12-10: a learning change that adds a note to avoid `gh api` was sent back twice as an
        unrecorded `gh api` call. Its quoted commands are what to avoid, not a call it offers to run."""
        learning = {"kind": "learning", "state": "proposed", "proposal": {"action": "[learn: memory] ..."}}
        items = {**ITEMS, LEARN: learning}
        reply = plan(
            f"1. {LEARN}: a memory note: read PR threads with `bosun pr-threads`, never `{GH_API}`",
            "2. mypr:acme/exporter#109: mark it ready: `gh pr ready 109`",  # a real unrecorded call
        )
        found = plan_check.problems(reply, items, gated_or_api)
        self.assertEqual([p.number for p in found], ["2"])

    def test_a_learning_change_is_skipped_only_while_it_waits_alone(self) -> None:
        learning = {"kind": "learning", "state": "proposed", "proposal": {"action": "[learn: memory] ..."}}
        applied = {**learning, "state": "applied"}
        quoting = f"1. {LEARN}: a memory note: never `{GH_API}`"
        both = f"1. {LEARN} and mypr:acme/exporter#109: never `{GH_API}`; mark #109 ready: `gh pr ready 109`"
        cases = [(applied, quoting, ["1"]), (learning, both, ["1"]), (learning, quoting, [])]
        for item, line, expected in cases:
            with self.subTest(state=item["state"], line=line):
                found = plan_check.problems(plan(line), {**ITEMS, LEARN: item}, gated_or_api)
                self.assertEqual([p.number for p in found], expected)

    def test_no_plan_no_problem(self) -> None:
        self.assertEqual(self.check(f"Merged {ROUNDING} with `{MERGE}` as approved."), [])
        self.assertFalse(plan_check.mentions_plan("all quiet"))


class StopHookTest(ApprovalsTestCase):
    """`bosun guard --stop`: the orchestrator's turn is sent back once while its plan shows an outward call
    that is not a pending proposal as shown."""

    def stop(self, message: str, active: bool = False, **env: str) -> dict[str, Any] | None:
        event = {"hook_event_name": "Stop", "stop_hook_active": active, "last_assistant_message": message}
        return self.respond("--stop", event, **env)

    def test_an_unrecorded_plan_is_sent_back_once(self) -> None:
        reply = plan(f"1. {PR}: `{TOUCH}`")
        blocked = self.stop(reply)
        assert blocked is not None
        self.assertEqual(blocked["decision"], "block")
        self.assertIn(f"1: `{TOUCH}` is not a pending proposal of {PR}", blocked["reason"])
        self.assertIn("bosun ledger propose", blocked["reason"])
        self.assertIsNone(self.stop(reply, active=True))  # never twice in a row
        self.assertIsNone(self.stop(reply, BOSUN_APPROVALS_ENABLED="0"))
        run("propose", PR, "--run", TOUCH)
        self.assertIsNone(self.stop(reply))

    def test_a_plan_entry_for_a_pending_learning_change_is_not_sent_back(self) -> None:
        """The false alarm of 2026-12-10, through the hook and the real ledger: an entry for a pending
        learning change that quotes `gh api` passes, and an unrecorded outward call beside it does not."""
        run("upsert", LEARN, "--kind", "learning", "--title", "Avoid gh api", "--field", "target=memory")
        run("propose", LEARN, "[learn: memory] Avoid gh api\nChange: read threads with bosun pr-threads")
        note = f"1. {LEARN}: a memory note: read review threads with `bosun pr-threads`, never `{GH_API}`"
        self.assertIsNone(self.stop(plan(note)))
        blocked = self.stop(plan(note, f"2. {PR}: `{TOUCH}`"))
        assert blocked is not None
        self.assertIn(f"2: `{TOUCH}` is not a pending proposal of {PR}", blocked["reason"])
        self.assertNotIn("1:", blocked["reason"])

    def test_the_hooks_feedback_is_no_prompt_of_mine(self) -> None:
        """Claude Code records a blocked stop's reason as a meta user entry (2.1.33x), which is no prompt, so
        it can never stand in for my yes."""
        self.say(
            {
                "type": "user",
                "isMeta": True,
                "hookText": True,
                "timestamp": "2026-12-05T10:00:00.000Z",
                "message": {"role": "user", "content": "Stop hook feedback:\nbosun guard: ... 1 and 3 yes"},
            }
        )
        self.assertEqual(claude_state.delivered_prompts(self.transcript), [])

    def test_gated_code_is_the_guards_gate(self) -> None:
        self.assertTrue(guard.is_gated_code(MERGE, ()))
        self.assertTrue(guard.is_gated_code("acme-deploy run prod", ((("acme-deploy", "run"), "a deploy"),)))
        self.assertFalse(guard.is_gated_code("gh pr view 7", ()))
        self.assertFalse(guard.is_gated_code("", ()))
        self.assertTrue(guard.is_gated_code("mcp__plugin_slack_slack__slack_send_message", ()))


if __name__ == "__main__":
    unittest.main()
