"""lib/codex_state.py and lib/agent_state.py, over session files in the shape real Codex 0.166.0 writes."""

from __future__ import annotations

import contextlib
import fcntl
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agent_files
import agent_state
import agy_state
import claude_state
import codex_state
import download_marks
from agent_files import Whose


FIRST_LINES = Path(__file__).resolve().parents[1] / "fixtures" / "codex" / "first-lines"
SESSION_ID = "01a18dc6-0f72-7510-976b-71a3b7ade182"
REVIEWER_ID = "01a18dca-a921-7832-a186-29add4831a6a"
STARTED = "2026-10-30T17:05:30.180Z"
ENDED = "2026-10-30T17:05:35.328Z"


def event(kind: str, at: str = ENDED, **fields: Any) -> dict[str, Any]:
    return {"timestamp": at, "type": "event_msg", "payload": {"type": kind, **fields}}


def meta(session_id: str = SESSION_ID, source: object = "cli", cwd: str = "/work/api") -> dict[str, Any]:
    payload = {
        "id": session_id,
        "cwd": cwd,
        "cli_version": "0.166.0",
        "originator": "codex-tui",
        "source": source,
    }
    return {"timestamp": STARTED, "type": "session_meta", "payload": payload}


class CodexFiles(unittest.TestCase):
    """Codex's files and bosun's state folder in a temporary folder (no tests of its own)."""

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.state = self.root / "state"
        self.sessions = self.root / "sessions"
        self.config = self.root / "config.toml"
        for name, value in (("SESSIONS_DIR", self.sessions), ("CONFIG_FILE", self.config)):
            patch = mock.patch.object(codex_state, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        environment = mock.patch.dict(os.environ, {"BOSUN_STATE_DIR": str(self.state)})
        environment.start()
        self.addCleanup(environment.stop)

    def rollout(self, *entries: dict[str, Any], session_id: str = SESSION_ID) -> Path:
        folder = self.sessions / "2026" / "10" / "30"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"rollout-2026-10-30T17-05-30-{session_id}.jsonl"
        path.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
        return path

    def lsof_says(self, *lines: str) -> Any:
        result = subprocess.CompletedProcess([], 0, "\n".join(lines) + "\n", "")
        return mock.patch("subprocess.run", return_value=result)


class CodexTest(CodexFiles):
    def test_a_turn_in_progress_is_busy(self) -> None:
        path = self.rollout(meta(), event("task_started", STARTED), {"type": "response_item", "payload": {}})
        status, since = codex_state.turn_state(path)
        self.assertEqual(status, "busy")
        self.assertEqual(since, codex_state.epoch_ms(STARTED))

    def test_a_finished_or_interrupted_turn_is_idle(self) -> None:
        for ending in ("task_complete", "turn_aborted"):
            with self.subTest(ending=ending):
                path = self.rollout(meta(), event("task_started", STARTED), event(ending))
                self.assertEqual(codex_state.turn_state(path), ("idle", codex_state.epoch_ms(ENDED)))

    def test_a_prompt_quoting_a_turn_event_does_not_count(self) -> None:
        quoted = {
            "timestamp": ENDED,
            "type": "response_item",
            "payload": {"type": "message", "text": '"task_started"'},
        }
        path = self.rollout(meta(), event("task_started", STARTED), event("task_complete"), quoted)
        self.assertEqual(codex_state.turn_state(path)[0], "idle")

    def test_the_reviewer_s_session_is_not_the_window_s(self) -> None:
        guardian = {"subagent": {"other": "guardian"}}
        reviewer = self.rollout(meta(REVIEWER_ID, guardian), session_id=REVIEWER_ID)
        window = self.rollout(meta())
        self.assertEqual(codex_state.main_rollout([reviewer, window]), window)
        self.assertIsNone(codex_state.main_rollout([reviewer]))

    def test_whose_a_conversation_is_by_its_id(self) -> None:
        self.rollout(meta())
        self.rollout(meta(REVIEWER_ID, {"subagent": {"other": "guardian"}}), session_id=REVIEWER_ID)
        self.assertEqual(codex_state.whose_conversation(SESSION_ID), agent_files.Conversation(Whose.PERSON))
        reviewer = codex_state.whose_conversation(REVIEWER_ID)
        self.assertEqual(reviewer.whose, Whose.HELPER)
        self.assertIn("reviewer", reviewer.what)
        # The title-writing helper reports its turns under an id with no file at all.
        self.assertEqual(codex_state.whose_conversation("a-helper-with-no-file").whose, Whose.MISSING)

    def test_an_id_that_is_no_plain_id_names_no_conversation(self) -> None:
        self.rollout(meta())
        for odd in ("", "*", f"*{SESSION_ID[-4:]}", "../x", f"{SESSION_ID}/.."):
            with self.subTest(session_id=odd):
                self.assertEqual(codex_state.whose_conversation(odd).whose, Whose.MISSING)

    def test_a_vscode_session_is_a_window_s_too(self) -> None:
        # What a terminal session says on a Mac whose Codex runs through its background server (projects.md).
        vscode = self.rollout(person_meta(source="vscode"))
        reviewer = self.rollout(
            meta(REVIEWER_ID, {"subagent": {"other": "guardian"}}), session_id=REVIEWER_ID
        )
        self.assertEqual(codex_state.main_rollout([reviewer, vscode]), vscode)

    def test_it_finds_what_a_process_holds_from_lsof(self) -> None:
        path = self.rollout(meta())
        with self.lsof_says("p41", "fcwd", "n/work/api", "f12", f"n{path}", "p42", "n/tmp/other.jsonl"):
            self.assertEqual(codex_state.held_rollouts([41, 42]), {41: [path]})

    def test_a_record_has_the_fields_a_claude_s_has(self) -> None:
        path = self.rollout(meta(), event("task_started", STARTED), event("task_complete"))
        notify = '-c notify=["/bin/bosun","hook","codex-turn-end","--window","api","--conversation","api-2"]'
        with (
            mock.patch.object(codex_state, "open_files", return_value={41: codex_state.OpenFiles([path])}),
            mock.patch.object(codex_state, "command_line", return_value=f"codex {notify}"),
        ):
            record = codex_state.record(41)
        assert record is not None
        self.assertEqual(record["sessionId"], SESSION_ID)
        self.assertEqual(record["name"], "api-2")
        self.assertEqual(record["status"], "idle")
        self.assertEqual(record["statusUpdatedAt"], codex_state.epoch_ms(ENDED))
        self.assertEqual(record["version"], "0.166.0")  # the session file's: no program read
        self.assertEqual(record["cwd"], "/work/api")

    def test_a_record_s_version_is_the_program_s_the_process_runs(self) -> None:
        """2026-12-12: a conversation the Codex app's 0.172.0 started, resumed by 0.174.0, kept 0.172.0 on its
        first line, so every `bosun refresh` took the window for outdated and restarted it."""
        path = self.rollout(meta(), event("task_complete"))  # cli_version 0.166.0
        program = "/u/.codex/packages/standalone/releases/0.174.0-aarch64-apple-darwin/bin/codex"
        lines = ("p41", "ftxt", f"n{program}", "ftxt", "n/usr/lib/dyld", "f12", f"n{path}")
        with (
            mock.patch.object(codex_state, "command_line", return_value="codex"),
            self.lsof_says(*lines) as ran,
        ):
            record = codex_state.record(41)
            records = list(codex_state.running())
        assert record is not None
        self.assertEqual(record["version"], "0.174.0")
        self.assertEqual([entry["version"] for entry in records], ["0.174.0"])
        lsof = [call for call in ran.call_args_list if call.args[0][0] == "lsof"]
        self.assertEqual(len(lsof), 2)  # one a look, the program read from it too

    def test_lsof_says_the_session_files_and_the_program(self) -> None:
        path = self.rollout(meta())
        program = "/u/.codex/packages/standalone/releases/0.177.3-aarch64-apple-darwin/bin/codex"
        lines = (
            "p41",
            "fcwd",
            "n/work/api",
            "ftxt",
            f"n{program}",
            "ftxt",
            "n/usr/lib/dyld",
            "f12",
            f"n{path}",
        )
        with self.lsof_says(*lines, "p42", "ftxt", "n/bin/bash", "f3", "n/tmp/other.jsonl") as ran:
            found = codex_state.open_files([41, 42])
        self.assertEqual(found[41], codex_state.OpenFiles([path], Path(program)))
        self.assertEqual(found[42], codex_state.OpenFiles([], Path("/bin/bash")))
        self.assertEqual(ran.call_args.args[0], ["lsof", "-p", "41,42", "-Fpfn"])
        self.assertIs(ran.call_args.kwargs["stdin"], subprocess.DEVNULL)
        for failure in (FileNotFoundError("lsof"), subprocess.TimeoutExpired("lsof", 10)):
            with mock.patch("subprocess.run", side_effect=failure):
                self.assertEqual(codex_state.open_files([41]), {})

    def test_a_program_s_version_from_its_folder_whole(self) -> None:
        named = {
            "/u/.codex/packages/standalone/releases/0.173.0-aarch64-apple-darwin/bin/codex": "0.173.0",
            "/u/.codex/packages/standalone/releases/0.178.0-rc.1-arm64-apple-darwin/codex": "0.178.0-rc.1",
            "/u/.codex/packages/standalone/releases/0.180.0-x86_64-unknown-linux-musl/bin/codex": "0.180.0",
            "/opt/homebrew/Caskroom/codex/0.177.3/codex-aarch64-apple-darwin": "0.177.3",
            "/opt/homebrew/Caskroom/codex/0.178.0-alpha.2/codex-aarch64-apple-darwin": "0.178.0-alpha.2",
        }
        with mock.patch("subprocess.run", side_effect=AssertionError("not run")):
            for program, version in named.items():
                self.assertEqual(codex_state.program_version(Path(program)), version, program)

    def test_a_program_s_version_from_itself_in_codex_s_words_only(self) -> None:
        app = Path("/u/.codex/packages/app-server-daemon/releases/local-adb39dd8-aarch64-apple-darwin/bin")
        app = app / "codex"
        with self.lsof_says("codex-cli 0.165.0") as ran:
            self.assertEqual(codex_state.program_version(app), "0.165.0")
        self.assertEqual(ran.call_args.args[0], [str(app), "--version"])
        self.assertIs(ran.call_args.kwargs["stdin"], subprocess.DEVNULL)
        with self.lsof_says("GNU bash, version 3.2.57(1)-release (arm64-apple-darwin25)"):
            self.assertIsNone(codex_state.program_version(Path("/bin/bash")))  # a stand-in's interpreter
        failed = subprocess.CompletedProcess([], 1, "", "killed")
        for outcome in (mock.patch("subprocess.run", return_value=failed),
                        mock.patch("subprocess.run", side_effect=OSError("gone"))):  # fmt: skip
            with outcome:
                self.assertIsNone(codex_state.program_version(app))

    def test_the_session_file_s_version_only_when_the_program_cannot_be_read(self) -> None:
        self.assertEqual(codex_state.running_version(None, {"cli_version": "0.172.0"}), "0.172.0")
        with mock.patch.object(codex_state, "program_version", return_value=None):
            self.assertEqual(
                codex_state.running_version(Path("/u/bin/codex"), {"cli_version": "0.172.0"}), "0.172.0"
            )

    def test_no_session_file_means_no_record(self) -> None:
        with mock.patch.object(codex_state, "open_files", return_value={41: codex_state.OpenFiles()}):
            self.assertIsNone(codex_state.record(41))
        self.assertIsNone(codex_state.record("not-a-pid"))

    def test_registered_is_the_first_process_with_a_session(self) -> None:
        path = self.rollout(meta())
        with mock.patch.object(codex_state, "held_rollouts", return_value={42: [path]}):
            self.assertEqual(codex_state.registered(["41", "42", "43"]), "42")
        with mock.patch.object(codex_state, "held_rollouts", return_value={}):
            self.assertIsNone(codex_state.registered(["41"]))

    def test_how_it_was_launched(self) -> None:
        notify = 'notify=["/bin/bosun","hook","codex-turn-end","--window","api"]'
        line = f"""codex --no-daemon -c {notify} --model gpt-test -c model_reasoning_effort="high" resume x"""
        with mock.patch.object(codex_state, "command_line", return_value=line):
            self.assertEqual(
                codex_state.launch_settings("1"), agent_files.LaunchSettings("gpt-test", "high", True)
            )
        with mock.patch.object(codex_state, "command_line", return_value="codex"):
            self.assertEqual(codex_state.launch_settings("1"), agent_files.LaunchSettings(None, None, False))

    def test_a_turn_report_counts_what_it_has_not_seen_and_ignores_helpers(self) -> None:
        self.rollout(meta())
        payload = {"thread-id": SESSION_ID, "cwd": "/work/api", "input-messages": ["one", "two"]}
        report = codex_state.turn_report("api-2", payload)
        self.assertEqual(report, agent_files.TurnReport(SESSION_ID, "/work/api", 2, ("two",)))
        turn = codex_state.PROFILE.turn_end
        assert turn is not None
        turn.remember("api-2", SESSION_ID, "/work/api", 2, "")
        self.assertEqual(
            codex_state.turn_report("api-2", {**payload, "input-messages": ["one", "two", "3"]}),
            agent_files.TurnReport(SESSION_ID, "/work/api", 3, ("3",)),
        )
        ignored = codex_state.turn_report("api-2", {"thread-id": "a-helper"})
        self.assertEqual(ignored, "ignored: a-helper is one of Codex's helpers, not api-2")
        self.assertEqual(
            codex_state.turn_report("api-2", {}), "ignored: no id is one of Codex's helpers, not api-2"
        )

    def test_only_codex_reports_turns_of_the_agents_bosun_knows(self) -> None:
        self.assertIsNotNone(codex_state.PROFILE.turn_end)
        self.assertIsNone(claude_state.PROFILE.turn_end)

    def test_a_launch_by_the_generic_turn_end_name_is_bosun_s_too(self) -> None:
        notify = (
            'notify=["/bin/bosun","hook","turn-end","--harness","codex",'
            '"--window","api","--conversation","api-2"]'
        )
        line = f"codex --no-daemon -c {notify} resume x"
        with mock.patch.object(codex_state, "command_line", return_value=line):
            self.assertTrue(codex_state.launch_settings("1").by_bosun)
            self.assertEqual(codex_state.NAME_ARGUMENT.search(line).group(1), "api-2")  # type: ignore[union-attr]

    def test_how_large_the_conversation_is(self) -> None:
        path = self.rollout(meta(), event("token_count", info={"last_token_usage": {"total_tokens": 12651}}))
        with mock.patch.object(codex_state, "record", return_value={"transcript": str(path)}):
            self.assertEqual(codex_state.conversation_size("41"), 12651)

    def test_trust_round_trip_leaves_the_rest_of_the_file_alone(self) -> None:
        original = (
            '[tui]\nscreen_reader_detection_done = true\n\n[projects."/other"]\ntrust_level = "trusted"\n'
        )
        self.config.write_text(original)
        os.chmod(self.config, 0o640)
        folder = self.root / "repo"
        folder.mkdir()
        self.assertFalse(codex_state.trusted(str(folder)))
        codex_state.set_trust(str(folder), True)
        self.assertTrue(codex_state.trusted(str(folder)))
        self.assertTrue(codex_state.trusted("/other"))
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o640)
        codex_state.set_trust(str(folder), True)
        self.assertEqual(self.config.read_text().count(str(folder)), 1)
        codex_state.set_trust(str(folder), False)
        self.assertFalse(codex_state.trusted(str(folder)))
        self.assertEqual(self.config.read_text().strip(), original.strip())

    def test_trust_starts_a_config_that_does_not_exist(self) -> None:
        folder = self.root / "repo"
        folder.mkdir()
        codex_state.set_trust(str(folder), True)
        self.assertTrue(codex_state.trusted(str(folder)))

    def test_a_config_it_cannot_read_trusts_nothing(self) -> None:
        self.config.write_text("this is = not [toml")
        self.assertFalse(codex_state.trusted("/other"))

    def test_a_name_resolves_to_its_session_in_that_folder_only(self) -> None:
        self.rollout(meta())
        folder = self.root / "repo"
        folder.mkdir()
        codex_state.remember("api", SESSION_ID, str(folder), 1)
        self.assertEqual(codex_state.resolve(str(folder), "api"), SESSION_ID)
        self.assertIsNone(codex_state.resolve(str(self.root), "api"))
        self.assertIsNone(codex_state.resolve(str(folder), "other"))

    def test_without_ids_only_what_a_report_lists_past_the_last_one_is_new(self) -> None:
        folder = str(self.root)
        new = codex_state.new_prompts
        self.assertEqual(new("api", "t", ["one"]), (["one"], ""))
        codex_state.remember("api", "t", folder, 1)
        self.assertEqual(new("api", "t", ["one", "two"]), (["two"], ""))
        self.assertEqual(new("api", "t", ["one", "two", "three"]), (["two", "three"], ""))

    def test_the_same_words_twice_are_two_prompts(self) -> None:
        codex_state.remember("api", "t", str(self.root), 1)
        self.assertEqual(codex_state.new_prompts("api", "t", ["yes", "yes"]), (["yes"], ""))

    def test_without_a_count_only_the_last_prompt_can_be_new(self) -> None:
        prompts = ["one", "two", "three"]
        self.assertEqual(codex_state.new_prompts("api", "t", prompts), (["three"], ""))
        codex_state.remember("api", "another-session", str(self.root), 2)
        self.assertEqual(codex_state.new_prompts("api", "t", prompts), (["three"], ""))
        self.assertEqual(codex_state.new_prompts("api", "t", []), ([], ""))

    def test_a_name_whose_session_file_has_gone_is_not_resolved(self) -> None:
        folder = self.root / "repo"
        folder.mkdir()
        codex_state.remember("api", SESSION_ID, str(folder), 1)
        self.assertIsNone(codex_state.resolve(str(folder), "api"))

    def test_history_counts_terminal_turns_and_never_what_was_said(self) -> None:
        since = datetime(2026, 10, 1, tzinfo=UTC)
        self.rollout(
            meta(), event("task_started", STARTED), event("task_complete"), event("task_started", STARTED)
        )
        guardian = {"subagent": {"other": "guardian"}}
        self.rollout(meta(REVIEWER_ID, guardian), event("task_started", STARTED), session_id=REVIEWER_ID)
        uses = list(codex_state.prompt_history(since))
        self.assertEqual([cwd for cwd, _ in uses], ["/work/api", "/work/api"])

    def test_history_counts_a_vscode_session_and_never_exec_s(self) -> None:
        since = datetime(2026, 10, 1, tzinfo=UTC)
        self.rollout(person_meta(source="vscode", cwd="/work/api"), event("task_started", STARTED))
        self.rollout(first_line("exec-0.174.0"), event("task_started", STARTED), session_id=REVIEWER_ID)
        self.assertEqual([cwd for cwd, _ in codex_state.prompt_history(since)], ["/work/api"])

    def test_a_subagent_s_turn_report_is_ignored_and_says_what_it_is(self) -> None:
        # 0.174: a subagent's turn reports under its own id, with no input-messages
        self.rollout(first_line("subagent-0.174.0"), session_id=REVIEWER_ID)
        self.assertEqual(
            codex_state.turn_report("api-2", {"thread-id": REVIEWER_ID, "cwd": "/work/api"}),
            f"ignored: {REVIEWER_ID} is one of Codex's helpers (a subagent's), not api-2",
        )

    def test_history_leaves_out_what_came_before(self) -> None:
        self.rollout(meta(), event("task_started", "2026-01-01T00:00:00.000Z"))
        self.assertEqual(list(codex_state.prompt_history(datetime(2026, 10, 1, tzinfo=UTC))), [])

    def test_login_is_what_codex_says(self) -> None:
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0)):
            self.assertTrue(codex_state.logged_in())
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1)):
            self.assertFalse(codex_state.logged_in())
        with mock.patch.dict(os.environ, {"BOSUN_CODEX_BIN": str(self.root / "no-such-codex")}):
            self.assertFalse(codex_state.logged_in())
            self.assertFalse(codex_state.ready())

    def test_the_command_line(self) -> None:
        self.assertEqual(codex_state.main(["no-such-command"]), agent_files.USAGE)
        self.assertEqual(codex_state.main(["trusted", str(self.root)]), agent_files.NOT_FOUND)
        self.assertEqual(codex_state.main(["set-trust", str(self.root), "true"]), 0)
        self.assertEqual(codex_state.main(["trusted", str(self.root)]), 0)


