"""What a plan shows me for approval, checked against the ledger at the orchestrator's stop
(lib/plan_check.py), and the guard's Stop hook over it (`bosun guard --stop`)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import approvals
import guard
import plan_check
from test_approvals import PR, TOUCH, ApprovalsTestCase, run


MERGE = "gh pr merge https://github.com/acme/exporter/pull/111 --squash"
ROUNDING = "mypr:acme/exporter#111"
DANA = "out:2026-12-05/dana01"


def gated(code: str) -> bool:
    return code.startswith(("gh pr merge", "gh pr ready", "touch", "mcp__slack__send"))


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

    def test_an_unrecorded_or_unnamed_or_changed_call_is_a_problem(self) -> None:
        reply = plan(
            "1. mypr:acme/exporter#109: mark it ready: `gh pr ready 109`",  # no proposal
            f"2. merge #111 too: `{MERGE}`",  # no ledger id
            f"3. {ROUNDING}: merge it: `{MERGE} --admin`",  # another command than the proposal's
            '4. Slack DM to Erik: "Hi Erik, the export is late today."',  # a message with no item
        )
        found = self.check(reply)
        self.assertEqual([line.split(":")[0] for line in found], ["1", "2", "3", "4"])
        self.assertIn("has no pending proposal", found[0])
        self.assertIn("names no ledger item", found[1])
        self.assertIn(f"{ROUNDING}'s proposal is `{MERGE}`", found[2])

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
        reply = plan(f"1. {ROUNDING}0: `{MERGE}`")
        self.assertIn("names no ledger item", self.check(reply)[0])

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
        self.assertIn("1: mypr:acme/exporter#102 has no pending proposal", blocked["reason"])
        self.assertIn("bosun ledger propose", blocked["reason"])
        self.assertIsNone(self.stop(reply, active=True))  # never twice in a row
        self.assertIsNone(self.stop(reply, BOSUN_APPROVALS_ENABLED="0"))
        run("propose", PR, "--run", TOUCH)
        self.assertIsNone(self.stop(reply))

    def test_gated_code_is_the_guards_gate(self) -> None:
        self.assertTrue(guard.is_gated_code(MERGE, ()))
        self.assertTrue(guard.is_gated_code("acme-deploy run prod", ((("acme-deploy", "run"), "a deploy"),)))
        self.assertFalse(guard.is_gated_code("gh pr view 7", ()))
        self.assertFalse(guard.is_gated_code("", ()))
        self.assertTrue(guard.is_gated_code("mcp__plugin_slack_slack__slack_send_message", ()))


if __name__ == "__main__":
    unittest.main()
