"""lib/agent_exit.py: how a window's agent exited, how it reads, and the launch command that records it."""

from __future__ import annotations

import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agent_exit
from agent_exit import Exit


ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 21, 10, 21, 7, tzinfo=UTC)
GONE = lambda _pid: False  # noqa: E731  (a one-word stand-in for agent_exit.alive)
RUNNING = lambda _pid: True  # noqa: E731


class WordsTest(unittest.TestCase):
    def test_a_status(self) -> None:
        self.assertEqual(agent_exit.status_words(0), "status 0")
        self.assertEqual(agent_exit.status_words(1), "status 1")
        self.assertEqual(agent_exit.status_words(128), "status 128")

    def test_a_signal_is_named(self) -> None:
        self.assertEqual(agent_exit.status_words(143), "status 143, SIGTERM")
        self.assertEqual(agent_exit.status_words(129), "status 129, SIGHUP")
        self.assertEqual(agent_exit.status_words(255), "status 255")  # no such signal

    def test_the_lists_words(self) -> None:
        self.assertEqual(agent_exit.words(Exit("agy", NOW, 0), NOW), "agent exited 10:21 (status 0)")
        self.assertEqual(
            agent_exit.words(Exit("agy", NOW, 143, by_bosun=True), NOW), "bosun stopped its agent 10:21"
        )

    def test_another_day_is_said(self) -> None:
        later = NOW + timedelta(days=1)
        self.assertEqual(
            agent_exit.words(Exit("agy", NOW, 0), later), "agent exited Dec 21, 10:21 (status 0)"
        )

    def test_the_time_is_the_readers(self) -> None:
        here = NOW.astimezone(timezone(timedelta(hours=2)))
        self.assertEqual(agent_exit.clock(NOW, here), "12:21")

    def test_the_panes_line_names_the_agent_and_the_restart(self) -> None:
        line = agent_exit.pane_line(Exit("claude", NOW, 0), "Claude Code", "bosun refresh web", NOW)
        self.assertEqual(
            line,
            "Claude Code exited at 10:21 (status 0). To start it again under bosun: bosun refresh web",
        )
        stopped = agent_exit.pane_line(
            Exit("claude", NOW, 143, True), "Claude Code", "bosun refresh web", NOW
        )
        self.assertNotIn("exited", stopped)
        self.assertIn("bosun refresh web", stopped)

    def test_a_name_per_agent(self) -> None:
        self.assertEqual(agent_exit.display_name("codex"), "Codex")
        self.assertEqual(agent_exit.display_name("another"), "another")


class RecordTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name)
        self.path = agent_exit.path_of(self.state, "work", "team/web")

    def end(self, pane: int = 7, status: int = 0, gone: bool = True) -> Exit | None:
        return agent_exit.exited(self.path, pane, status, NOW, GONE if gone else RUNNING)

    def test_an_exit(self) -> None:
        agent_exit.started(self.path, "agy", 99, 7)
        self.assertIsNone(agent_exit.recorded(self.path))
        self.assertEqual(self.end(status=1), Exit("agy", NOW, 1))
        self.assertEqual(agent_exit.recorded(self.path), Exit("agy", NOW, 1))
        self.assertEqual(self.path.name, "team_web.exit")

    def test_a_launch_that_started_no_agent_is_no_exit(self) -> None:
        self.assertIsNone(self.end())  # the window's first launch, refused
        agent_exit.started(self.path, "agy", 99, 7)
        self.assertIsNone(self.end(pane=8))  # refused later, in another pane's shell
        self.assertIsNone(agent_exit.recorded(self.path))

    def test_one_exit_is_recorded_once(self) -> None:
        agent_exit.started(self.path, "agy", 99, 7)
        self.end()
        self.assertIsNone(self.end(status=1))
        self.assertEqual(agent_exit.recorded(self.path), Exit("agy", NOW, 0))

    def test_a_suspended_agent_has_not_exited(self) -> None:
        agent_exit.started(self.path, "agy", 99, 7)
        self.assertIsNone(self.end(status=146, gone=False))
        self.assertIsNone(agent_exit.recorded(self.path))

    def test_a_new_start_replaces_the_exit(self) -> None:
        agent_exit.started(self.path, "agy", 99, 7)
        self.end()
        agent_exit.started(self.path, "codex", 100, 8)
        self.assertIsNone(agent_exit.recorded(self.path))

    def test_bosun_stopping_it(self) -> None:
        agent_exit.started(self.path, "agy", 99, 7)
        agent_exit.stopping(self.path, 98, True)  # another agent's
        agent_exit.stopping(self.path, 99, True)
        self.assertEqual(self.end(status=143), Exit("agy", NOW, 143, by_bosun=True))

    def test_bosun_giving_up_on_it(self) -> None:
        agent_exit.started(self.path, "agy", 99, 7)
        agent_exit.stopping(self.path, 99, True)
        agent_exit.stopping(self.path, 99, False)
        self.assertEqual(self.end(), Exit("agy", NOW, 0))

    def test_a_stop_after_the_exit_changes_nothing(self) -> None:
        agent_exit.started(self.path, "agy", 99, 7)
        self.end()
        agent_exit.stopping(self.path, 99, True)
        self.assertEqual(agent_exit.recorded(self.path), Exit("agy", NOW, 0))

    def test_an_unreadable_record_is_none(self) -> None:
        self.path.parent.mkdir(parents=True)
        for text in ("", "[]", '{"at": 1}', '{"at": "x", "harness": "agy", "status": 0}'):
            self.path.write_text(text)
            self.assertIsNone(agent_exit.recorded(self.path))
            self.assertIsNone(self.end())

    def test_a_live_process_is_alive(self) -> None:
        self.assertTrue(agent_exit.alive(os.getpid()))
        done = subprocess.Popen(["true"])
        done.wait()
        self.assertFalse(agent_exit.alive(done.pid))

    def run_command(self, *args: str) -> str:
        out = io.StringIO()
        place = ["--state-dir", str(self.state), "--session", "work", "--window", "team/web"]
        with redirect_stdout(out):
            self.assertEqual(agent_exit.main([args[0], *place, *args[1:]]), 0)
        return out.getvalue()

    def test_the_command(self) -> None:
        done = subprocess.Popen(["true"])
        done.wait()
        pid = str(done.pid)
        end = ("exited", "--shell", "7", "--status", "0", "--restart", "bosun refresh web")
        self.assertEqual(self.run_command("show"), "null\n")
        self.assertEqual(self.run_command(*end), "")
        self.run_command("started", "--harness", "claude", "--pid", pid, "--shell", "7")
        self.run_command("stopping", "--pid", pid)
        self.run_command("kept", "--pid", pid)
        self.assertIn("Claude Code exited at ", self.run_command(*end))
        shown = json.loads(self.run_command("show"))
        self.assertEqual((shown["harness"], shown["status"], shown["byBosun"]), ("claude", 0, False))
        self.assertTrue(shown["text"].startswith("agent exited "))


class LaunchCommandTest(unittest.TestCase):
    """The command build_launch_command (lib/common.sh) gives a pane."""

    def command(self, shell: str, *args: str) -> str:
        script = 'source "$1/lib/common.sh"; load_config; SHELL="$2"; shift 2; build_launch_command "$@"'
        script += "; printf '%s\\n' \"${launch_cmd[@]}\""
        done = subprocess.run(
            ["/bin/bash", "-c", script, "_", str(ROOT), shell, *args],
            env={**os.environ, "SHELL": shell},
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            check=True,
        )
        return done.stdout.splitlines()[-1]

    def test_the_exit_is_recorded_between_the_launch_and_the_shell(self) -> None:
        launch, hook, shell = self.command("/bin/zsh", "team web").split("; ")
        self.assertTrue(launch.rstrip().endswith("launch team\\ web"), launch)
        self.assertEqual(
            shlex.split(hook)[1:], ["hook", "agent-exit", "--window", "team web", "--status", "$?"]
        )
        self.assertEqual(shell, "exec /bin/zsh -l")

    def test_each_shells_own_status(self) -> None:
        for shell, status in (("bash", "$?"), ("fish", "$status"), ("tcsh", "$status")):
            self.assertIn(f"--status {status}; exec ", self.command(f"/opt/acme/{shell}", "web"))

    def test_the_check_in_loop_is_no_agent(self) -> None:
        self.assertNotIn("hook agent-exit", self.command("/bin/zsh", "checkin", "", "checkin"))


if __name__ == "__main__":
    unittest.main()