def first_line(name: str) -> dict[str, Any]:
    """A first line A0 recorded (tests/fixtures/codex/first-lines/<name>.json), parsed."""
    entry = json.loads((FIRST_LINES / f"{name}.json").read_text())
    assert isinstance(entry, dict)
    return entry


def person_meta(**fields: object) -> dict[str, Any]:
    """The recorded first line of a new terminal session on 0.174, with <fields> changed in its payload: a
    shape A0 did not record, made from one it did. None removes a field."""
    entry = first_line("terminal-0.174.0")
    payload = {**entry["payload"], **fields}
    return {**entry, "payload": {key: value for key, value in payload.items() if value is not None}}


class PersonsConversationTest(unittest.TestCase):
    """The one rule for whose a Codex session is, over the first lines A0 recorded on Codex 0.174.0 (and one
    0.166.0 wrote) and the shapes it did not record, made from them."""

    def persons(self, entry: dict[str, Any]) -> bool:
        return codex_state.persons_conversation(entry["payload"])

    def test_a_person_s_sessions_as_recorded(self) -> None:
        # a new terminal session, a fork of one, one started with the server running, one 0.166.0 wrote
        for name in ("terminal-0.174.0", "fork-0.174.0", "server-0.174.0", "terminal-0.166.0"):
            with self.subTest(first_line=name):
                self.assertTrue(self.persons(first_line(name)))

    def test_codex_s_own_sessions_as_recorded(self) -> None:
        # `codex exec`'s says thread_source "user" too, so that field alone does not tell a person's
        for name in ("exec-0.174.0", "reviewer-0.174.0", "subagent-0.174.0"):
            with self.subTest(first_line=name):
                self.assertFalse(self.persons(first_line(name)))

    def test_a_vscode_session_with_a_user_thread_is_a_person_s(self) -> None:
        self.assertTrue(self.persons(person_meta(source="vscode")))
        self.assertFalse(self.persons(person_meta(source="vscode", thread_source=None)))

    def test_an_older_file_with_no_thread_source_goes_by_its_source(self) -> None:
        self.assertTrue(self.persons(person_meta(thread_source=None)))
        self.assertFalse(self.persons(person_meta(source="exec", thread_source=None)))

    def test_a_file_with_neither_field_is_no_one_s(self) -> None:
        self.assertFalse(self.persons(person_meta(source=None, thread_source=None)))
        self.assertFalse(codex_state.persons_conversation({}))

    def test_a_subagent_s_thread_is_no_person_s_whatever_its_source(self) -> None:
        for thread in ("subagent", "guardian_review", ""):
            with self.subTest(thread_source=thread):
                self.assertFalse(self.persons(person_meta(thread_source=thread)))

    def test_what_a_helper_s_session_is_in_words(self) -> None:
        for name, words in (
            ("exec-0.174.0", "codex exec"),
            ("reviewer-0.174.0", "automatic reviewer"),
            ("subagent-0.174.0", "subagent"),
        ):
            with self.subTest(first_line=name):
                self.assertIn(words, codex_state.helper_kind(first_line(name)["payload"]))


