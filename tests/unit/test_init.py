"""lib/init_detect.py and lib/init.py: what `bosun init` finds and does, in a scratch home."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agy_state
import claude_state
import codex_state
import init
import init_detect
import init_plan
import init_terminal
import init_wizard


NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
REAL_APP_UNAVAILABLE = (
    init_detect.app_unavailable
)  # WorldTest patches it: its own tests read a scratch folder
REAL_RUN_SHOWN = init.run_shown  # CommandTest patches it: install.sh never runs in a unit test


class FakeTerminal:
    """Keys from a list (an exception in it is raised), and the end of the input after them."""

    def __init__(self, keys: list[str]) -> None:
        self.keys = keys

    def show(self, text: str) -> None:
        pass

    def say(self, text: str) -> None:
        pass

    def key(self) -> str:
        key = self.keys.pop(0) if self.keys else ""
        if not isinstance(key, str):
            raise key
        return key

    def line(self, prompt: str) -> str:
        return ""


class WorldTest(unittest.TestCase):
    """A scratch home, with Claude Code's folders pointing into it."""

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "home"
        self.home.mkdir()
        self.config = self.home / ".config" / "bosun"
        for patcher in (
            mock.patch.object(claude_state, "PROJECTS_DIR", self.home / ".claude" / "projects"),
            mock.patch.object(claude_state, "CONFIG_FILE", self.home / ".claude.json"),
            mock.patch.object(claude_state, "INSTALLED_PLUGINS", self.home / "plugins.json"),
            mock.patch.object(claude_state, "SETTINGS_FILE", self.home / ".claude" / "settings.json"),
            mock.patch.object(codex_state, "SESSIONS_DIR", self.home / ".codex" / "sessions"),
            mock.patch.object(codex_state, "CONFIG_FILE", self.home / ".codex" / "config.toml"),
            mock.patch.object(codex_state, "ready", return_value=False),
            mock.patch.object(agy_state, "ready", return_value=False),
            mock.patch.object(Path, "home", return_value=self.home),
            # This scratch home is itself in a temporary folder.
            mock.patch.object(init_detect, "TEMPORARY_FOLDERS", (str(self.home / "scratch"),)),
            mock.patch.dict(os.environ, {"BOSUN_CONFIG_DIR": str(self.config), "HOME": str(self.home)}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        # Never the real tools: only git and ruby, which only read here.
        real_output = init_detect.output_of

        def output_of(*command: str) -> str | None:
            if command[:3] == ("pmset", "-g", "sched"):
                return self.pmset_schedule
            return None if command[0] in ("gh", "pmset", "scutil", "sudo") else real_output(*command)

        for tool in (
            mock.patch.object(init_detect, "output_of", output_of),
            mock.patch.object(shutil, "which", return_value="/usr/bin/a-tool"),
            mock.patch.object(
                claude_state, "auth_status", return_value=claude_state.AuthStatus(True, "x", "max")
            ),
            mock.patch.object(claude_state, "mcp_server_targets", self.mcp_list),
            # The repo's own app/publisher.json has no Team ID yet: tests choose whether a build exists.
            mock.patch.object(init_detect, "app_unavailable", side_effect=lambda root: self.unavailable),
        ):
            tool.start()
            self.addCleanup(tool.stop)

    servers: dict[str, str] | None = None  # what `claude mcp list` shows; None: it fails
    pmset_schedule: str | None = None  # what `pmset -g sched` prints; None: it fails
    unavailable = ""  # why there is no signed app to install; "": there is

    def mcp_list(self, claude_bin: str, cwd: Path, timeout: float = 30.0) -> dict[str, str]:
        """`claude mcp list`, never the real one: what self.servers says, each call recorded."""
        self.mcp_calls = [*getattr(self, "mcp_calls", []), (claude_bin, cwd)]
        if self.servers is None:
            raise claude_state.McpListError("no server in its output")
        return dict(self.servers)

    def repo(self, relative: str, remote: str = "") -> Path:
        path = self.home / relative
        path.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(path)], check=True)
        if remote:
            subprocess.run(["git", "-C", str(path), "remote", "add", "origin", remote], check=True)
        return path

    def prompts(self, cwd: Path, count: int, *, session: str = "s1", days_ago: int = 1, **extra: Any) -> None:
        folder = claude_state.PROJECTS_DIR / str(cwd).replace("/", "-")
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / f"{session}.jsonl").open("a") as fh:
            for number in range(count):
                entry = {
                    "type": "user",
                    "cwd": str(cwd),
                    "timestamp": (NOW - timedelta(days=days_ago, minutes=number)).isoformat(),
                    "message": {"content": "do the thing"},
                    **extra,
                }
                fh.write(json.dumps(entry) + "\n")


class HistoryTest(WorldTest):
    def test_where_and_when_someone_typed_never_what(self) -> None:
        api = self.repo("Development/api")
        self.prompts(api, 2)
        found = list(claude_state.prompt_history(NOW - timedelta(days=30)))
        self.assertEqual([cwd for cwd, _ in found], [str(api), str(api)])
        self.assertTrue(all(isinstance(at, datetime) for _, at in found))

    def test_only_typed_prompts_count(self) -> None:
        api = self.repo("Development/api")
        self.prompts(api, 1)
        folder = claude_state.PROJECTS_DIR / str(api).replace("/", "-")
        stamp = (NOW - timedelta(days=1)).isoformat()
        with (folder / "s1.jsonl").open("a") as fh:
            for entry in (
                {"type": "assistant", "cwd": str(api), "timestamp": stamp, "message": {"content": "ok"}},
                {
                    "type": "user",
                    "cwd": str(api),
                    "timestamp": stamp,
                    "isMeta": True,
                    "message": {"content": "meta"},
                },
                {
                    "type": "user",
                    "cwd": str(api),
                    "timestamp": stamp,
                    "message": {"content": [{"type": "tool_result", "content": "x"}]},
                },
            ):
                fh.write(json.dumps(entry) + "\n")
            fh.write("not json\n")
        self.assertEqual(len(list(claude_state.prompt_history(NOW - timedelta(days=30)))), 1)

    def test_a_script_s_prompts_are_not_someone_at_work(self) -> None:
        self.prompts(self.repo("Development/api"), 3, entrypoint="sdk-cli")
        self.assertEqual(list(claude_state.prompt_history(NOW - timedelta(days=30))), [])

    def test_older_prompts_are_left_out(self) -> None:
        self.prompts(self.repo("Development/api"), 3, days_ago=60)
        self.assertEqual(list(claude_state.prompt_history(NOW - timedelta(days=30))), [])

    def test_the_plan_comes_from_auth_status(self) -> None:
        status = claude_state.parse_auth_status(
            '{"loggedIn": true, "authMethod": "x", "subscriptionType": "max"}'
        )
        self.assertEqual((status.logged_in, status.plan), (True, "max"))
        self.assertEqual(claude_state.parse_auth_status('{"loggedIn": false}').plan, "")


