"""Claude Code's hook signals: recording each event as one line, and reading them back."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import signals
import watchdog


NOON = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
SESSION = "alpha-session"


def payload(event: str, **fields: Any) -> dict[str, Any]:
    """A hook's input, shaped like Claude Code 2.1.312's (fictional values)."""
    return {"session_id": SESSION, "hook_event_name": event, "transcript_path": "/x.jsonl", **fields}


PERMISSION = payload(
    "PermissionRequest",
    tool_name="Bash",
    tool_input={"command": "make deploy-docs", "description": "Publish the docs"},
)
ASKING = payload(
    "Notification", notification_type="permission_prompt", message="Claude needs your permission"
)
IDLE = payload("Notification", notification_type="idle_prompt", message="Claude is waiting for your input")
STOP_RUNNING = payload(
    "Stop",
    background_tasks=[
        {"id": "a1", "type": "subagent", "status": "running", "description": "Run the export suite"},
        {"id": "b2", "type": "shell", "status": "running", "command": "sleep 600"},
        {"id": "c3", "type": "shell", "status": "completed", "command": "ls"},
    ],
)
STOP_CLEAN = payload("Stop", background_tasks=[])
LIMIT = payload(
    "StopFailure",
    error="rate_limit",
    last_assistant_message="You've hit your individual spend limit · run /usage-credits to ask your admin",
)
THROTTLED = payload(
    "StopFailure", error="rate_limit", last_assistant_message="API Error: 429 too many requests"
)


class SignalFromTest(unittest.TestCase):
    def test_a_permission_request_keeps_the_tool_and_what_it_runs(self) -> None:
        line = signals.signal_from(PERMISSION, NOON)
        assert line is not None
        self.assertEqual(line["event"], "PermissionRequest")
        self.assertEqual((line["kind"], line["detail"]), ("Bash", "make deploy-docs"))
        self.assertEqual(line["session"], SESSION)
        self.assertNotIn("transcript_path", line)
        self.assertNotIn("tool_use_id", line)  # 2.1.332's payload has none

    def test_a_permission_request_keeps_the_call_it_names(self) -> None:
        line = signals.signal_from({**PERMISSION, "tool_use_id": "toolu_0001"}, NOON)
        assert line is not None
        self.assertEqual(line["tool_use_id"], "toolu_0001")
        other = signals.signal_from({**STOP_CLEAN, "tool_use_id": "toolu_0001"}, NOON)
        assert other is not None
        self.assertNotIn("tool_use_id", other)

    def test_pre_tool_use_line_keeps_the_id(self) -> None:
        pre = payload(
            "PreToolUse", tool_name="Bash", tool_input={"command": "make test"}, tool_use_id="toolu_7"
        )
        at = NOON.replace(microsecond=250_000)
        line = signals.signal_from(pre, at)
        assert line is not None
        self.assertEqual((line["event"], line["kind"], line["detail"]), ("PreToolUse", "Bash", "make test"))
        self.assertEqual((line["tool_use_id"], line["at"]), ("toolu_7", "2026-01-05T12:00:00.250+00:00"))
        self.assertNotIn("agent", line)
        sub = signals.signal_from({**pre, "agent_id": "a01"}, at)
        assert sub is not None
        self.assertEqual(sub["agent"], "a01")
        for event in ("PostToolUse", "PostToolUseFailure"):
            with self.subTest(event=event):
                post = signals.signal_from({**pre, "hook_event_name": event}, at)
                assert post is not None
                self.assertEqual((post["event"], post["tool_use_id"]), (event, "toolu_7"))
                self.assertNotIn("detail", post)

    def test_pre_tool_use_line_keeps_its_inputs_digest_alone(self) -> None:
        """What the decision bridge binds a PermissionRequest by: the same input, the same digest, whatever
        its keys' order; never on other events, never the input itself."""
        pre = payload(
            "PreToolUse", tool_name="Bash", tool_input={"command": "make", "timeout": 5}, tool_use_id="t"
        )
        line = signals.signal_from(pre, NOON)
        assert line is not None
        self.assertEqual(line["input_sha"], signals.input_digest({"timeout": 5, "command": "make"}))
        self.assertNotEqual(line["input_sha"], signals.input_digest({"command": "make", "timeout": 6}))
        self.assertNotIn("make", line["input_sha"])
        for event in ("PostToolUse", "PermissionRequest"):
            with self.subTest(event=event):
                other = signals.signal_from({**pre, "hook_event_name": event}, NOON)
                assert other is not None
                self.assertNotIn("input_sha", other)

    def test_a_stop_keeps_only_the_work_still_running(self) -> None:
        line = signals.signal_from(STOP_RUNNING, NOON)
        assert line is not None
        self.assertEqual(
            line["running"],
            [
                {"type": "subagent", "what": "Run the export suite"},
                {"type": "shell", "what": "sleep 600", "command": "sleep 600"},
            ],
        )

    def test_a_shell_keeps_its_whole_command_redacted_unless_it_is_too_long(self) -> None:
        urls = (f"https://github.com/acme/exporter/pull/{n}" for n in range(3))
        long_wait = "bosun pr-wait " + " ".join(urls)
        made_up = "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6"  # pragma: allowlist secret gitleaks:allow
        secret = f"deploy --token={made_up}"
        huge = "x" * (signals.COMMAND_CHARS + 1)
        tasks = [{"type": "shell", "status": "running", "command": c} for c in (long_wait, secret, huge)]
        line = signals.signal_from(payload("Stop", background_tasks=tasks), NOON)
        assert line is not None
        kept, redacted, cut = line["running"]
        self.assertEqual(kept["command"], long_wait)
        self.assertTrue(kept["what"].endswith("..."))
        self.assertNotIn(made_up, redacted["command"])
        self.assertNotIn("command", cut)

    def test_a_stop_failure_keeps_the_error_type_and_text(self) -> None:
        line = signals.signal_from(LIMIT, NOON)
        assert line is not None
        self.assertEqual(line["kind"], "rate_limit")
        self.assertIn("spend limit", line["detail"])

    def test_session_events_keep_their_source_or_reason(self) -> None:
        start = signals.signal_from(payload("SessionStart", source="compact"), NOON)
        end = signals.signal_from(payload("SessionEnd", reason="prompt_input_exit"), NOON)
        self.assertEqual((start or {}).get("kind"), "compact")
        self.assertEqual((end or {}).get("kind"), "prompt_input_exit")

    def test_details_are_redacted_and_bounded(self) -> None:
        long = payload("Notification", notification_type="x", message="mail me@example.com " + "y" * 500)
        line = signals.signal_from(long, NOON) or {}
        self.assertIn("<email>", line["detail"])
        self.assertLessEqual(len(line["detail"]), signals.DETAIL_CHARS)

    def test_other_events_are_not_kept(self) -> None:
        self.assertIsNone(signals.signal_from(payload("UserPromptSubmit", prompt="hello"), NOON))
        self.assertIsNone(signals.signal_from(payload("SubagentStop"), NOON))


class FileTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def add(self, event: dict[str, Any], moment: datetime = NOON, window: str = "alpha") -> None:
        line = signals.signal_from(event, moment)
        assert line is not None
        signals.append(self.state_dir, window, line, 1 << 20)

    def load(self, session: str = SESSION) -> signals.Signals:
        return signals.Signals.load(self.state_dir, "alpha", session)

    def test_asking_names_the_permission_prompt(self) -> None:
        self.add(PERMISSION)
        self.add(ASKING, NOON + timedelta(seconds=6))
        self.assertEqual(self.load().asking(), "Bash: make deploy-docs")

    def test_asking_ignores_an_older_prompt_and_idle_reminders(self) -> None:
        self.add(PERMISSION)
        self.add(IDLE, NOON + timedelta(hours=1))
        later = (NOON + timedelta(minutes=30)).astimezone().replace(tzinfo=None)
        self.assertEqual(self.load().asking(later), "")
        self.assertEqual(self.load().asking(), "Bash: make deploy-docs")

    def test_another_session_of_the_window_never_counts(self) -> None:
        self.add(PERMISSION)
        self.assertEqual(self.load("a-later-claude").asking(), "")
        self.assertEqual(signals.Signals.load(self.state_dir, "alpha", None).entries, ())

    def test_running_is_the_last_finished_turn(self) -> None:
        self.add(STOP_RUNNING)
        self.assertEqual(
            signals.describe(self.load().running()), "subagent `Run the export suite`; shell `sleep 600`"
        )
        self.add(STOP_CLEAN, NOON + timedelta(minutes=5))
        self.assertEqual(self.load().running(), [])

    def test_a_usage_limit_stop_lasts_until_a_turn_finishes(self) -> None:
        self.add(LIMIT)
        self.assertIsNotNone(self.load().usage_limit_stop())
        self.add(STOP_CLEAN, NOON + timedelta(minutes=5))
        self.assertIsNone(self.load().usage_limit_stop())

    def test_a_short_rate_limit_is_not_a_usage_limit(self) -> None:
        self.add(THROTTLED)
        self.assertIsNone(self.load().usage_limit_stop())

    def test_the_file_keeps_its_newest_half_past_the_limit(self) -> None:
        line = signals.signal_from(ASKING, NOON) or {}
        for n in range(40):
            signals.append(self.state_dir, "alpha", {**line, "n": n}, 2000)
        kept = [
            json.loads(row)["n"]
            for row in signals.signals_path(self.state_dir, "alpha").read_text().splitlines()
        ]
        self.assertLess(len(kept), 40)
        self.assertEqual(kept[-1], 39)

    def test_a_trim_keeps_the_sessions_start(self) -> None:
        """claude_state.adopt finds a window's conversation by its SessionStart line: a long session's other
        lines never trim it away, and an older start is let go once a newer one is in the half kept."""
        line = signals.signal_from(ASKING, NOON) or {}
        signals.append(self.state_dir, "alpha", {"event": signals.SESSION_START, "session": "s1"}, 2000)
        for n in range(60):
            signals.append(self.state_dir, "alpha", {**line, "n": n}, 2000)
        rows = [json.loads(r) for r in signals.signals_path(self.state_dir, "alpha").read_text().splitlines()]
        starts = [r.get("session") for r in rows if r.get("event") == signals.SESSION_START]
        self.assertEqual(starts, ["s1"])
        self.assertEqual(rows[0].get("session"), "s1")
        self.assertLess(len(rows), 60)
        signals.append(self.state_dir, "alpha", {"event": signals.SESSION_START, "session": "s2"}, 2000)
        for n in range(60):
            signals.append(self.state_dir, "alpha", {**line, "n": n}, 2000)
        rows = [json.loads(r) for r in signals.signals_path(self.state_dir, "alpha").read_text().splitlines()]
        self.assertEqual([r.get("session") for r in rows if r.get("event") == signals.SESSION_START], ["s2"])


