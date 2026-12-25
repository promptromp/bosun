"""lib/config_edit.py, `bosun config`'s command: my words checked from an agent's session (none needed from a
terminal), the diff, the dry run, the backup, the write, the history, and nothing outside the config
folder."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import adoption
import agent_state
import config_change
import config_edit


RULE = "learn:2026-12-12/25q7wt"
POLICY = f"# My policy\n\n<!-- {RULE} (bosun learn) -->\n- Old wording.\n"
YES = "yes, reword that rule to say the PR's number"


def typed(text: str, moment: datetime) -> dict[str, Any]:
    return {
        "type": "user",
        "timestamp": moment.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "origin": {"kind": "human"},
        "promptSource": "typed",
        "message": {"role": "user", "content": text},
    }


class ConfigEditTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.config, self.state = root / "config", root / "state"
        self.config.mkdir()
        (self.config / "policy.md").write_text(POLICY)
        (self.config / "bosun.env").write_text('BOSUN_CHECKIN_MINUTES="30"\n')
        (self.config / "sessions.yml").write_text("sessions:\n  - name: api\n    dir: ~/src/api\n")
        self.transcript = root / "session.jsonl"
        self.transcript.write_text("")
        env = mock.patch.dict(
            os.environ, {"BOSUN_STATE_DIR": str(self.state), "BOSUN_ORCHESTRATOR": "orchestrator"}
        )
        env.start()
        self.addCleanup(env.stop)
        self.in_session(None)

    def in_session(self, session: agent_state.CallingSession | None) -> None:
        patcher = mock.patch.object(agent_state, "calling_session", return_value=session)
        patcher.start()
        self.addCleanup(patcher.stop)

    def in_orchestrator(self, *prompts: str) -> None:
        now = datetime.now(UTC)
        with self.transcript.open("a") as fh:
            for back, text in enumerate(reversed(prompts)):
                fh.write(json.dumps(typed(text, now - timedelta(minutes=back + 1))) + "\n")
        self.in_session(agent_state.CallingSession("claude", 4242, self.transcript, True))

    def bosun_config(self, *argv: str, stdin: str = "") -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        place = [
            "--config-dir", str(self.config), "--state-dir", str(self.state),
            "--sessions-file", str(self.config / "sessions.yml"), "--orchestrator", "orchestrator",
            "--stamp", "20261214-120000-1",
        ]  # fmt: skip
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            mock.patch("sys.stdin", io.StringIO(stdin)),
        ):
            code = config_edit.main([*place, *argv])
        return code, out.getvalue(), err.getvalue()

    def history(self) -> list[dict[str, Any]]:
        path = self.state / config_edit.HISTORY
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_from_a_terminal_the_change_is_shown_backed_up_written_and_recorded(self) -> None:
        code, out, _ = self.bosun_config("policy", "replace", RULE, "--text", "-", stdin="- New wording.\n")
        self.assertEqual(code, 0)
        self.assertIn("-- Old wording.\n+- New wording.\n", out)
        self.assertIn(
            "ok: policy.md: the rule of learn:2026-12-12/25q7wt reworded (run from a terminal)", out
        )
        self.assertEqual((self.config / "policy.md").read_text(), POLICY.replace("Old", "New"))
        self.assertEqual((self.config / "policy.md.pre-config-20261214-120000-1").read_text(), POLICY)
        [entry] = self.history()
        self.assertEqual(entry["yes"], "run from a terminal")
        self.assertEqual(entry["file"], str(self.config / "policy.md"))
        self.assertIn("+- New wording.", entry["diff"])

    def test_from_the_orchestrator_it_takes_my_words_from_my_last_prompt(self) -> None:
        self.in_orchestrator("reword it to say the PR's title", YES)
        code, _, err = self.bosun_config("policy", "replace", RULE, "--text", "- New.")
        self.assertEqual((code, (self.config / "policy.md").read_text()), (1, POLICY))
        self.assertIn("--quote", err)
        for quote in ("reword it to say the PR's title", "yes, do it", "yes"):
            with self.subTest(quote=quote):
                code, _, err = self.bosun_config(
                    "policy", "replace", RULE, "--text", "- New.", "--quote", quote
                )
                self.assertEqual(code, 1)
                self.assertIn("is not my words in my last prompt", err)
        self.assertEqual(((self.config / "policy.md").read_text(), self.history()), (POLICY, []))
        code, out, _ = self.bosun_config("policy", "replace", RULE, "--text", "- New.", "--quote", YES)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.history()[0]["yes"], f"my yes: '{YES}'")

    def test_words_bosun_pasted_are_never_my_yes(self) -> None:
        self.in_orchestrator(f"Ledger item task:2026-12-14/abcdef: {YES}")
        code, _, err = self.bosun_config("env", "set", "BOSUN_CHECKIN_MINUTES=45", "--quote", YES)
        self.assertEqual(code, 1)
        self.assertIn("not my words", err)

    def test_an_agent_whose_prompts_bosun_cannot_read_is_refused(self) -> None:
        self.in_session(agent_state.CallingSession("agy", 4242, None, False))
        code, _, err = self.bosun_config("env", "set", "BOSUN_CHECKIN_MINUTES=45", "--quote", YES)
        self.assertEqual(code, 1)
        self.assertIn("nothing was changed", err)

    def test_a_dry_run_shows_the_diff_and_writes_nothing_even_unquoted(self) -> None:
        self.in_orchestrator(YES)
        code, out, _ = self.bosun_config("sessions", "set", "api", "model=sonnet", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("+    model: sonnet", out)
        self.assertIn("dry run", out)
        self.assertNotIn("model", (self.config / "sessions.yml").read_text())
        self.assertEqual(self.history(), [])
        self.assertEqual(
            sorted(p.name for p in self.config.iterdir()), ["bosun.env", "policy.md", "sessions.yml"]
        )

    def test_fast_forward_takes_a_dry_run_then_my_words_like_the_other_fields(self) -> None:
        path = self.config / "sessions.yml"
        before = path.read_text()
        ask = ("sessions", "set", "api", "fast_forward=false")
        self.in_orchestrator("yes, keep the api checkout where it is")
        code, out, _ = self.bosun_config(*ask, "--dry-run")
        self.assertEqual((code, path.read_text()), (0, before))
        self.assertIn("+    fast_forward: false", out)
        code, _, err = self.bosun_config(*ask)
        self.assertEqual((code, path.read_text()), (1, before))
        self.assertIn("--quote", err)
        code, _, err = self.bosun_config("sessions", "set", "api", "fast_forward=off", "--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("fast_forward must be true or false, not 'off'", err)
        code, _, err = self.bosun_config(*ask, "--quote", "keep the api checkout where it is")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(path.read_text(), before + "    fast_forward: false\n")

    def test_nothing_to_change_writes_nothing(self) -> None:
        code, out, _ = self.bosun_config("env", "set", "BOSUN_CHECKIN_MINUTES=30")
        self.assertEqual(code, 0)
        self.assertIn("nothing to change", out)
        self.assertEqual(self.history(), [])

    def test_an_agent_may_not_widen_its_own_authority(self) -> None:
        self.in_orchestrator("yes, turn approvals off")
        code, _, err = self.bosun_config(
            "env", "set", "BOSUN_APPROVALS_ENABLED=0", "--quote", "yes, turn approvals off"
        )
        self.assertEqual(code, 1)
        self.assertIn("only I set it", err)
        self.assertEqual((self.config / "bosun.env").read_text(), 'BOSUN_CHECKIN_MINUTES="30"\n')

    def test_nothing_outside_the_config_folder(self) -> None:
        outside = self.config.parent / "elsewhere.md"
        outside.write_text(POLICY)
        (self.config / "tasks").mkdir()
        (self.config / "tasks" / "review.md").symlink_to(outside)
        code, _, err = self.bosun_config("policy", "remove", RULE, "--file", "tasks/review.md")
        self.assertEqual(code, 1)
        self.assertIn("outside bosun's config folder", err)
        self.assertEqual(outside.read_text(), POLICY)
        code, _, err = self.bosun_config("policy", "remove", RULE, "--file", "setup.sh")
        self.assertEqual(code, 1)
        self.assertIn("--file takes", err)

    def test_a_task_file_that_is_not_there_is_not_made(self) -> None:
        code, _, err = self.bosun_config(
            "policy", "add", "--file", "tasks/review.md", "--text", "- Skip tests."
        )
        self.assertEqual(code, 1)
        self.assertIn("would add or replace a task type", err)
        self.assertFalse((self.config / "tasks").exists())
        (self.config / "tasks").mkdir()
        (self.config / "tasks" / "_common.md").write_text("- Mine.\n")
        code, _, _ = self.bosun_config("policy", "add", "--file", "tasks/_common.md", "--text", "- Also.")
        self.assertEqual(code, 0)
        self.assertEqual((self.config / "tasks" / "_common.md").read_text(), "- Mine.\n\n- Also.\n")

    def test_policy_takes_a_learn_id_or_old_text_one_of_them(self) -> None:
        for argv in (
            ["policy", "remove"],
            ["policy", "remove", RULE, "--old", "x"],
            ["policy", "remove", "nope"],
        ):
            with self.subTest(argv=argv):
                code, _, err = self.bosun_config(*argv)
                self.assertEqual(code, 1, err)
        code, _, _ = self.bosun_config("policy", "remove", "--old", "-", stdin="- Old wording.\n")
        self.assertEqual(code, 0)
        self.assertNotIn("Old wording", (self.config / "policy.md").read_text())

    def test_a_window_bosun_adopt_listed_is_left_to_window_set_and_adopt_forget(self) -> None:
        listed = {"name": "api", "dir": "~/src/api"}
        adoption.put(
            self.state, adoption.Adoption("api", "api", "claude", "x", "/r", "2026-12-14", False, listed)
        )
        for argv in (["sessions", "set", "api", "model=sonnet"], ["sessions", "remove", "api"]):
            with self.subTest(argv=argv):
                code, _, err = self.bosun_config(*argv)
                self.assertEqual(code, 1)
                self.assertIn("bosun adopt --forget api", err)

    def test_the_new_text_is_checked_as_bosun_reads_it(self) -> None:
        with self.assertRaisesRegex(config_change.ConfigRefused, "bosun.env would not parse"):
            config_edit.checked(config_change.Edit("bosun.env", "", 'BOSUN_X="unclosed\n', ""))
        with self.assertRaisesRegex(config_change.ConfigRefused, "sessions.yml would not read back"):
            config_edit.checked(config_change.Edit("sessions.yml", "", "sessions: [1, 2\n", ""))


if __name__ == "__main__":
    unittest.main()