class DetectPartsTest(WorldTest):
    def test_a_subfolder_counts_for_its_repo(self) -> None:
        api = self.repo("Development/api")
        (api / "src" / "deep").mkdir(parents=True)
        self.assertEqual(init_detect.repo_root(api / "src" / "deep"), api)

    def test_a_worktree_counts_for_its_main_checkout(self) -> None:
        api = self.repo("Development/api")
        identity = ("-c", "user.name=a", "-c", "user.email=a@example.com")
        subprocess.run(
            ["git", "-C", str(api), *identity, "commit", "-q", "--allow-empty", "-m", "x"], check=True
        )
        tree = self.home / "trees" / "feature"
        subprocess.run(["git", "-C", str(api), "worktree", "add", "-q", str(tree)], check=True)
        self.assertEqual(init_detect.repo_root(tree), api)

    def test_folders_that_are_no_repo_scratch_or_home_are_left_out(self) -> None:
        plain = self.home / "notes"
        plain.mkdir()
        self.assertIsNone(init_detect.repo_root(plain))
        self.assertFalse(init_detect.usable_repo(self.home, self.home))
        scratch = self.home / "scratch" / "x"
        scratch.mkdir(parents=True)
        self.assertFalse(init_detect.usable_repo(scratch, self.home))
        self.assertFalse(init_detect.usable_repo(None, self.home))

    def test_prompts_add_up_per_repo_most_first(self) -> None:
        api, web = self.repo("Development/api"), self.repo("Development/web")
        (api / "src").mkdir()
        uses = [str(web)] + [str(api)] * 2 + [str(api / "src")] * 2 + [str(self.home / "gone")]
        self.assertEqual(init_detect.repos_from_history(uses, self.home), [(api, 4), (web, 1)])

    def test_without_history_it_looks_in_the_usual_folders_newest_first(self) -> None:
        older, newer = self.repo("Development/older"), self.repo("src/newer")
        self.repo("elsewhere/hidden")
        os.utime(older / ".git", (1000, 1000))
        (self.home / "Development" / "plain").mkdir()
        self.assertEqual(init_detect.repos_in_usual_folders(self.home), [newer, older])

    def test_the_github_owner_of_a_repo(self) -> None:
        for remote, owner in (
            ("git@github.com:acme/api.git", "acme"),
            ("https://github.com/my-org/web.git", "my-org"),
            ("git@gitlab.example.com:acme/api.git", ""),
        ):
            with self.subTest(remote=remote):
                self.assertEqual(init_detect.github_owner(self.repo(f"r/{owner or 'none'}", remote)), owner)
        self.assertEqual(init_detect.github_owner(self.repo("r/no-remote")), "")

    def test_only_aws_profiles_with_sso(self) -> None:
        config = self.home / "aws-config"
        config.write_text(
            "[default]\nregion = x\n[profile dev]\nsso_session = a\n[profile keys]\nregion = y\n"
            "[profile old]\nsso_start_url = https://example.com\n[sso-session a]\nsso_region = z\n"
        )
        self.assertEqual(init_detect.aws_sso_profiles(config), ("dev", "old"))
        self.assertEqual(init_detect.aws_sso_profiles(self.home / "none"), ())

    def test_only_a_repeating_wake_counts(self) -> None:
        one_off = "Scheduled power events:\n [0] wake at 11/02/2026 09:00:00 by 'x'\n"
        repeating = (
            "Repeating power events:\n  wakepoweron at 8:01AM weekdays only\nScheduled power events:\n x\n"
        )
        self.assertEqual(init_detect.repeating_wake(one_off), "")
        self.assertEqual(init_detect.repeating_wake(repeating), "wakepoweron at 8:01AM weekdays only")
        self.assertEqual(init_detect.repeating_wake("Repeating power events:\n  shutdown at 8PM\n"), "")

    def test_a_command_that_is_missing_or_fails_is_none(self) -> None:
        self.assertIsNone(init_detect.output_of("no-such-command-here"))
        self.assertIsNone(init_detect.output_of("false"))
        self.assertEqual(init_detect.output_of("echo", "hi"), "hi\n")

    def test_the_listed_windows_are_read_with_ruby_as_the_rest_of_bosun_does(self) -> None:
        path = self.home / "sessions.yml"
        path.write_text("# a comment\nsessions:\n  - name: api\n    dir: ~/d/api\n    model: haiku\n")
        self.assertEqual(
            init_detect.sessions_listed(path), ({"name": "api", "dir": "~/d/api", "model": "haiku"},)
        )
        self.assertEqual(init_detect.sessions_listed(self.home / "none.yml"), ())