class AgentStateTest(unittest.TestCase):
    def test_a_record_says_which_agent_it_is(self) -> None:
        with (
            mock.patch.object(claude_state, "record", return_value={"status": "idle"}),
            mock.patch.object(codex_state, "record") as codex,
        ):
            self.assertEqual(agent_state.record(1), {"status": "idle", "harness": "claude"})
        codex.assert_not_called()
        with (
            mock.patch.object(claude_state, "record", return_value=None),
            mock.patch.object(codex_state, "record", return_value={"status": "busy"}),
        ):
            self.assertEqual(agent_state.record(1), {"status": "busy", "harness": "codex"})

    def test_no_agent_means_no_record(self) -> None:
        with (
            mock.patch.object(claude_state, "record", return_value=None),
            mock.patch.object(codex_state, "record", return_value=None),
        ):
            self.assertIsNone(agent_state.record(1))
            self.assertIsNone(agent_state.conversation_size("1"))

    def test_field_and_describe_go_by_the_process(self) -> None:
        codex = {"status": "busy"}
        with (
            mock.patch.object(claude_state, "record", return_value=None),
            mock.patch.object(claude_state, "describe", return_value=None),
            mock.patch.object(codex_state, "record", return_value=codex),
            mock.patch("builtins.print") as printed,
        ):
            self.assertEqual(agent_state.main(["field", "1", "status"]), 0)
            printed.assert_called_with("busy")
            self.assertEqual(agent_state.main(["field", "1", "harness"]), 0)
            printed.assert_called_with("codex")
            self.assertEqual(agent_state.main(["describe", "1"]), 0)
            printed.assert_called_with(json.dumps({"status": "busy", "harness": "codex"}))

    def test_the_size_of_a_conversation_is_asked_of_its_own_agent(self) -> None:
        with (
            mock.patch.object(claude_state, "record", return_value=None),
            mock.patch.object(codex_state, "record", return_value={"status": "idle"}),
            mock.patch.object(codex_state, "conversation_size", return_value=7),
        ):
            self.assertEqual(agent_state.conversation_size("1"), 7)

    def test_how_a_process_was_launched_is_asked_of_its_own_agent(self) -> None:
        settings = agent_files.LaunchSettings("gpt-test", None, True)
        with (
            mock.patch.object(claude_state, "record", return_value=None),
            mock.patch.object(codex_state, "record", return_value={"status": "idle"}),
            mock.patch.object(codex_state, "launch_settings", return_value=settings),
            mock.patch("builtins.print") as printed,
        ):
            self.assertEqual(agent_state.main(["launch", "1"]), 0)
            printed.assert_called_with("gpt-test\t-\tyes")
        with (
            mock.patch.object(claude_state, "record", return_value=None),
            mock.patch.object(codex_state, "record", return_value=None),
        ):
            self.assertEqual(agent_state.main(["launch", "1"]), agent_files.NOT_FOUND)

    def test_claude_code_s_launch_is_read_from_its_own_flags(self) -> None:
        settings_json = '{"effortLevel":"high"}'
        line = f"claude --permission-mode auto --model opus --settings {settings_json} --remote-control api"
        with mock.patch.object(claude_state, "command_line", return_value=line):
            self.assertEqual(
                claude_state.launch_settings("1"), agent_files.LaunchSettings("opus", "high", True)
            )
        with mock.patch.object(claude_state, "command_line", return_value="claude"):
            self.assertEqual(claude_state.launch_settings("1"), agent_files.LaunchSettings(None, None, False))

    def test_registered_asks_each_agent(self) -> None:
        with (
            mock.patch.object(claude_state, "registered", return_value=None),
            mock.patch.object(codex_state, "registered", return_value="42"),
            mock.patch("builtins.print") as printed,
        ):
            self.assertEqual(agent_state.main(["registered", "41", "42"]), 0)
            printed.assert_called_with("42")

    def test_what_is_per_agent_goes_to_the_agent_named(self) -> None:
        for name, module in (("claude", claude_state), ("codex", codex_state)):
            with self.subTest(agent=name), mock.patch.object(module, "trusted", return_value=True) as trusted:
                self.assertEqual(agent_state.main(["trusted", name, "/repo"]), 0)
                trusted.assert_called_with("/repo")

    def test_an_unknown_agent_is_a_usage_error(self) -> None:
        self.assertEqual(agent_state.main(["trusted", "nosuch", "/repo"]), agent_files.USAGE)

    def test_set_trust_only_takes_true_or_false(self) -> None:
        self.assertEqual(agent_state.main(["set-trust", "codex", "/repo", "maybe"]), agent_files.USAGE)

    def test_every_agent_in_the_table_is_named_for_its_key(self) -> None:
        for name, agent in agent_state.AGENTS.items():
            self.assertEqual(agent.HARNESS, name)

    def test_every_agent_has_what_the_protocol_asks(self) -> None:
        wanted = [name for name in vars(agent_state.Agent) if not name.startswith("_")]
        self.assertIn("keep", wanted)
        self.assertIn("adopt", wanted)
        for harness, agent in agent_state.AGENTS.items():
            for name in wanted:
                with self.subTest(agent=harness, function=name):
                    self.assertTrue(callable(getattr(agent, name, None)))

    def test_every_agent_says_whose_a_conversation_is(self) -> None:
        for harness, agent in agent_state.AGENTS.items():
            with self.subTest(agent=harness):
                answer = agent.whose_conversation("no-such-conversation")
                self.assertIsInstance(answer, agent_files.Conversation)
                self.assertEqual(answer.whose, Whose.MISSING)

    def test_whose_asks_the_agent_named(self) -> None:
        cases = (
            (agent_files.Conversation(Whose.PERSON), 0, "person"),
            (
                agent_files.Conversation(Whose.HELPER, "the automatic reviewer's"),
                1,
                "helper\tthe automatic reviewer's",
            ),
            (agent_files.Conversation(Whose.UNSUPPORTED, "cannot tell"), 1, "unsupported\tcannot tell"),
            (agent_files.Conversation(Whose.MISSING), agent_files.NOT_FOUND, "missing"),
        )
        for answer, code, printed in cases:
            with (
                self.subTest(whose=answer.whose),
                mock.patch.object(codex_state, "whose_conversation", return_value=answer) as asked,
                mock.patch("builtins.print") as shown,
            ):
                self.assertEqual(agent_state.main(["whose", "codex", "s1"]), code)
                asked.assert_called_with("s1")
                shown.assert_called_with(printed)

    def test_codex_and_agy_keep_and_adopt_nothing(self) -> None:
        for agent in (codex_state, agy_state):
            self.assertFalse(agent.keep("api", "/repo", "api", SESSION_ID))
            self.assertIsNone(agent.adopt("api", "/repo", "api"))
            self.assertFalse(agent.keep("api", "/repo", "api", SESSION_ID, True))
            self.assertIsNone(agent.adopt("api", "/repo", "api", True))

    def test_would_keep_and_would_adopt_ask_without_writing(self) -> None:
        with mock.patch.object(claude_state, "keep", return_value=True) as keep:
            self.assertEqual(agent_state.main(["would-keep", "claude", "api", "/repo", "api", "s1"]), 0)
            keep.assert_called_with("api", "/repo", "api", "s1", True)
        with (
            mock.patch.object(claude_state, "adopt", return_value="s1") as adopt,
            mock.patch("builtins.print"),
        ):
            self.assertEqual(agent_state.main(["would-adopt", "claude", "api", "/repo", "api"]), 0)
            adopt.assert_called_with("api", "/repo", "api", True)

    def test_keep_and_adopt_go_to_the_agent_named(self) -> None:
        with mock.patch.object(claude_state, "keep", return_value=True) as keep:
            self.assertEqual(agent_state.main(["keep", "claude", "api", "/repo", "api", "s1"]), 0)
            keep.assert_called_with("api", "/repo", "api", "s1", False)
        with mock.patch.object(claude_state, "keep", return_value=False):
            self.assertEqual(
                agent_state.main(["keep", "claude", "api", "/repo", "api", "s1"]), agent_files.NOT_FOUND
            )
        with (
            mock.patch.object(claude_state, "adopt", return_value="s1") as adopt,
            mock.patch("builtins.print") as printed,
        ):
            self.assertEqual(agent_state.main(["adopt", "claude", "api", "/repo", "api"]), 0)
            adopt.assert_called_with("api", "/repo", "api", False)
            printed.assert_called_with("s1")
        with mock.patch.object(claude_state, "adopt", return_value=None):
            self.assertEqual(
                agent_state.main(["adopt", "claude", "api", "/repo", "api"]), agent_files.NOT_FOUND
            )


class McpNamesTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def fake_codex(self, body: str) -> str:
        path = self.root / f"fake-codex-{len(list(self.root.iterdir()))}"
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)
        return str(path)

    def listing(self, value: object, *, every_switch: bool = False) -> str:
        """A `codex` whose `mcp list --json` prints <value>; with <every_switch>, `--disable plugins` too."""
        listing = self.root / f"listing-{len(list(self.root.iterdir()))}.json"
        listing.write_text(json.dumps(value))
        asked = (
            '"$*" = "mcp list --json" ] || [ "$*" = "--disable plugins mcp list --json"'
            if every_switch
            else '"$*" = "mcp list --json"'
        )
        return self.fake_codex(f'[ {asked} ] || exit 9\ncat "{listing}"')

    def test_mcp_names_only(self) -> None:
        servers = [
            {
                "name": "acme-docs",
                "enabled": True,
                "transport": {"type": "streamable_http", "url": "https://d"},
            },
            {"name": "acme.mail", "transport": {"type": "stdio", "command": "m", "env": {"ACME_TOKEN": "x"}}},
        ]
        self.assertEqual(codex_state.mcp_server_names(self.listing(servers)), ["acme-docs", "acme.mail"])
        self.assertEqual(codex_state.mcp_server_names(self.listing([])), [])

    def test_mcp_servers_says_which_codex_reaches_by_a_url(self) -> None:
        # By the transport's type alone: the listing's command, URL and environment are never kept.
        listed = [
            {
                "name": "acme-docs",
                "transport": {"type": "streamable_http", "url": "https://d/?key=acme-secret"},
            },
            {"name": "acme.mail", "transport": {"type": "stdio", "command": "m", "env": {"ACME_TOKEN": "x"}}},
            {"name": "acme-old"},  # no transport: taken for a command's, as a launch then refuses a mistake
        ]
        found = codex_state.mcp_servers(self.listing(listed, every_switch=True))
        self.assertEqual(
            found, codex_state.McpServers(("acme-docs", "acme.mail", "acme-old"), (), ("acme-docs",))
        )
        self.assertNotIn("acme-secret", repr(found))

    def test_mcp_names_each_once(self) -> None:
        listing = [{"name": "acme-docs"}, {"name": "acme.mail"}, {"name": "acme-docs"}]
        self.assertEqual(codex_state.mcp_server_names(self.listing(listing)), ["acme-docs", "acme.mail"])

    def test_mcp_servers_a_plugins_are_those_only_with_plugins_on(self) -> None:
        every = self.root / "every.json"
        configured = self.root / "configured.json"
        every.write_text(
            json.dumps([{"name": n} for n in ("acme-docs", "acme-kit", "acme.mail", "acme-kit")])
        )
        configured.write_text(json.dumps([{"name": n} for n in ("acme-docs", "acme.mail")]))
        codex = self.fake_codex(
            f'case "$*" in\n  "mcp list --json") cat "{every}" ;;\n'
            f'  "--disable plugins mcp list --json") cat "{configured}" ;;\n  *) exit 9 ;;\nesac'
        )
        self.assertEqual(
            codex_state.mcp_servers(codex),
            codex_state.McpServers(("acme-docs", "acme.mail"), ("acme-kit",)),
        )
        self.assertEqual(codex_state.mcp_server_names(codex, plugins=False), ["acme-docs", "acme.mail"])

    def test_mcp_list_failure_raises(self) -> None:
        """Whatever fails, the reason never holds what the listing printed: a stdio server's entry holds
        its environment, secrets included."""
        server_env = {"ACME_TOKEN": "acme-env-value"}
        for codex in (
            self.fake_codex("exit 1"),
            self.fake_codex("exec sleep 20"),
            self.fake_codex("echo 'ACME_TOKEN=acme-env-value is not json'"),
            self.listing({"name": "acme-docs", "env": server_env}),
            self.listing([{"name": "acme-docs", "env": server_env}, {"transport": {"env": server_env}}]),
            self.listing([{"name": "", "env": server_env}]),
            str(self.root / "no-codex"),
        ):
            with self.subTest(codex=codex), self.assertRaises(codex_state.CodexListError) as raised:
                codex_state.mcp_server_names(codex, timeout=0.5)
            self.assertNotIn("acme-env-value", str(raised.exception))

    def test_mcp_names_keep_no_environment(self) -> None:
        listed = [
            {"name": "acme.mail", "transport": {"type": "stdio", "env": {"ACME_TOKEN": "acme-env-value"}}}
        ]
        self.assertEqual(codex_state.mcp_server_names(self.listing(listed)), ["acme.mail"])


