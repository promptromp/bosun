"""The `bosun pr-wait` runs yesterday's orchestrator conversation left, carried into today's
(lib/carried_waits.py): which background work qualifies (only whole `bosun pr-wait` commands, from the last
turn's Stop signal of the running conversation), the saved file for one conversation, the prompt that hands
them over, and the command line. Fictional data: acme's invoice exporter."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import carried_waits
import signals


URL = "https://github.com/acme/exporter/pull/102"
OTHER = "https://github.com/acme/exporter/pull/103"
WAIT = f"bosun pr-wait {URL} --until ready"
NOW = datetime(2026, 12, 15, 0, 15)
SESSION = "11111111-0000-0000-0000-000000000001"


def stop(*tasks: dict[str, str], at: datetime = NOW) -> dict[str, Any]:
    at_text = at.isoformat(timespec="seconds")
    return {"at": at_text, "event": "Stop", "session": SESSION, "running": list(tasks)}


def shell(command: str) -> dict[str, str]:
    return {"type": "shell", "what": command[:80], "command": command}


def ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


class IsPrWaitTest(unittest.TestCase):
    def test_a_plain_wait_by_any_path_to_bosun(self) -> None:
        for command in (
            f"bosun pr-wait {URL}",
            f"/Users/me/.local/bin/bosun pr-wait {URL} {OTHER} --until ready",
            f"bosun pr-wait '{URL}' --since 2026-12-14T23:00:00",
        ):
            with self.subTest(command=command):
                self.assertTrue(carried_waits.is_pr_wait(command))

    def test_anything_around_it_or_arguments_it_refuses(self) -> None:
        for command in (
            f"bosun pr-wait {URL} && echo merged",
            f"bosun pr-wait {URL}; sleep 60",
            f"bosun pr-wait {URL} | tail -1",
            f"bosun pr-wait {URL} > /tmp/wait.out",
            f"timeout 600 bosun pr-wait {URL}",
            f"bosun pr-wait {URL} --since $(date)",
            f"bosun pr-wait {URL}\nbosun pr-wait {OTHER}",
            f"bosun pr-wait '{URL}",
            f"bosun pr-wait {URL} --every 5",
            f"bosun pr-wait {URL} --until never",
            "bosun pr-wait not-a-pr",
            "bosun pr-wait",
            f"bosun pr-threads {URL}",
            f"notbosun pr-wait {URL}",
            "sleep 600",
            "",
        ):
            with self.subTest(command=command):
                self.assertFalse(carried_waits.is_pr_wait(command))


class CarryTest(unittest.TestCase):
    def test_only_whole_pr_waits_are_carried(self) -> None:
        other = f"bosun pr-wait {OTHER}"
        found = carried_waits.carry(stop(shell(WAIT), shell(other)), ms(NOW))
        self.assertEqual(found, carried_waits.Carry(waits=(WAIT, other)))

    def test_anything_else_running_holds_it_back(self) -> None:
        subagent = {"type": "subagent", "what": "Run the export suite"}
        cut = {"type": "shell", "what": WAIT[:77] + "..."}  # longer than signals keep whole
        for tasks in ((shell(WAIT), shell("sleep 600")), (shell(WAIT), subagent), (cut,)):
            with self.subTest(tasks=tasks):
                found = carried_waits.carry(stop(*tasks), ms(NOW))
                self.assertEqual(found.waits, ())
                self.assertIn("not only bosun pr-wait", found.why_not)

    def test_no_signal_nothing_running_or_a_full_list_holds_it_back(self) -> None:
        full = stop(*(shell(f"bosun pr-wait {URL[:-3]}{n}") for n in range(signals.MAX_TASKS)))
        for entry, why in ((None, "no Stop signal"), (stop(), "nothing on record"), (full, "as many as")):
            with self.subTest(why=why):
                found = carried_waits.carry(entry, ms(NOW))
                self.assertEqual(found.waits, ())
                self.assertIn(why, found.why_not)

    def test_a_stop_older_than_the_status_holds_it_back(self) -> None:
        late_status = ms(NOW + carried_waits.STOP_SLACK + timedelta(seconds=1))
        self.assertIn("older than its status", carried_waits.carry(stop(shell(WAIT)), late_status).why_not)
        on_time = ms(NOW + carried_waits.STOP_SLACK - timedelta(seconds=1))
        self.assertEqual(carried_waits.carry(stop(shell(WAIT)), on_time).waits, (WAIT,))
        self.assertEqual(carried_waits.carry(stop(shell(WAIT)), None).waits, (WAIT,))

    def test_the_prompt_names_each_wait_whole(self) -> None:
        text = carried_waits.prompt([WAIT, f"bosun pr-wait {OTHER}"])
        self.assertIn(f"- `{WAIT}`\n- `bosun pr-wait {OTHER}`", text)
        self.assertIn("Start each again in the background", text)


class FilesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.state = Path(tempfile.mkdtemp())

    def test_saved_for_one_conversation_only(self) -> None:
        carried_waits.save(self.state, "orch", "orch-2026-12-15", [WAIT], NOW)
        self.assertEqual(carried_waits.saved_for(self.state, "orch", "orch-2026-12-15"), (WAIT,))
        self.assertEqual(carried_waits.saved_for(self.state, "orch", "orch-2026-12-16", drop_stale=False), ())
        self.assertTrue(carried_waits.path(self.state, "orch").exists(), "a dry run removes nothing")
        self.assertEqual(carried_waits.saved_for(self.state, "orch", "orch-2026-12-16"), ())
        self.assertFalse(carried_waits.path(self.state, "orch").exists(), "a stale file is removed")

    def test_an_unreadable_file_is_none_and_removed(self) -> None:
        target = carried_waits.path(self.state, "orch")
        target.parent.mkdir(parents=True)
        target.write_text("{not json")
        self.assertEqual(carried_waits.saved_for(self.state, "orch", "orch-2026-12-15"), ())
        self.assertFalse(target.exists())

    def test_a_save_replaces_the_last_and_leaves_no_temporary_file(self) -> None:
        carried_waits.save(self.state, "orch", "orch-2026-12-15", [WAIT], NOW)
        carried_waits.save(self.state, "orch", "orch-2026-12-15", [f"bosun pr-wait {OTHER}"], NOW)
        self.assertEqual(
            carried_waits.saved_for(self.state, "orch", "orch-2026-12-15"), (f"bosun pr-wait {OTHER}",)
        )
        self.assertEqual([p.name for p in (self.state / carried_waits.DIR).iterdir()], ["orch.json"])


class CommandLineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.state = Path(tempfile.mkdtemp())
        self.record: dict[str, Any] | None = {"sessionId": SESSION, "statusUpdatedAt": ms(datetime.now())}
        patcher = mock.patch("agent_state.record", side_effect=lambda pid: self.record)
        patcher.start()
        self.addCleanup(patcher.stop)

    def signal(self, *commands: str) -> None:
        tasks = [{"type": "shell", "status": "running", "command": c} for c in commands]
        hook = {"session_id": SESSION, "hook_event_name": "Stop", "background_tasks": tasks}
        signals.record("orch", json.dumps(hook), {"BOSUN_STATE_DIR": str(self.state)})

    def run_main(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = carried_waits.main(["--state-dir", str(self.state), "--window", "orch", *argv])
        return code, out.getvalue()

    def test_check_prints_the_waits_and_writes_nothing(self) -> None:
        self.signal(WAIT)
        self.assertEqual(self.run_main("check", "--pid", "42"), (0, f"{WAIT}\n"))
        self.assertFalse(carried_waits.path(self.state, "orch").exists())

    def test_check_says_why_not(self) -> None:
        self.signal(WAIT, "make watch")
        code, out = self.run_main("check", "--pid", "42")
        self.assertEqual(code, carried_waits.NOT_CARRIED)
        self.assertIn("shell `make watch`", out)
        self.record = None
        self.assertEqual(self.run_main("check", "--pid", "42")[1], "its agent is not running\n")

    def test_a_signal_of_another_conversation_does_not_count(self) -> None:
        self.signal(WAIT)
        assert self.record is not None
        self.record["sessionId"] = "22222222-0000-0000-0000-000000000002"
        self.assertEqual(self.run_main("check", "--pid", "42")[0], carried_waits.NOT_CARRIED)

    def test_carry_then_prompt_then_delivered(self) -> None:
        self.signal(WAIT)
        self.assertEqual(self.run_main("carry", "--pid", "42", "--conversation", "orch-2026-12-15")[0], 0)
        code, out = self.run_main("prompt", "--conversation", "orch-2026-12-15")
        self.assertEqual(code, 0)
        self.assertIn(f"`{WAIT}`", out)
        self.assertEqual(self.run_main("delivered"), (0, ""))
        self.assertEqual(self.run_main("prompt", "--conversation", "orch-2026-12-15"), (1, ""))

    def test_carry_with_nothing_to_carry_clears_what_was_saved(self) -> None:
        carried_waits.save(self.state, "orch", "orch-2026-12-15", [WAIT], NOW)
        self.signal("make watch")
        code, _ = self.run_main("carry", "--pid", "42", "--conversation", "orch-2026-12-15")
        self.assertEqual(code, carried_waits.NOT_CARRIED)
        self.assertFalse(carried_waits.path(self.state, "orch").exists())

    def test_a_missing_option_is_a_usage_error(self) -> None:
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            self.assertEqual(self.run_main("carry", "--pid", "42")[0], 2)
        self.assertIn("needs --conversation", said.getvalue())


if __name__ == "__main__":
    unittest.main()