class DetectTest(WorldTest):
    def test_it_finds_repos_and_days_and_reads_only(self) -> None:
        api = self.repo("Development/api", "git@github.com:acme/api.git")
        self.prompts(api, 30, days_ago=1)
        self.prompts(api, 1, session="s2", days_ago=2)
        before = {str(p) for p in self.home.rglob("*")}
        facts = init_detect.detect(self.config, NOW)
        self.assertEqual({str(p) for p in self.home.rglob("*")} - before, set())
        self.assertEqual(facts.repos, (init_plan.RepoUse(str(api), 31, "acme"),))
        self.assertEqual(len(facts.days), 2)
        self.assertEqual(facts.files, {})

    def test_connectors_are_the_servers_claude_mcp_list_shows(self) -> None:
        self.servers = {"claude.ai Acme Mail": "https://mail.example.com/mcp", "acme-local": "acme-mcp"}
        with mock.patch.dict(os.environ, {"BOSUN_CLAUDE_BIN": "/opt/acme/claude"}):
            facts = init_detect.detect(self.config, NOW)
        self.assertEqual(facts.connectors, ("claude.ai Acme Mail", "acme-local"))
        self.assertEqual(self.mcp_calls, [("/opt/acme/claude", self.home)])

    def test_claude_code_is_the_binary_the_config_names(self) -> None:
        """BOSUN_CLAUDE_BIN, from the environment or else bosun.env (a $HOME in it expanded), is what the plan
        needs on the PATH and what auth status and the listing ask, as preflight and doctor check it."""
        self.config.mkdir(parents=True)
        (self.config / "bosun.env").write_text('BOSUN_CLAUDE_BIN="$HOME/opt/claude"\n')
        asked: list[str] = []

        def which(name: str, *args: Any, **kwargs: Any) -> str | None:
            asked.append(name)
            return None if name.endswith("/claude") else f"/usr/bin/{name}"

        configured = f"{self.home}/opt/claude"
        with mock.patch.object(shutil, "which", which):
            facts = init_detect.detect(self.config, NOW)
        self.assertEqual(facts.missing_tools, (configured,))
        self.assertNotIn("claude", asked)
        self.assertEqual([call[0] for call in self.mcp_calls], [configured])
        with mock.patch.dict(os.environ, {"BOSUN_CLAUDE_BIN": "/opt/acme/claude"}):
            self.assertEqual(init_detect.configured_claude({"BOSUN_CLAUDE_BIN": "x"}), "/opt/acme/claude")
        with mock.patch.dict(os.environ, {"BOSUN_CLAUDE_BIN": ""}):
            self.assertEqual(init_detect.configured_claude({}), "claude")

    def test_a_failed_listing_is_no_connectors(self) -> None:
        self.assertEqual(init_detect.detect(self.config, NOW).connectors, ())

    def test_the_app_is_unavailable_until_the_publisher_has_a_team_id(self) -> None:
        """Read with app_release's own publisher reading and team check, from the code's folder."""
        root = self.home / "code"
        (root / "app").mkdir(parents=True)
        publisher = root / "app" / "publisher.json"
        for team, reason in (("", "no team_id yet"), ("not a team", "not a Team ID"), ("ABCDE12345", "")):
            with self.subTest(team=team):
                publisher.write_text(
                    json.dumps({"bundle_id": "ai.example.bosun", "team_id": team, "releases": "acme/bosun"})
                )
                self.assertIn(reason, REAL_APP_UNAVAILABLE(root))
        self.assertEqual(REAL_APP_UNAVAILABLE(root), "")
        publisher.write_text("{broken")
        self.assertTrue(REAL_APP_UNAVAILABLE(root))  # a publisher file it cannot read offers nothing

    def test_the_app_there_is_a_fact(self) -> None:
        self.assertFalse(init_detect.detect(self.config, NOW).app_present)
        (self.home / "Applications" / "bosun.app").mkdir(parents=True)
        self.assertTrue(init_detect.detect(self.config, NOW).app_present)

    def test_a_sessions_file_that_cannot_be_read_is_not_one_with_no_windows(self) -> None:
        self.config.mkdir(parents=True)
        for text in ("sessions: [unclosed\n", "- just a list\n", "sessions: api\n"):
            with self.subTest(text=text):
                (self.config / "sessions.yml").write_text(text)
                facts = init_detect.detect(self.config, NOW)
                self.assertEqual((facts.sessions, facts.sessions_unreadable), ((), True))
        (self.config / "sessions.yml").write_text("sessions: []\n")
        self.assertFalse(init_detect.detect(self.config, NOW).sessions_unreadable)

    def test_a_rerun_sees_the_config(self) -> None:
        self.config.mkdir(parents=True)
        (self.config / "bosun.env").write_text('BOSUN_DAYS="MWF"\n')
        (self.config / "sessions.yml").write_text("sessions:\n  - name: api\n    dir: ~/d/api\n")
        facts = init_detect.detect(self.config, NOW)
        self.assertEqual(facts.env, {"BOSUN_DAYS": "MWF"})
        self.assertEqual(facts.sessions, ({"name": "api", "dir": "~/d/api"},))
        self.assertEqual(set(facts.files), {"bosun.env", "sessions.yml"})