class AdoptTest(CodexFiles):
    """What `bosun adopt` asks of Codex (lib/adopt.py, through the agent table)."""

    def setUp(self) -> None:
        super().setUp()
        home = mock.patch.object(codex_state, "CODEX_HOME", self.root)
        home.start()
        self.addCleanup(home.stop)
        self.work = self.root / "work" / "api"
        self.work.mkdir(parents=True)

    def test_a_person_s_conversation_is_found_with_its_folder_file_and_holders(self) -> None:
        source = {"source": "vscode", "thread_source": "user"}
        path = self.rollout(
            {**meta(cwd=str(self.work)), "payload": {**meta(cwd=str(self.work))["payload"], **source}}
        )
        with self.lsof_says("4242", "4242", "77"):
            found = codex_state.find_conversation(SESSION_ID)
        self.assertEqual(found.conversation.whose, Whose.PERSON)
        self.assertEqual((found.folder, found.file, found.holders), (str(self.work), str(path), (77, 4242)))
        self.assertEqual((found.problem, found.notes), ("", ()))
        self.assertIn("/quit", found.close)

    def test_what_it_says_beside_a_writer_lock_and_a_fork(self) -> None:
        payload = {**meta(cwd=str(self.work))["payload"], "forked_from_id": REVIEWER_ID}
        self.rollout({"type": "session_meta", "payload": payload})
        (self.root / codex_state.WRITER_LOCKS).mkdir()
        (self.root / codex_state.WRITER_LOCKS / f"{SESSION_ID}.lock").write_text("")
        with self.lsof_says():
            found = codex_state.find_conversation(SESSION_ID)
        self.assertEqual(found.holders, ())
        self.assertEqual(len(found.notes), 2)
        self.assertIn(REVIEWER_ID, found.notes[1])

    def test_a_helper_s_or_a_missing_one(self) -> None:
        self.rollout(meta(source={"subagent": {"other": "guardian"}}))
        with self.lsof_says():
            self.assertEqual(codex_state.find_conversation(SESSION_ID).conversation.whose, Whose.HELPER)
        self.assertEqual(codex_state.find_conversation(REVIEWER_ID).conversation.whose, Whose.MISSING)
        self.assertEqual(codex_state.find_conversation("../etc").conversation.whose, Whose.MISSING)

    def test_holders_not_known_when_lsof_cannot_run(self) -> None:
        self.rollout(meta(cwd=str(self.work)))
        with mock.patch("subprocess.run", side_effect=FileNotFoundError("lsof")):
            self.assertIsNone(codex_state.find_conversation(SESSION_ID).holders)

    def test_a_large_file_is_read_only_at_its_first_line(self) -> None:
        """A conversation's file grows to hundreds of MB: finding it reads its first line and never the rest
        (a sparse file of 300 MB here, its last line no JSON at all)."""
        path = self.rollout(meta(cwd=str(self.work)))
        with path.open("r+b") as file:
            file.seek(300 << 20)
            file.write(b"not json, and never read\n")
        read: list[int] = []

        class Counting(io.FileIO):
            def readinto(self, buffer: Any) -> int | None:
                got = super().readinto(buffer)
                read.append(got or 0)
                return got

        real_open = Path.open

        def counting_open(self_path: Path, *args: Any, **kwargs: Any) -> Any:
            if self_path != path:
                return real_open(self_path, *args, **kwargs)
            return io.TextIOWrapper(io.BufferedReader(Counting(str(path))), errors=kwargs.get("errors"))

        with self.lsof_says(), mock.patch.object(Path, "open", counting_open):
            found = codex_state.find_conversation(SESSION_ID)
        self.assertEqual(found.conversation.whose, Whose.PERSON)
        self.assertGreater(sum(read), 0)
        self.assertLess(sum(read), 1 << 20)  # what it read of the file: its first line, and a buffer's worth

    def test_a_first_line_past_the_limit_is_no_session_meta(self) -> None:
        payload = {
            **meta(cwd=str(self.work))["payload"],
            "base_instructions": "x" * (codex_state.META_LIMIT_BYTES + 1),
        }
        self.rollout({"type": "session_meta", "payload": payload})
        with self.lsof_says():
            self.assertEqual(codex_state.find_conversation(SESSION_ID).conversation.whose, Whose.HELPER)

    def test_claim_records_it_with_no_prompts_and_unclaim_takes_only_that_one_back(self) -> None:
        codex_state.remember("acme-web-old", "some-other", str(self.work), 3)
        codex_state.claim("acme-api", "acme-api", SESSION_ID, str(self.work))
        names = codex_state.known_names()
        self.assertEqual(names["acme-api"], {"id": SESSION_ID, "cwd": str(self.work)})
        self.assertEqual(codex_state.on_record("acme-api"), agent_files.Recorded(SESSION_ID, str(self.work)))
        self.rollout(meta(cwd=str(self.work)))
        self.assertEqual(codex_state.resolve(str(self.work), "acme-api"), SESSION_ID)
        self.assertEqual(
            codex_state.new_prompts("acme-api", SESSION_ID, ["old", "older", "ready?"]), (["ready?"], "")
        )
        self.assertFalse(codex_state.unclaim("acme-api", REVIEWER_ID))
        self.assertTrue(codex_state.unclaim("acme-api", SESSION_ID))
        self.assertIsNone(codex_state.on_record("acme-api"))
        self.assertIn("acme-web-old", codex_state.known_names())

    def test_names_of_and_restore_put_back_the_entry_with_its_prompts(self) -> None:
        codex_state.remember("acme-api", "replaced", str(self.work), 7)
        entry = dict(codex_state.known_names()["acme-api"])
        recorded = codex_state.on_record("acme-api")
        self.assertEqual(dict(recorded.entry) if recorded else None, entry)
        codex_state.claim("acme-api", "acme-api", SESSION_ID, str(self.work))
        self.assertEqual(codex_state.names_of(SESSION_ID), ("acme-api",))
        self.assertEqual(codex_state.names_of("replaced"), ())
        codex_state.unclaim("acme-api", SESSION_ID)
        codex_state.restore("acme-api", entry)
        self.assertEqual(codex_state.known_names()["acme-api"], entry)

    def hold_the_table(self) -> Any:
        """The table's lock, taken as another writer would."""
        self.state.mkdir(parents=True, exist_ok=True)
        holder = (self.state / codex_state.NAMES_LOCK).open("a")
        self.addCleanup(holder.close)
        fcntl.flock(holder, fcntl.LOCK_EX)
        return holder

    def test_every_writer_reads_the_table_under_its_lock_so_none_loses_another_s_entry(self) -> None:
        writers = {
            "claim": lambda: codex_state.claim("acme-api", "acme-api", SESSION_ID, str(self.work)),
            "remember": lambda: codex_state.remember("acme-api", SESSION_ID, str(self.work), 2),
            "unclaim": lambda: codex_state.unclaim("acme-api", SESSION_ID),
        }
        for which, write in writers.items():
            with self.subTest(which=which):
                codex_state.claim("acme-api", "acme-api", SESSION_ID, str(self.work))
                holder = self.hold_the_table()
                waiting = threading.Event()
                take = codex_state.take_lock

                def noted(fd: int, wait: float, take: Any = take, waiting: threading.Event = waiting) -> bool:
                    waiting.set()
                    return bool(take(fd, wait))

                with mock.patch.object(codex_state, "take_lock", noted):
                    writer = threading.Thread(target=write)
                    writer.start()
                    self.assertTrue(waiting.wait(10))
                    # another window's turn end writes its entry while this writer waits for the lock
                    names = codex_state.known_names() | {
                        "acme-web": {"id": "other", "cwd": "/w", "prompts": 1}
                    }
                    codex_state.names_path().write_text(json.dumps(names))
                    fcntl.flock(holder, fcntl.LOCK_UN)
                    writer.join(10)
                self.assertIn("acme-web", codex_state.known_names())

    def test_a_claim_refuses_when_the_lock_stays_taken(self) -> None:
        self.hold_the_table()
        with mock.patch.object(codex_state, "LOCK_WAIT_SECONDS", 0), self.assertRaises(TimeoutError):
            codex_state.claim("acme-api", "acme-api", SESSION_ID, str(self.work))
        self.assertNotIn("acme-api", codex_state.known_names())

    def test_a_turn_s_end_never_fails_on_the_lock_it_writes_as_before_and_says_so(self) -> None:
        self.hold_the_table()
        err = io.StringIO()
        with (
            mock.patch.object(codex_state, "TURN_END_LOCK_WAIT_SECONDS", 0),
            contextlib.redirect_stderr(err),
        ):
            codex_state.remember("acme-api", SESSION_ID, str(self.work), 2)
        self.assertEqual(codex_state.known_names()["acme-api"]["prompts"], 2)
        self.assertIn("codex-sessions.lock", err.getvalue())