class RecordTest(unittest.TestCase):
    def test_bad_input_is_reported_and_never_raised(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(io.StringIO()) as err:
            signals.record("alpha", "{not json", {"BOSUN_STATE_DIR": tmp})
            signals.record("alpha", json.dumps(PERMISSION), {"BOSUN_STATE_DIR": tmp})
            self.assertTrue(signals.signals_path(Path(tmp), "alpha").is_file())
        [line] = err.getvalue().splitlines()
        self.assertIn("ERROR: signals: could not record a alpha hook event", line)
        # stamped as every log line, so the watchdog's log-errors check finds it in the hook log
        self.assertTrue(watchdog.is_alerting_error(line), line)

    def test_an_append_waits_for_one_that_holds_the_file(self) -> None:
        # The async hooks run at once (a PermissionRequest, then its Notification): a trim that read the file
        # before another hook's append would write it back without that line.
        with tempfile.TemporaryDirectory() as tmp:
            path = signals.signals_path(Path(tmp), "alpha")
            path.parent.mkdir(parents=True)
            line = signals.signal_from(ASKING, NOON) or {}
            appending = threading.Thread(target=signals.append, args=(Path(tmp), "alpha", line, 1 << 20))
            with signals.locked(path):
                appending.start()
                appending.join(0.3)
                self.assertTrue(appending.is_alive())
                self.assertFalse(path.exists())
            appending.join(5)
            self.assertEqual(len(path.read_text().splitlines()), 1)

    def test_a_window_name_cannot_leave_the_signals_folder(self) -> None:
        path = signals.signals_path(Path("/state"), "../x/y")
        self.assertEqual(path.parent, Path("/state") / signals.SIGNALS_DIR)


if __name__ == "__main__":
    unittest.main()