class CommandTest(WorldTest):
    def setUp(self) -> None:
        super().setUp()
        self.api = self.repo("Development/api", "git@github.com:acme/api.git")
        self.prompts(self.api, 30)
        self.calls: list[list[str]] = []
        real_run = subprocess.run

        def run(command: Any, *args: Any, **kwargs: Any) -> Any:
            """What bosun would run is recorded. Only git and ruby really run, on this scratch home:
            a test must never reach a real login or anything else that changes a machine."""
            name = Path(str(command[0])).name
            if name == "bosun":
                self.calls.append([name, *command[1:]])
                self.environments.append(kwargs.get("env"))
                status = self.statuses.get(tuple(str(arg) for arg in command[1:3]), 0)
                return subprocess.CompletedProcess(command, status)
            if name == "bash" and command[2:3] and "reload_changed_jobs" in str(command[2]):
                self.reloads.append(str(command[2]))  # the jobs made to follow the config again
                return subprocess.CompletedProcess(command, self.reload_status)
            if name in ("git", "ruby"):
                return real_run(command, *args, **kwargs)
            raise AssertionError(f"a unit test tried to run {command}")

        def shown(command: Any, env: Any = None) -> tuple[int, list[str]]:
            """install.sh, which init runs with what it prints shown and kept: recorded, its lines made up."""
            self.assertEqual(Path(str(command[0])).name, "install.sh")
            self.calls.append(["install.sh", *command[1:]])
            return self.install_status, list(self.install_lines)

        self.install_status = 0
        self.install_lines: list[str] = []
        self.environments: list[Mapping[str, str] | None] = []  # what each bosun command was given
        self.reload_status = 0
        self.reloads: list[str] = []
        self.statuses: dict[tuple[str, ...], int] = {}  # what a command answers, by its first two words
        for target, name, fake in ((subprocess, "run", run), (init, "run_shown", shown)):
            patcher = mock.patch.object(target, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in (("can_ask_for_sudo", True),):
            sudo = mock.patch.object(init, name, return_value=value)
            sudo.start()
            self.addCleanup(sudo.stop)

    def bosun_init(self, *argv: str, stdin: str = "") -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            mock.patch.object(sys, "stdin", io.StringIO(stdin)),
        ):
            status = init.main(list(argv))
        return status, out.getvalue(), err.getvalue()

    def answers_file(self, **answers: Any) -> str:
        path = self.home / f"answers-{len(list(self.home.glob('answers-*')))}.json"
        path.write_text(json.dumps(answers))
        return str(path)

    def backups(self) -> list[str]:
        return sorted(p.name for p in self.config.glob("*.pre-init-*"))

    def test_on_its_own_it_only_prints_the_plan(self) -> None:
        status, out, _ = self.bosun_init()
        self.assertEqual(status, 0)
        self.assertIn("nothing has changed yet", out)
        self.assertIn("--recommended", out)
        self.assertFalse(self.config.exists())
        self.assertEqual(self.calls, [])

    def test_a_dry_run_changes_nothing_either(self) -> None:
        status, out, _ = self.bosun_init("--recommended", "--dry-run")
        self.assertEqual(status, 0)
        self.assertIn("create", out)
        self.assertFalse(self.config.exists())

    def test_detect_and_print_answers_are_json(self) -> None:
        self.assertEqual(json.loads(self.bosun_init("--detect")[1])["repos"][0]["dir"], str(self.api))
        answers = json.loads(self.bosun_init("--print-answers")[1])
        self.assertEqual(answers["repos"], [{"name": "api", "dir": "~/Development/api"}])
        self.assertFalse(self.config.exists())

    def test_detect_never_prints_what_the_config_says(self) -> None:
        self.config.mkdir(parents=True)
        (self.config / "bosun.env").write_text('BOSUN_ALERT_URL="https://hooks.example.com/made-up"\n')
        out = self.bosun_init("--detect")[1]
        self.assertNotIn("made-up", out)
        printed = json.loads(out)
        self.assertEqual(sorted(printed["env"]), ["BOSUN_ALERT_URL"])
        self.assertEqual(sorted(printed["files"]), ["bosun.env"])

    def test_recommended_writes_the_config_then_trusts_and_installs(self) -> None:
        status, out, _ = self.bosun_init("--recommended")
        self.assertEqual(status, 0)
        self.assertEqual(self.calls[0][:3], ["bosun", "trust", "--any"])
        self.assertIn(str(self.api), self.calls[0])
        self.assertEqual(self.calls[1], ["install.sh", "--with-wake"])
        self.assertIn('BOSUN_REPO_MASK="acme"', (self.config / "bosun.env").read_text())
        self.assertIn("name: api", (self.config / "sessions.yml").read_text())
        self.assertIn("ensure_claude_login", (self.config / "setup.sh").read_text())
        self.assertIn("bosun is set up", out)

    def test_claude_mcp_list_runs_once_per_init(self) -> None:
        self.servers = {"acme-local": "acme-mcp"}
        self.bosun_init("--recommended")
        self.assertEqual(len(self.mcp_calls), 1)

    def test_unattended_first_run_sets_up_no_windows_or_connectors(self) -> None:
        self.servers = {"claude.ai Acme Mail": "https://mail.example.com/mcp"}
        status, out, _ = self.bosun_init("--recommended", "--unattended")
        self.assertEqual(status, 0)
        self.assertIn("sessions: []", (self.config / "sessions.yml").read_text())
        env = (self.config / "bosun.env").read_text()
        self.assertIn('BOSUN_ORCHESTRATOR_CONNECTORS=""', env)
        self.assertIn('BOSUN_REPO_MASK="acme"', env)  # the rest of the recommendation stays
        self.assertNotIn(str(self.api), [arg for call in self.calls for arg in call])  # nor trusted
        self.assertEqual(out.rstrip().splitlines()[-1], init_plan.UNATTENDED_NOTE)
        self.assertEqual(
            init_plan.UNATTENDED_NOTE,
            "No repo windows or connectors were set up, since nobody chose them: run bosun init to add them.",
        )

    def test_unattended_rerun_is_recommended(self) -> None:
        self.bosun_init("--recommended")
        env = self.config / "bosun.env"
        env.write_text(env.read_text().replace('CONNECTORS=""', 'CONNECTORS="claude.ai Acme Mail"'))
        before = {p.name: p.read_text() for p in self.config.iterdir()}
        status, out, _ = self.bosun_init("--recommended", "--unattended")
        self.assertEqual(status, 0)
        self.assertEqual({p.name: p.read_text() for p in self.config.iterdir()}, before)
        self.assertNotIn(init_plan.UNATTENDED_NOTE, out)

    def test_get_sh_hands_unattended_over_as_a_variable(self) -> None:
        with mock.patch.dict(os.environ, {"BOSUN_INIT_UNATTENDED": "1"}):
            status, out, _ = self.bosun_init("--recommended")
            self.assertFalse(init.parse_args([]).unattended)  # only with --recommended
        self.assertEqual(status, 0)
        self.assertIn("sessions: []", (self.config / "sessions.yml").read_text())
        self.assertEqual(out.rstrip().splitlines()[-1], init_plan.UNATTENDED_NOTE)

    def test_unattended_keeps_and_names_the_windows_sessions_yml_lists(self) -> None:
        self.config.mkdir(parents=True)
        (self.config / "sessions.yml").write_text(f"sessions:\n  - name: api\n    dir: {self.api}\n")
        status, out, _ = self.bosun_init("--recommended", "--unattended")
        self.assertEqual(status, 0)
        self.assertIn("name: api", (self.config / "sessions.yml").read_text())
        self.assertIn("the windows sessions.yml lists stay: api", out.rstrip().splitlines()[-1])
        self.assertNotIn(init_plan.UNATTENDED_NOTE, out)

    def test_unattended_only_goes_with_recommended(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            init.parse_args(["--unattended"])
        self.assertEqual(raised.exception.code, init.EXIT_USAGE)

    def test_a_bad_connectors_answer_is_a_usage_error(self) -> None:
        status, _, err = self.bosun_init("--answers", self.answers_file(orchestrator_connectors="all, x"))
        self.assertEqual(status, init.EXIT_USAGE)
        self.assertIn("orchestrator_connectors", err)
        self.assertFalse(self.config.exists())

    def test_the_files_are_readable_by_you_and_no_temp_file_is_left(self) -> None:
        self.bosun_init("--recommended")
        self.assertEqual(stat.S_IMODE((self.config / "bosun.env").stat().st_mode), 0o644)
        self.assertEqual(
            sorted(p.name for p in self.config.iterdir()), ["bosun.env", "sessions.yml", "setup.sh"]
        )

    def test_what_claude_state_says_about_its_screens(self) -> None:
        self.assertFalse(claude_state.onboarded())
        (self.home / ".claude.json").write_text('{"hasCompletedOnboarding": true}')
        self.assertTrue(claude_state.onboarded())
        self.assertFalse(claude_state.bypass_accepted())

    def test_setup_reads_the_model_and_effort_your_sessions_start_with(self) -> None:
        self.assertEqual(claude_state.saved_model(), ("", ""))
        settings = self.home / ".claude" / "settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text('{"model": "fable", "effortLevel": "high"}')
        self.assertEqual(init_detect.detect(self.config).agent_default, ("fable", "high"))
        settings.write_text('{"model": 7}')
        self.assertEqual(claude_state.saved_model(), ("", ""))

    def test_a_new_install_runs_its_windows_on_the_agent_s_default(self) -> None:
        self.bosun_init("--recommended")
        env = init_plan.parse_env((self.config / "bosun.env").read_text())
        self.assertEqual(
            (env["BOSUN_MODEL"], env["BOSUN_EFFORT"], env["BOSUN_ORCHESTRATOR_MODEL"]), ("", "", "")
        )

    def test_a_rerun_writes_nothing_and_backs_up_nothing(self) -> None:
        self.bosun_init("--recommended")
        before = {p.name: p.read_text() for p in self.config.iterdir()}
        status, out, _ = self.bosun_init("--recommended")
        self.assertEqual(status, 0)
        self.assertEqual({p.name: p.read_text() for p in self.config.iterdir()}, before)
        self.assertEqual(self.backups(), [])
        self.assertNotIn("create", out)

    def test_answers_change_the_env_file_keep_your_lines_and_back_it_up(self) -> None:
        self.bosun_init("--recommended")
        with (self.config / "bosun.env").open("a") as fh:
            fh.write('BOSUN_ALERT_SLACK_USER="U000"\n')
        status, _, _ = self.bosun_init("--answers", self.answers_file(days="MWF"))
        self.assertEqual(status, 0)
        text = (self.config / "bosun.env").read_text()
        self.assertIn('BOSUN_DAYS="MWF"', text)
        self.assertIn('BOSUN_ALERT_SLACK_USER="U000"', text)
        self.assertEqual(len(self.backups()), 1)
        self.assertIn('BOSUN_DAYS="M', (self.config / self.backups()[0]).read_text())

    def test_other_windows_are_refused_without_force_and_nothing_changes(self) -> None:
        self.bosun_init("--recommended")
        web = self.repo("Development/web")
        self.calls.clear()
        before = (self.config / "sessions.yml").read_text()
        status, out, err = self.bosun_init("--answers", self.answers_file(repos=[{"dir": str(web)}]))
        self.assertEqual(status, init.EXIT_BLOCKED)
        self.assertIn("--force", out)
        self.assertIn("Nothing was changed", err)
        self.assertEqual((self.config / "sessions.yml").read_text(), before)
        self.assertEqual(self.calls, [])

    def test_force_replaces_them_with_a_backup(self) -> None:
        self.bosun_init("--recommended")
        web = self.repo("Development/web")
        status, _, _ = self.bosun_init("--force", "--answers", self.answers_file(repos=[{"dir": str(web)}]))
        self.assertEqual(status, 0)
        self.assertIn("name: web", (self.config / "sessions.yml").read_text())
        self.assertTrue(any(name.startswith("sessions.yml.pre-init-") for name in self.backups()))

    def test_answers_from_stdin(self) -> None:
        status, _, _ = self.bosun_init("--answers", "-", stdin='{"days": "MWF"}')
        self.assertEqual(status, 0)
        self.assertIn('BOSUN_DAYS="MWF"', (self.config / "bosun.env").read_text())

    def test_a_folder_that_does_not_exist_blocks_before_anything_is_written(self) -> None:
        status, out, _ = self.bosun_init("--answers", self.answers_file(repos=[{"dir": "~/gone"}]))
        self.assertEqual(status, init.EXIT_BLOCKED)
        self.assertIn("No such folder: ~/gone", out)
        self.assertFalse(self.config.exists())

    def test_bad_answers_are_a_usage_error(self) -> None:
        for argv, text in (
            (["--answers", str(self.home / "none.json")], "cannot read"),
            (["--answers", "-"], "not JSON"),
            (["--answers", self.answers_file(typo=1)], "unknown answers"),
            (["--answers", self.answers_file(days="XX")], "days"),
        ):
            with self.subTest(argv=argv):
                status, _, err = self.bosun_init(*argv)
                self.assertEqual(status, init.EXIT_USAGE)
                self.assertIn(text, err)
        self.assertFalse(self.config.exists())

    DOCTOR_SAID = (
        "Schedule",
        "  ok    launchd job com.bosun.morning loaded",
        "  FAIL  gh is not logged in: run 'gh auth login'",
        "  warn  on battery",
        "  FAIL  something is missing or not done yet:",
        "    tmux: brew install tmux",
        "    jq: brew install jq",
        "",
        "2 check(s) failed",
    )

    def test_problems_doctor_found_still_set_bosun_up_and_are_said_last(self) -> None:
        """install.sh made every step and only doctor found problems (its exit 3): the app is added all the
        same, and init ends with doctor's FAIL lines, with what is listed under them, said again."""
        self.install_status, self.install_lines = init.EXIT_DOCTOR, list(self.DOCTOR_SAID)
        status, out, err = self.bosun_init("--recommended")
        self.assertEqual(status, init.EXIT_DOCTOR)
        self.assertEqual(self.app_calls(), [["bosun", "app", "install"], ["bosun", "app", "login", "on"]])
        self.assertEqual(out.count("bosun is set up"), 1)  # said once: the closing names doctor's problems
        self.assertNotIn("bosun is set up", err)
        self.assertTrue(err.rstrip().endswith("Fix them, then run bosun doctor again to check."))
        self.assertIn(
            "`bosun doctor` found problems:\n"
            "  FAIL  gh is not logged in: run 'gh auth login'\n"
            "  FAIL  something is missing or not done yet:\n"
            "    tmux: brew install tmux\n    jq: brew install jq\n",
            err,
        )
        self.assertNotIn("on battery", err)
        self.assertNotIn("install.sh stopped", err)

    def test_a_doctor_that_stopped_with_no_fail_line_says_its_last_lines(self) -> None:
        self.install_status = init.EXIT_DOCTOR
        self.install_lines = [
            "Schedule",
            "  ok    launchd job loaded",
            "",
            "doctor: line 9: jq: command not found",
        ]
        status, _, err = self.bosun_init("--recommended")
        self.assertEqual(status, init.EXIT_DOCTOR)
        self.assertIn(
            "`bosun doctor` stopped before it was done; it said last:\nSchedule\n  ok    launchd job loaded\n"
            "doctor: line 9: jq: command not found\nRun bosun doctor to see it whole.",
            err,
        )

    def test_an_install_sh_that_stopped_says_what_stopped_it(self) -> None:
        self.install_status = 1
        self.install_lines = [
            "2026-11-16 09:00:00 [install] keeping existing bosun.env",
            "2026-11-16 09:00:01 [install] ERROR: could not load the launchd jobs; see above",
        ]
        status, _, err = self.bosun_init("--recommended")
        self.assertEqual(status, init.EXIT_BLOCKED)
        self.assertIn(
            "install.sh stopped before it was done: could not load the launchd jobs; see above.", err
        )
        self.assertNotIn("bosun doctor", err)
        self.assertEqual(self.app_calls(), [])
        self.install_lines = []
        self.assertIn("it exited with 1, without saying why", self.bosun_init("--recommended")[2])

    def test_doctor_problems_keep_the_lines_under_a_failure_only(self) -> None:
        self.assertEqual(init.doctor_problems(["  warn  x", "    under a warning", "  ok    y"]), ())
        self.assertEqual(
            init.doctor_problems(["  FAIL  a", "    b", "  ok    c", "    d"]), ("  FAIL  a\n    b",)
        )
        self.assertEqual(init.last_error(["[x] ERROR: one", "[x] ERROR: two ", "fine"]), "two")
        self.assertEqual(init.last_error(["fine"]), "")

    def test_what_install_sh_prints_is_shown_as_it_comes_and_kept(self) -> None:
        script = self.home / "says.sh"
        script.write_text("#!/bin/sh\necho one\necho two >&2\nexit 3\n")
        script.chmod(0o755)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(init, "run_shown", REAL_RUN_SHOWN):
            self.assertEqual(init.run_shown([str(script)]), (3, ["one", "two"]))
        self.assertEqual(out.getvalue(), "one\ntwo\n")

    def test_trusted_folders_are_not_trusted_again(self) -> None:
        with mock.patch.object(claude_state, "trusted", return_value=True):
            self.bosun_init("--recommended")
        self.assertEqual([call[0] for call in self.calls if call[1:2] != ["app"]], ["install.sh"])

    def test_without_a_terminal_or_sudo_it_says_what_to_run(self) -> None:
        with mock.patch.object(init, "can_ask_for_sudo", return_value=False):
            _, out, _ = self.bosun_init("--recommended")
        self.assertIn("run this once yourself: sudo pmset repeat", out)
        self.assertEqual(self.calls[-3], ["install.sh"])  # the app's two commands follow it

    def test_a_terminal_gets_the_wizard_and_anything_explicit_does_not(self) -> None:
        # Parsed first: argparse looks at the real stdout, for colour, since Python 3.14.
        plain = init.parse_args([])
        explicit = [
            init.parse_args(argv)
            for argv in (["--recommended"], ["--answers", "x"], ["--dry-run"], ["--print-answers"])
        ]
        terminal = mock.Mock(isatty=lambda: True)
        with mock.patch.object(sys, "stdin", terminal), mock.patch.object(sys, "stdout", terminal):
            self.assertTrue(init.wants_wizard(plain))
            for args in explicit:
                self.assertFalse(init.wants_wizard(args))

    def test_no_terminal_no_wizard(self) -> None:
        self.assertFalse(init.wants_wizard(init.parse_args([])))

    def test_a_typed_folder_counts_for_its_repo(self) -> None:
        (self.api / "src").mkdir()
        use = init.typed_repo(str(self.api / "src"))
        assert use is not None
        self.assertEqual((use.dir, use.owner), (str(self.api), "acme"))
        self.assertIsNone(init.typed_repo(str(self.home / "gone")))

    def test_it_says_how_to_reach_bosun_only_if_your_path_cannot(self) -> None:
        with mock.patch.dict(os.environ, {"BOSUN_USER_PATH": "/usr/bin"}):
            self.assertIn("not on your PATH", init.path_note())
        with mock.patch.dict(os.environ, {"BOSUN_USER_PATH": f"/usr/bin:{self.home}/.local/bin"}):
            self.assertEqual(init.path_note(), "")

    def wizard(self, keys: list[str]) -> tuple[int, str]:
        out = io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            mock.patch.object(init_terminal, "TerminalUi", return_value=FakeTerminal(keys)),
        ):
            status = init.run_wizard(init_detect.detect(self.config), self.config)
        return status, out.getvalue()

    def test_the_wizard_writes_nothing_until_you_accept(self) -> None:
        status, out = self.wizard([init_wizard.ENTER, "q"])
        self.assertEqual(status, 0)
        self.assertIn("Nothing was changed", out)
        self.assertFalse(self.config.exists())

    def test_the_wizard_carries_out_what_you_accepted_then_offers_to_start(self) -> None:
        status, _ = self.wizard([*[init_wizard.ENTER] * 9, "y", "y"])
        self.assertEqual(status, 0)
        self.assertIn("name: api", (self.config / "sessions.yml").read_text())
        self.assertEqual(self.calls[-1], ["bosun", "start"])

    def test_the_windows_start_without_get_sh_s_variables_or_what_bosun_env_now_holds(self) -> None:
        """`curl ... | BOSUN_HARNESS=codex sh`: init writes BOSUN_HARNESS into bosun.env, and the tmux server
        `bosun start` starts must not carry it (nor get.sh's own variables), which would beat bosun.env in
        every window until the server ends; a setting init does not write stays, as a real override."""
        handed = {
            "BOSUN_HARNESS": "codex",
            "BOSUN_RERUN": "curl ... | sh",
            "BOSUN_USER_PATH": "/usr/bin",
            "BOSUN_INIT_CHANNEL": "main",
            "BOSUN_INIT_UNATTENDED": "1",
            "BOSUN_SKIP_PREFLIGHT": "1",
        }
        with mock.patch.dict(os.environ, handed):
            self.wizard([*[init_wizard.ENTER] * 9, "y", "y"])
        self.assertEqual(self.calls[-1], ["bosun", "start"])
        started = self.environments[-1]
        assert started is not None
        self.assertEqual({key for key in handed if key in started}, {"BOSUN_SKIP_PREFLIGHT"})
        self.assertEqual(started["BOSUN_CONFIG_DIR"], os.environ["BOSUN_CONFIG_DIR"])
        self.assertEqual(started["PATH"], os.environ["PATH"])
        self.assertIn("BOSUN_HARNESS", init_plan.answer_keys())

    def test_the_wizard_offers_to_start_when_only_doctor_found_problems_and_says_them_last(self) -> None:
        self.install_status, self.install_lines = init.EXIT_DOCTOR, list(self.DOCTOR_SAID)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            status, _ = self.wizard([*[init_wizard.ENTER] * 9, "y", "y"])
        self.assertEqual(status, init.EXIT_DOCTOR)
        self.assertEqual(self.calls[-1], ["bosun", "start"])
        self.assertIn("gh is not logged in", err.getvalue())

    def test_the_wizard_does_not_offer_to_start_when_install_sh_stopped(self) -> None:
        self.install_status = 1
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            status, _ = self.wizard([*[init_wizard.ENTER] * 9, "y"])
        self.assertEqual(status, init.EXIT_BLOCKED)
        self.assertNotIn(["bosun", "start"], self.calls)

    def test_the_wizard_replaces_other_windows_once_you_saw_it_would(self) -> None:
        self.bosun_init("--recommended")
        self.repo("Development/web")
        self.prompts(self.home / "Development" / "web", 30, session="s9")
        status, _ = self.wizard(["1", "2", *[init_wizard.ENTER] * 9, "y", "n"])
        self.assertEqual(status, 0)
        self.assertIn("name: web", (self.config / "sessions.yml").read_text())
        self.assertTrue(any(name.startswith("sessions.yml.pre-init-") for name in self.backups()))

    def test_the_wizard_asks_for_the_orchestrators_connectors(self) -> None:
        self.servers = {"claude.ai Acme Mail": "https://mail.example.com/mcp", "acme-local": "acme-mcp"}
        status, _ = self.wizard([init_wizard.ENTER, "2", *[init_wizard.ENTER] * 9, "y", "n"])
        self.assertEqual(status, 0)
        self.assertIn('BOSUN_ORCHESTRATOR_CONNECTORS="acme-local"', (self.config / "bosun.env").read_text())

    def test_a_config_whose_connectors_cannot_be_read_stops_the_wizard(self) -> None:
        self.config.mkdir(parents=True)
        (self.config / "bosun.env").write_text('BOSUN_ORCHESTRATOR_CONNECTORS="all, acme-local"\n')
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            status, _ = self.wizard([init_wizard.ENTER])
        self.assertEqual(status, init.EXIT_USAGE)
        self.assertIn("BOSUN_ORCHESTRATOR_CONNECTORS in bosun.env", err.getvalue())

    def test_ctrl_c_in_the_wizard_changes_nothing(self) -> None:
        status, out = self.wizard([KeyboardInterrupt])  # type: ignore[list-item]
        self.assertEqual(status, 0)
        self.assertIn("Nothing was changed", out)
        self.assertFalse(self.config.exists())

    def test_no_wake_asked_for_means_no_wake_flag(self) -> None:
        self.bosun_init("--answers", self.answers_file(wake=False, menu_app=False))
        self.assertEqual(self.calls[-1], ["install.sh"])

    def test_a_no_on_a_rerun_cancels_bosun_s_own_wake(self) -> None:
        """bosun's wake for the schedule bosun.env has, alone among pmset's repeating events: a no cancels it
        (install.sh --cancel-wake: sudo pmset repeat cancel), or says to with no terminal; another's stays."""
        self.bosun_init("--answers", self.answers_file(menu_app=False))
        self.pmset_schedule = "Repeating power events:\n  wakepoweron at 8:01AM weekdays only\n"
        self.bosun_init("--answers", self.answers_file(wake=False, menu_app=False))
        ours = "wakepoweron at 8:01AM weekdays only"
        self.assertEqual(self.calls[-1], ["install.sh", "--cancel-wake", ours])
        # a no that also moves the start: what is cancelled is the wake bosun.env's old schedule set
        self.bosun_init("--answers", self.answers_file(wake=False, start="09:00", menu_app=False))
        self.assertEqual(self.calls[-1], ["install.sh", "--cancel-wake", ours])
        self.assertIn('BOSUN_START_TIME="09:00"', (self.config / "bosun.env").read_text())
        self.pmset_schedule = "Repeating power events:\n  wakepoweron at 8:01AM weekdays only\n"
        self.bosun_init("--answers", self.answers_file(wake=False, start="08:00", menu_app=False))
        self.assertEqual(self.calls[-1], ["install.sh"])  # 08:01 is not the wake bosun.env's 09:00 sets
        with mock.patch.object(init, "can_ask_for_sudo", return_value=False):
            _, out, _ = self.bosun_init("--answers", self.answers_file(wake=False, menu_app=False))
        by_hand = f"{init.ROOT / 'install.sh'} --cancel-wake 'wakepoweron at 8:01AM weekdays only'"
        self.assertIn(f"run this once yourself: {by_hand} (it runs sudo pmset repeat cancel only while", out)
        self.assertIn("one repeating event: it removes any other repeating event too)", out)
        self.assertEqual(self.calls[-1], ["install.sh"])
        self.pmset_schedule = "Repeating power events:\n  wakepoweron at 6:30AM every day\n"
        self.bosun_init("--answers", self.answers_file(wake=False, menu_app=False))
        self.assertEqual(self.calls[-1], ["install.sh"])

    def app_calls(self) -> list[list[str]]:
        return [call for call in self.calls if call[:2] == ["bosun", "app"]]

    def test_with_the_menu_app_the_app_is_installed_and_opened_at_login_after_install_sh(self) -> None:
        status, out, _ = self.bosun_init("--recommended")
        self.assertEqual(status, 0)
        self.assertEqual(self.app_calls(), [["bosun", "app", "install"], ["bosun", "app", "login", "on"]])
        self.assertEqual(self.calls[-2:], self.app_calls())  # after install.sh, the last thing it does
        self.assertLess(
            self.calls.index(["install.sh", "--with-wake"]), self.calls.index(self.app_calls()[0])
        )
        env = (self.config / "bosun.env").read_text()
        self.assertIn('BOSUN_MENU_APP="1"', env)
        self.assertIn('BOSUN_CONSOLE_ALWAYS="1"', env)
        self.assertNotIn("bosun.app was not added", out)

    def test_an_app_already_there_is_updated_not_installed_again(self) -> None:
        """A re-run must not reinstall, and relaunch, an app that is in use."""
        (self.home / "Applications" / "bosun.app").mkdir(parents=True)
        self.bosun_init("--recommended")
        self.assertEqual(self.app_calls(), [["bosun", "app", "update"], ["bosun", "app", "login", "on"]])

    def test_without_the_menu_app_bosun_app_is_never_run(self) -> None:
        self.bosun_init("--answers", self.answers_file(menu_app=False))
        self.assertEqual(self.app_calls(), [])
        self.assertIn('BOSUN_MENU_APP="0"', (self.config / "bosun.env").read_text())

    def test_unattended_first_run_does_not_add_the_app(self) -> None:
        self.bosun_init("--recommended", "--unattended")
        self.assertEqual(self.app_calls(), [])

    def test_the_app_is_not_offered_while_there_is_no_signed_build(self) -> None:
        """Nothing is installed, and bosun.env does not claim an app that is not there: no false app-missing
        alert, no `no team_id yet` finding in every update."""
        self.unavailable = "app/publisher.json has no team_id yet"
        status, out, _ = self.bosun_init("--recommended")
        self.assertEqual(status, 0)
        self.assertEqual(self.app_calls(), [])
        env = init_plan.parse_env((self.config / "bosun.env").read_text())
        self.assertEqual((env["BOSUN_MENU_APP"], env["BOSUN_CONSOLE_ALWAYS"]), ("0", "0"))
        self.assertIn("no signed build to install", out)
        status, _, _ = self.bosun_init("--answers", self.answers_file(menu_app=True))
        self.assertEqual(
            (status, self.app_calls()), (0, [])
        )  # an answers file cannot ask for what is not there
        self.assertEqual(init_plan.parse_env((self.config / "bosun.env").read_text())["BOSUN_MENU_APP"], "0")

    def test_a_refused_install_says_no_to_the_app_in_bosun_env_too(self) -> None:
        """No network, say: the config must not say the app is there. Both settings go back to off."""
        self.statuses[("app", "install")] = 1
        status, out, _ = self.bosun_init("--recommended")
        self.assertEqual(status, 0)
        env = init_plan.parse_env((self.config / "bosun.env").read_text())
        self.assertEqual((env["BOSUN_MENU_APP"], env["BOSUN_CONSOLE_ALWAYS"]), ("0", "0"))
        self.assertEqual(env["BOSUN_DAYS"], "MTWRF")  # nothing else of it moved
        self.assertIn("bosun app install", out)

    def test_a_first_run_whose_install_is_refused_makes_no_backup_of_the_bosun_env_it_wrote(self) -> None:
        self.statuses[("app", "install")] = 1
        status, out, _ = self.bosun_init("--recommended")
        self.assertEqual(status, 0)
        self.assertEqual(self.backups(), [])
        self.assertNotIn("backed up", out)
        env = init_plan.parse_env((self.config / "bosun.env").read_text())
        self.assertEqual(env["BOSUN_MENU_APP"], "0")

    def refused_again(self, console: str) -> dict[str, str]:
        """A first run that set the app up (both settings on), <console> set by hand, then a re-run whose
        install is refused (the app is gone, say): the config as that leaves it."""
        self.bosun_init("--recommended")
        env = self.config / "bosun.env"
        env.write_text(
            env.read_text().replace('BOSUN_CONSOLE_ALWAYS="1"', f'BOSUN_CONSOLE_ALWAYS="{console}"')
        )
        self.statuses[("app", "install")] = 1
        self.reloads.clear()
        status, _, _ = self.bosun_init("--recommended")
        self.assertEqual(status, 0)
        return init_plan.parse_env(env.read_text())

    def test_a_refused_install_restores_the_console_setting_it_found_not_a_flat_off(self) -> None:
        """BOSUN_CONSOLE_ALWAYS goes back to what it was before this run, so a hand-set 1 survives."""
        kept = self.refused_again("1")
        self.assertEqual((kept["BOSUN_MENU_APP"], kept["BOSUN_CONSOLE_ALWAYS"]), ("0", "1"))

    def test_a_refused_install_restores_a_console_setting_that_was_off(self) -> None:
        off = self.refused_again("0")
        self.assertEqual((off["BOSUN_MENU_APP"], off["BOSUN_CONSOLE_ALWAYS"]), ("0", "0"))

    def test_the_first_run_that_is_refused_finds_no_console_setting_so_restores_off(self) -> None:
        self.statuses[("app", "install")] = 1
        self.bosun_init("--recommended")
        env = init_plan.parse_env((self.config / "bosun.env").read_text())
        self.assertEqual((env["BOSUN_MENU_APP"], env["BOSUN_CONSOLE_ALWAYS"]), ("0", "0"))

    def test_a_refused_install_has_the_jobs_follow_the_config_again(self) -> None:
        """install.sh loaded the console job while the config said 1: the jobs are reloaded from the config
        now, which unloads one no longer wanted (the shell's reload_changed_jobs, as install.sh runs it)."""
        self.statuses[("app", "install")] = 1
        self.bosun_init("--recommended")
        [script] = self.reloads
        self.assertIn("load_config", script)
        self.assertTrue(script.rstrip().endswith("reload_changed_jobs"))
        self.reloads.clear()
        self.statuses.clear()
        self.bosun_init("--answers", self.answers_file(menu_app=True))  # installed this time
        self.assertEqual(self.reloads, [])  # the jobs are left as install.sh made them

    def test_a_refused_install_whose_jobs_could_not_be_reloaded_says_so_in_one_line(self) -> None:
        self.statuses[("app", "install")] = 1
        self.reload_status = 1
        status, out, _ = self.bosun_init("--recommended")
        self.assertEqual(status, 0)  # init goes on: bosun does not need the app
        [line] = [line for line in out.splitlines() if "could not be reloaded" in line]
        self.assertIn("install.sh", line)
        self.reload_status = 0
        self.statuses.clear()
        _status, out, _ = self.bosun_init("--recommended")
        self.assertNotIn("could not be reloaded", out)

    def test_the_write_back_keeps_init_s_backup_of_bosun_env(self) -> None:
        """A .pre-init- copy of the file as it was before the write-back, as init's other writes make, where
        the run itself left the file as it was (so made none)."""
        self.bosun_init("--recommended")  # a new file: nothing to back up
        self.assertEqual(self.backups(), [])
        env = self.config / "bosun.env"
        before = env.read_text()
        self.statuses[("app", "install")] = 1
        self.bosun_init("--recommended")  # the config says yes, the app is not there: refused, written back
        [backup] = [b for b in self.backups() if b.startswith("bosun.env.")]
        self.assertEqual((self.config / backup).read_text(), before)
        self.assertEqual(init_plan.parse_env(env.read_text())["BOSUN_MENU_APP"], "0")

    def test_a_run_that_changed_bosun_env_keeps_the_copy_of_what_it_found_not_of_its_own_write(self) -> None:
        self.bosun_init("--recommended")
        env = self.config / "bosun.env"
        original = env.read_text().replace('BOSUN_START_TIME="08:00"', 'BOSUN_START_TIME="07:00"')
        env.write_text(original)
        self.statuses[("app", "install")] = 1
        self.bosun_init(
            "--answers", self.answers_file(start="08:00")
        )  # moves the start, then the refusal: two writes
        self.assertIn('BOSUN_START_TIME="08:00"', env.read_text())
        copies = [b for b in self.backups() if b.startswith("bosun.env.")]
        self.assertEqual([(self.config / copy).read_text() for copy in copies], [original])

    def test_a_refused_update_of_an_app_that_is_there_leaves_the_config_alone(self) -> None:
        (self.home / "Applications" / "bosun.app").mkdir(parents=True)
        self.statuses[("app", "update")] = 1
        status, out, _ = self.bosun_init("--recommended")
        self.assertEqual(status, 0)
        env = init_plan.parse_env((self.config / "bosun.env").read_text())
        self.assertEqual((env["BOSUN_MENU_APP"], env["BOSUN_CONSOLE_ALWAYS"]), ("1", "1"))
        self.assertIn("bosun app update", out)
        self.assertEqual(self.app_calls(), [["bosun", "app", "update"], ["bosun", "app", "login", "on"]])

    def test_a_refused_app_install_is_a_line_and_init_still_succeeds(self) -> None:
        """No Team ID yet, no network: `bosun app install` says why on its own, and init says how to add the
        app later; Open at Login is not turned on for an app that is not there."""
        self.statuses[("app", "install")] = 1
        status, out, _ = self.bosun_init("--recommended")
        self.assertEqual(status, 0)
        self.assertEqual(self.app_calls(), [["bosun", "app", "install"]])
        self.assertIn("bosun.app was not added", out)
        self.assertIn("bosun app install", out)
        self.assertIn("bosun is set up", out)

    def test_a_login_job_that_cannot_be_made_is_a_line_too(self) -> None:
        self.statuses[("app", "login")] = 1
        status, out, _ = self.bosun_init("--recommended")
        self.assertEqual(status, 0)
        self.assertIn("Open at Login was not turned on", out)
        self.assertIn("bosun app login on", out)

    def test_a_failed_install_sh_adds_no_app(self) -> None:
        self.install_status = 1
        status, _, _ = self.bosun_init("--recommended")
        self.assertEqual(status, init.EXIT_BLOCKED)
        self.assertEqual(self.app_calls(), [])