class TestCodeModeHost(unittest.TestCase):
    """What bosun doctor says of the code-mode host beside the codex the windows run (install_finding)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bin = Path(os.path.realpath(self.tmp.name)) / "Caskroom" / "codex" / "0.174.0" / "bin"
        self.bin.mkdir(parents=True)
        self.codex = self.bin / "codex"
        self.codex.write_text("")
        self.codex.chmod(0o755)
        self.link = Path(self.tmp.name) / "codex"  # as Homebrew's bin links to the cask's
        self.link.symlink_to(self.codex)
        self.host = self.bin / codex_state.CODE_MODE_HOST

    def finding(
        self, mark: str | None, commands: str = "", notarized: bool = False, clears: str = "1"
    ) -> tuple[str, str] | None:
        def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            self.assertIs(kwargs.get("stdin"), subprocess.DEVNULL)
            if argv[0] == "xattr":
                self.assertEqual(argv[1:], ["-p", "com.apple.quarantine", str(self.host)])
                return subprocess.CompletedProcess(argv, 0 if mark else 1, mark or "", "")
            if argv[:2] == ["codesign", "-dv"]:
                self.assertEqual(argv[-1], str(self.codex))  # the team is codex's own
                return subprocess.CompletedProcess(argv, 0, "", "TeamIdentifier=TEAM000000\n")
            if argv[:2] == ["codesign", "--verify"]:
                self.assertEqual(argv[-1], str(self.host))
                return subprocess.CompletedProcess(argv, 0 if notarized else 3, "", "")
            self.assertEqual(argv[0], "ps")
            return subprocess.CompletedProcess(argv, 0, commands, "")

        with (
            mock.patch("subprocess.run", side_effect=run) as ran,
            mock.patch.dict(os.environ, {"BOSUN_CLEAR_DOWNLOAD_MARKS": clears}),
        ):
            found = codex_state.install_finding(str(self.link))
        self.ran = [call.args[0][0] for call in ran.call_args_list]
        return found

    def test_no_host_beside_it_says_nothing(self) -> None:
        self.assertIsNone(self.finding(None))

    def test_a_codex_not_installed_says_nothing(self) -> None:
        self.assertIsNone(codex_state.install_finding(str(Path(self.tmp.name) / "missing")))

    def test_no_download_mark_is_fine(self) -> None:
        # Codex's own installer leaves only com.apple.provenance, which holds nothing (a host ran for days so)
        self.host.write_text("")
        level, line = self.finding(None) or ("", "")
        self.assertEqual(level, "ok")
        self.assertIn("no download mark", line)
        self.assertIn(str(self.host), line)

    def test_a_marked_host_that_runs_was_let_through(self) -> None:
        self.host.write_text("")
        commands = f"   0:01.20 /usr/bin/tmux -L bosun\n   0:00.06 {self.host} --listen grpc+stdio://\n"
        level, line = self.finding("0181;6b15a9d2;Homebrew Cask;369ED02E", commands) or ("", "")
        self.assertEqual(level, "ok")
        self.assertIn("runs", line)

    def test_a_marked_host_not_seen_running_warns_with_what_to_do(self) -> None:
        self.host.write_text("")
        # a command that only names the host's path inside it is not the host running
        commands = (
            f"   0:00.01 zsh -c timeout 60 '{self.host}' --help\n   0:00.02 {self.host}-old --listen x\n"
            # held by macOS before its first instruction: no CPU time yet
            f"   0:00.00 {self.host} --listen grpc+stdio://\n"
        )
        level, line = self.finding("0181;6b15a9d2;Homebrew Cask;369ED02E", commands) or ("", "")
        self.assertEqual(level, "warn")
        self.assertIn("did not confirm that Apple notarized it", line)
        self.assertIn("code-mode host timed out", line)
        self.assertIn('codex "run: echo ok"', line)
        self.assertIn(f"xattr -d com.apple.quarantine {self.host}", line)

    def test_a_marked_host_the_next_window_lets_through_is_fine(self) -> None:
        self.host.write_text("")
        level, line = self.finding("0181;6b15a9d2;Homebrew Cask;369ED02E", notarized=True) or ("", "")
        self.assertEqual(level, "ok")
        self.assertIn("bosun takes off when it starts the next Codex window", line)

    def test_with_the_switch_off_a_marked_host_warns_without_asking_codesign(self) -> None:
        self.host.write_text("")
        level, line = self.finding("0181;6b15a9d2;Homebrew Cask;369ED02E", notarized=True, clears="0") or (
            "",
            "",
        )
        self.assertEqual(level, "warn")
        self.assertIn("BOSUN_CLEAR_DOWNLOAD_MARKS is 0", line)
        self.assertNotIn("codesign", self.ran)

    def test_no_xattr_tool_counts_as_no_mark(self) -> None:
        self.host.write_text("")

        def run(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
            raise FileNotFoundError(argv[0])

        with mock.patch("subprocess.run", side_effect=run):
            level, _line = codex_state.install_finding(str(self.link)) or ("", "")
        self.assertEqual(level, "ok")

    def test_agy_has_nothing_to_say(self) -> None:
        self.assertIsNone(agy_state.install_finding("agy"))
        self.assertEqual(agy_state.let_through("agy"), [])

    def test_codexs_programs_are_codex_and_the_codex_programs_beside_it(self) -> None:
        for name in (codex_state.CODE_MODE_HOST, "codex-exec-server", "other-tool", "codex-notes.txt"):
            (self.bin / name).write_text("")
        for name in (codex_state.CODE_MODE_HOST, "codex-exec-server", "other-tool"):
            (self.bin / name).chmod(0o755)
        (self.bin / "codex-linked").symlink_to(self.bin / "other-tool")
        self.assertEqual(
            [path.name for path in codex_state.codex_programs(self.codex)],
            ["codex", codex_state.CODE_MODE_HOST, "codex-exec-server"],
        )

    def test_let_through_hands_codexs_programs_to_the_check(self) -> None:
        self.host.write_text("")
        self.host.chmod(0o755)
        with mock.patch.object(download_marks, "let_through", return_value=["a line"]) as check:
            self.assertEqual(codex_state.let_through(str(self.link)), ["a line"])
        check.assert_called_once_with(self.codex, [self.codex, self.host], dry_run=False)
        self.assertEqual(codex_state.let_through(str(Path(self.tmp.name) / "missing")), [])

    def test_the_agent_table_prints_what_let_through_did_and_always_exits_0(self) -> None:
        with (
            mock.patch.object(codex_state, "let_through", return_value=["left it", "took it off"]),
            mock.patch("sys.stdout") as out,
        ):
            self.assertEqual(agent_state.main(["let-through", "codex", "codex"]), 0)
        self.assertEqual("".join(call.args[0] for call in out.write.call_args_list), "left it\ntook it off\n")

    def test_the_agent_table_prints_it_for_doctor(self) -> None:
        finding = ("warn", "the line")
        with (
            mock.patch.object(codex_state, "install_finding", return_value=finding),
            mock.patch("sys.stdout") as out,
        ):
            self.assertEqual(agent_state.main(["install-finding", "codex", "codex"]), 0)
        self.assertEqual("".join(call.args[0] for call in out.write.call_args_list), "warn\tthe line\n")


if __name__ == "__main__":
    unittest.main()