class ClosingTest(unittest.TestCase):
    """The run's last words fit Terminal.app's 80 columns: the sentence after "bosun is set up and running."
    goes on a line of its own when both would not fit one, never broken by the terminal."""

    ANSI = re.compile(r"\x1b\[[0-9;]*m")

    def said(self, days: str, started: bool) -> list[str]:
        answers = init_plan.Answers(days=days, start="07:15")
        return self.ANSI.sub("", init.closing(answers, started)).splitlines()

    def test_each_line_fits_and_the_sentence_is_whole(self) -> None:
        for days in ("MTWRF", "MTWRFSU", "MTWRFU"):
            for started in (True, False):
                with self.subTest(days=days, started=started):
                    lines = self.said(days, started)
                    self.assertTrue(all(len(line) <= init_plan.LINE_WIDTH for line in lines), lines)
                    when = f"at 07:15 on {init_plan.describe_days(days)}."
                    self.assertTrue(any(line.endswith(when) for line in lines), lines)

    def test_one_line_when_it_fits_else_the_sentence_on_the_next(self) -> None:
        self.assertIn("bosun is set up. It starts by itself at 07:15 on Mon-Fri.", self.said("MTWRF", False))
        self.assertIn("bosun is set up and running.", self.said("MTWRFSU", True))
        self.assertIn("From now on it starts by itself at 07:15 on Mon-Sun.", self.said("MTWRFSU", True))


if __name__ == "__main__":
    unittest.main()
