"""lib/agy_state.py's screen readers, over captures of real Antigravity CLI (agy) 1.5.5 in
tests/fixtures/agy/screens/ (`.ansi` as `tmux capture-pane -e` gives them, `.txt` plain), and those of 1.5.13
(`*-1.5.13`: the sign-in screen with no login, the rest from a session; 2026-11-20)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import agent_files
import agy_index
import agy_state
import prompt_bridge
import run_locked
from screen_text import SGR


SCREENS = Path(__file__).resolve().parents[1] / "fixtures" / "agy" / "screens"


def ansi(name: str) -> list[str]:
    """The lines of a capture with its escape sequences, as `typed` gets them."""
    return (SCREENS / f"{name}.ansi").read_text(encoding="utf-8").splitlines()


def plain(name: str) -> str:
    """A capture without escape sequences, as `question` gets it."""
    if (SCREENS / f"{name}.txt").exists():
        return (SCREENS / f"{name}.txt").read_text(encoding="utf-8")
    return SGR.sub("", "\n".join(ansi(name)))


class TypedTextTest(unittest.TestCase):
    def test_empty_box(self) -> None:
        self.assertEqual(agy_state.agy_typed_text(ansi("idle")), "")

    def test_text_in_the_box_over_two_lines(self) -> None:
        self.assertEqual(
            agy_state.agy_typed_text(ansi("typed")),
            "Remember the word PELICAN for later.\nReply with just the word noted.",
        )

    def test_the_last_box_is_the_one_not_a_message_in_the_history(self) -> None:
        self.assertEqual(agy_state.agy_typed_text(ansi("busy")), "")

    def test_a_footer_hint_is_not_typed_text(self) -> None:
        self.assertEqual(agy_state.agy_typed_text(ansi("task")), "")

    def test_no_box(self) -> None:
        self.assertIsNone(agy_state.agy_typed_text(["no box here", "> not between rules"]))

    def test_a_box_no_rule_closes_is_no_box(self) -> None:
        rule = "\x1b[90m" + "\u2500" * 40
        self.assertIsNone(agy_state.agy_typed_text([rule, "> old", "reply"]))
        self.assertIsNone(agy_state.agy_typed_text([rule, "> old", rule]))
        self.assertEqual(agy_state.agy_typed_text([rule, "> old", rule, "? for shortcuts"]), "old")

    def test_no_box_on_a_dialog_or_the_trust_and_sign_in_screens(self) -> None:
        for name in ("dialog", "trust", "sign-in", "sign-in-1.5.13"):
            with self.subTest(name):
                self.assertIsNone(agy_state.agy_typed_text(ansi(name)))

    def test_plain_capture_of_an_empty_box(self) -> None:
        self.assertEqual(agy_state.agy_typed_text(plain("cancelled").splitlines()), "")


class QuestionTest(unittest.TestCase):
    def test_dialog_trust_and_sign_in_are_questions(self) -> None:
        for name in ("dialog", "trust", "sign-in", "sign-in-1.5.13"):
            with self.subTest(name):
                self.assertTrue(agy_state.agy_question(plain(name)))

    def test_a_capture_with_escapes_is_read_as_the_text_it_draws(self) -> None:
        for name in ("dialog", "trust", "sign-in", "sign-in-1.5.13"):
            with self.subTest(name):
                self.assertTrue(agy_state.agy_question("\n".join(ansi(name))))
        self.assertEqual(agy_state.screen_status("\n".join(ansi("dialog"))), "waiting")
        self.assertEqual(agy_state.screen_status("\n".join(ansi("sign-in-1.5.13"))), "waiting")

    def test_other_screens_are_not(self) -> None:
        for name in ("idle", "typed", "busy", "queued", "task", "cancelled"):
            with self.subTest(name):
                self.assertFalse(agy_state.agy_question(plain(name)))


class Screens1513Test(unittest.TestCase):
    """agy 1.5.13's screens (2026-11-20, a simulated bosun window, masked): it draws the idle footer and the
    box's placeholder in a 256-colour grey, which the footer's reading must keep and the box's must drop."""

    def test_each_capture(self) -> None:
        expected = {
            "idle": ("idle", ""),  # the placeholder "Auto mode: ..." is no typed text
            "idle-after-turn": ("idle", ""),
            "busy": (None, ""),
            "cancelled": ("idle", ""),  # Esc: Interrupted, and no hook
            "task": ("shell", ""),
            "typed": (None, "Remember the word PELICAN for later."),
            "queued": (None, ""),
            "dialog": ("waiting", None),
            "other-conversation": ("idle", ""),  # bosun's guard stopped the turn
        }
        for name, (status, typed) in expected.items():
            with self.subTest(name):
                capture = "\n".join(ansi(f"{name}-1.5.13"))
                self.assertEqual(agy_state.screen_status(capture), status)
                self.assertEqual(agy_state.agy_typed_text(capture.splitlines()), typed)


class Screens161Test(unittest.TestCase):
    """agy 1.6.1's empty box (2026-12-21, a real window in the Solarized dark scheme, its last rows only): it
    draws in true colour, its placeholder and footer in Solarized's faint 131;148;150, which is no grey,
    under a banner ("Introducing ... esc to dismiss") above the box's rule."""

    FAINT = "\x1b[38;2;131;148;150m"

    def screen(self) -> list[str]:
        return ansi("idle-1.6.1")

    def test_the_placeholder_is_no_typed_text_and_the_banner_changes_nothing(self) -> None:
        capture = "\n".join(self.screen())
        self.assertEqual(agy_state.agy_typed_text(self.screen()), "")
        self.assertEqual(agy_state.screen_status(capture), "idle")
        self.assertFalse(agy_state.agy_question(capture))

    def test_in_another_colour_scheme_too(self) -> None:
        other = [line.replace(self.FAINT, "\x1b[38;2;101;123;131m") for line in self.screen()]
        self.assertEqual(agy_state.agy_typed_text(other), "")

    def with_box(self, box: str) -> list[str]:
        lines = self.screen()
        index = next(i for i, line in enumerate(lines) if "Auto mode" in line)
        return [*lines[:index], box, *lines[index + 1 :]]

    def test_text_in_another_colour_is_typed_text(self) -> None:
        mark = "\x1b[38;2;38;139;210m>\x1b[39m "
        for box in (f"{mark}fix the build", f"{mark}\x1b[38;2;238;232;213mfix the build\x1b[39m"):
            with self.subTest(box):
                self.assertEqual(agy_state.agy_typed_text(self.with_box(box)), "fix the build")
        mixed = f"{mark}{self.FAINT}Auto mode\x1b[39m and more"
        self.assertEqual(agy_state.agy_typed_text(self.with_box(mixed)), "Auto mode and more")

    def test_faint_text_with_the_hint_blanked_is_typed_text(self) -> None:
        lines = self.screen()
        lines[-1] = lines[-1].replace("? for shortcuts", " " * 15)
        placeholder = "Auto mode: edits & safe commands auto-approved (shift+tab to cycle)"
        self.assertEqual(agy_state.agy_typed_text(lines), placeholder)

    def test_the_live_run_on_a_key_in_the_default_colours(self) -> None:
        # tests/sandbox.sh mac live agy, BOSUN_SANDBOX_AGY_ONLY=screens (2026-12-21): agy's default mode, as
        # on a Gemini key (no `auto ·` in the footer, no placeholder), text typed in the default colour
        expected = {"idle-after-turn": ("idle", ""), "typed": (None, "typed words never sent")}
        for name, (status, typed) in expected.items():
            with self.subTest(name):
                capture = "\n".join(ansi(f"{name}-1.6.1"))
                self.assertEqual(agy_state.screen_status(capture), status)
                self.assertEqual(agy_state.agy_typed_text(capture.splitlines()), typed)

    def test_a_footer_with_no_colour_reads_the_box_as_before(self) -> None:
        lines = self.screen()
        lines[-1] = SGR.sub("", lines[-1])
        placeholder = "Auto mode: edits & safe commands auto-approved (shift+tab to cycle)"
        self.assertEqual(agy_state.agy_typed_text(lines), placeholder)


class ScreenStatusTest(unittest.TestCase):
    def test_each_capture(self) -> None:
        expected = {
            "idle": "idle",
            "typed": None,
            "busy": None,
            "dialog": "waiting",
            "queued": None,
            "task": "shell",
            "cancelled": "idle",
        }
        for name, status in expected.items():
            with self.subTest(name):
                self.assertEqual(agy_state.screen_status(plain(name)), status)

    def test_a_capture_with_escapes_reads_the_same(self) -> None:
        self.assertEqual(agy_state.screen_status("\n".join(ansi("idle"))), "idle")
        self.assertIsNone(agy_state.screen_status("\n".join(ansi("typed"))))

    def test_no_box_is_no_status(self) -> None:
        self.assertIsNone(agy_state.screen_status("starting up\n"))
        self.assertIsNone(agy_state.screen_status(""))


class ScreenTest(unittest.TestCase):
    def test_the_readers_agy_hands_out(self) -> None:
        self.assertIs(agy_state.SCREEN.typed, agy_state.agy_typed_text)
        self.assertIs(agy_state.SCREEN.question, agy_state.agy_question)
        self.assertIs(agy_state.SCREEN.rejected, agent_files.never_rejects)


SOCKET = "/private/tmp/tmux-501/bosun"


def command_of(name: str, *flags: str, agy: str = "/opt/bin/agy") -> str:
    """What `ps -ww -o command=` prints for an agy window: its command line, with the launch's flags first."""
    return f"{agy} --log-file /state/logs/agy-{name}.log {' '.join(flags)}".rstrip()


class AdapterCase(unittest.TestCase):
    """A scratch conversations folder and state folder, with ps and tmux faked."""

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.cli_home = self.root / "antigravity-cli"
        self.state = self.root / "state"
        (self.cli_home / "conversations").mkdir(parents=True)
        self.processes: dict[int, str] = {}
        self.screens: dict[str, str | None] = {}
        self.captured: list[tuple[str, str]] = []
        self.clock = 1_700_000_000_000
        patches = (
            mock.patch.object(agy_state, "CLI_HOME", self.cli_home),
            mock.patch.object(agy_state, "HOME", self.root),
            mock.patch.object(agy_state, "process_table", self.process_table),
            mock.patch.object(agy_state, "process_command", self.process_command),
            mock.patch.object(agy_state, "capture_pane", self.capture_pane),
            mock.patch.object(agy_state, "now_ms", lambda: self.clock),
            mock.patch.dict(os.environ, {"BOSUN_STATE_DIR": str(self.state)}),
        )
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop(agy_state.BIN_KEY, None)

    def process_table(self) -> list[tuple[int, str]]:
        return list(self.processes.items())

    def process_command(self, pid: int | str) -> str:
        return self.processes.get(int(pid), "")

    def capture_pane(self, socket: str, pane: str) -> str | None:
        self.captured.append((socket, pane))
        return self.screens.get(pane)

    def conversation(self, conversation_id: str) -> None:
        (self.cli_home / "conversations" / f"{conversation_id}.db").write_text("")

    def window(self, pid: int, name: str, status: str | None, *flags: str, pane: str | None = None) -> None:
        """A running agy window <name>, its status file saying <status> (None: no status file yet)."""
        self.processes[pid] = command_of(name, *flags)
        if status is not None:  # the launch wrote the pane and the socket, the hooks the rest
            agy_state.write_status(
                name,
                status=status,
                statusUpdatedAt=1000,
                conversationId=f"id-{name}",
                version="1.5.5",
                pane=pane or f"%{pid}",
                socket=SOCKET,
            )


class ResolveTest(AdapterCase):
    def test_resolve_needs_the_conversation_on_disk(self) -> None:
        workdir = str(self.root)
        agy_state.remember("repo-a", "abc123", workdir)
        self.assertIsNone(agy_state.resolve(workdir, "repo-a"))
        self.conversation("abc123")
        self.assertEqual(agy_state.resolve(workdir, "repo-a"), "abc123")
        self.assertIsNone(agy_state.resolve("/elsewhere", "repo-a"))
        self.assertIsNone(agy_state.resolve(workdir, "unknown"))
        self.assertEqual(agy_state.known_names()["repo-a"]["id"], "abc123")


PERSON = "00000000-0000-4000-8000-0000000000a1"
HELPER = "00000000-0000-4000-8000-0000000000b2"


class WhoseTest(AdapterCase):
    def test_a_person_s_conversation_by_agy_s_index(self) -> None:
        self.conversation(PERSON)
        agy_index.add_row(self.cli_home, PERSON, (str(self.root),), title="Invoice exporter plan")
        self.assertEqual(agy_state.whose_conversation(PERSON).whose, agent_files.Whose.PERSON)

    def test_a_subagent_s_conversation_is_a_helper_s(self) -> None:
        for fields in ({"parent": PERSON, "depth": 1, "agent": "research"}, {"agent": "self"}, {"depth": 2}):
            with self.subTest(fields=fields):
                self.conversation(HELPER)
                agy_index.add_row(self.cli_home, HELPER, (str(self.root),), **fields)
                answer = agy_state.whose_conversation(HELPER)
                self.assertEqual(answer.whose, agent_files.Whose.HELPER)
                self.assertIn("subagent", answer.what)
                (self.cli_home / "conversation_summaries.db").unlink()

    def test_without_a_row_or_an_index_it_is_not_known(self) -> None:
        self.conversation(PERSON)
        answer = agy_state.whose_conversation(PERSON)
        self.assertEqual(answer.whose, agent_files.Whose.UNSUPPORTED)
        self.assertIn("conversation_summaries.db", answer.what)
        agy_index.add_row(self.cli_home, HELPER)
        self.assertEqual(agy_state.whose_conversation(PERSON).whose, agent_files.Whose.UNSUPPORTED)

    def test_an_index_that_cannot_be_read_is_not_known(self) -> None:
        self.conversation(PERSON)
        (self.cli_home / "conversation_summaries.db").write_text("not a database")
        answer = agy_state.whose_conversation(PERSON)
        self.assertEqual(answer.whose, agent_files.Whose.UNSUPPORTED)
        self.assertIn("could not be read", answer.what)

    def test_missing_without_its_file(self) -> None:
        agy_index.add_row(self.cli_home, PERSON, (str(self.root),))
        for missing in (PERSON, "", "../conversations/abc123"):
            with self.subTest(conversation=missing):
                self.assertEqual(agy_state.whose_conversation(missing).whose, agent_files.Whose.MISSING)

    def test_the_index_is_never_written(self) -> None:
        self.conversation(PERSON)
        agy_index.add_row(self.cli_home, PERSON, (str(self.root),))
        index = self.cli_home / "conversation_summaries.db"
        before = sorted(
            (path.name, path.stat().st_mtime_ns, path.stat().st_size) for path in self.cli_home.iterdir()
        )
        index.chmod(0o444)
        self.addCleanup(index.chmod, 0o644)
        agy_state.find_conversation(PERSON)
        after = sorted(
            (path.name, path.stat().st_mtime_ns, path.stat().st_size) for path in self.cli_home.iterdir()
        )
        self.assertEqual(after, before)


class AdoptTest(AdapterCase):
    def found(self, conversation_id: str = PERSON) -> agent_files.Found:
        with mock.patch.object(agy_state, "holders_of", lambda path: self.holders.get(path.name, ())):
            return agy_state.find_conversation(conversation_id)

    def setUp(self) -> None:
        super().setUp()
        self.holders: dict[str, tuple[int, ...] | None] = {}
        self.conversation(PERSON)

    def test_its_folder_is_the_first_of_its_workspace(self) -> None:
        second = self.root / "two words"
        agy_index.add_row(self.cli_home, PERSON, (str(self.root), str(second)), title="Plan")
        found = self.found()
        self.assertEqual(found.conversation.whose, agent_files.Whose.PERSON)
        self.assertEqual(found.folder, str(self.root))
        self.assertEqual(found.file, str(self.cli_home / "conversations" / f"{PERSON}.db"))
        self.assertEqual(found.holders, ())
        self.assertEqual(found.problem, "")
        self.assertTrue(found.close)
        self.assertTrue(any("Plan" in note for note in found.notes))
        self.assertTrue(any(str(second) in note for note in found.notes))

    def test_a_folder_with_spaces_comes_back_as_a_path(self) -> None:
        folder = self.root / "two words"
        agy_index.add_row(self.cli_home, PERSON, (str(folder),))
        self.assertEqual(self.found().folder, str(folder))

    def test_holders_of_its_file_and_its_presence_lock(self) -> None:
        agy_index.add_row(self.cli_home, PERSON, (str(self.root),))
        lock = self.cli_home / "presence" / f"{PERSON}.lock"
        lock.parent.mkdir()
        lock.write_text("")
        self.holders = {f"{PERSON}.lock": (41,), f"{PERSON}.db": (40,)}
        self.assertEqual(self.found().holders, (40, 41))
        self.holders = {f"{PERSON}.lock": None}
        self.assertIsNone(self.found().holders)

    def test_without_a_row_it_has_no_folder(self) -> None:
        found = self.found()
        self.assertEqual(found.conversation.whose, agent_files.Whose.UNSUPPORTED)
        self.assertEqual(found.folder, "")

    def test_a_missing_one_has_nothing_else(self) -> None:
        self.assertEqual(
            self.found(HELPER), agent_files.Found(agent_files.Conversation(agent_files.Whose.MISSING))
        )

    def test_claim_records_it_by_name_in_its_folder(self) -> None:
        agy_state.claim("repo-a", "repo-a", PERSON, str(self.root))
        self.assertEqual(agy_state.known_names()["repo-a"], {"id": PERSON, "cwd": str(self.root.resolve())})
        self.assertEqual(agy_state.resolve(str(self.root), "repo-a"), PERSON)

    def test_claim_waits_for_the_lock_and_then_refuses(self) -> None:
        with mock.patch.object(run_locked, "lock", lambda _fd, _wait: False):
            with self.assertRaises(TimeoutError):
                agy_state.claim("repo-a", "repo-a", PERSON, str(self.root))
            with self.assertRaises(TimeoutError):
                agy_state.unclaim("repo-a", PERSON)
            self.assertFalse(agy_state.remember("repo-b", PERSON, str(self.root)))  # a hook writes anyway
        self.assertEqual(list(agy_state.known_names()), ["repo-b"])

    def test_its_table_is_read_and_an_entry_taken_out_only_by_its_id(self) -> None:
        agy_state.remember("repo-a", "abc123", str(self.root))
        self.assertEqual(
            agy_state.on_record("repo-a"), agent_files.Recorded("abc123", str(self.root.resolve()))
        )
        self.assertFalse(agy_state.unclaim("repo-a", "def456"))
        self.assertTrue(agy_state.unclaim("repo-a", "abc123"))
        self.assertIsNone(agy_state.on_record("repo-a"))

    def test_names_of_and_restore(self) -> None:
        agy_state.remember("repo-a", "abc123", str(self.root))
        self.assertEqual(agy_state.names_of("abc123"), ("repo-a",))
        entry = dict(agy_state.known_names()["repo-a"])
        agy_state.unclaim("repo-a", "abc123")
        agy_state.restore("repo-a", entry)
        self.assertEqual(agy_state.known_names()["repo-a"], entry)


class RecordTest(AdapterCase):
    def test_record_comes_from_the_status_file(self) -> None:
        self.window(11, "repo-a", "idle")
        agy_state.remember("repo-a", "id-repo-a", "/work/a")
        self.assertEqual(
            agy_state.record(11),
            {
                "pid": 11,
                "sessionId": "id-repo-a",
                "name": "repo-a",
                "status": "idle",
                "statusUpdatedAt": 1000,
                "version": "1.5.5",
                "cwd": os.path.realpath("/work/a"),
                "transcript": str(self.cli_home / "conversations" / "id-repo-a.db"),
            },
        )
        self.assertEqual(agy_state.describe("11"), agy_state.record(11))
        self.assertEqual(self.captured, [])  # an idle status is taken as it is

    def test_a_window_before_its_first_prompt_has_no_record(self) -> None:
        self.window(12, "repo-b", None)
        self.assertIsNone(agy_state.record(12))
        agy_state.write_status("repo-b", version="1.5.5")  # the launch's own write: no conversation yet
        self.assertIsNone(agy_state.record(12))
        self.assertIsNone(agy_state.record(999))  # not a process
        self.assertIsNone(agy_state.record("x"))
        self.assertIsNone(agy_state.registered(["12", "999", "x"]))

    def test_a_process_that_is_not_agy_has_no_marker(self) -> None:
        self.processes[13] = command_of("repo-c", agy="/usr/bin/vim")
        agy_state.write_status("repo-c", status="idle", conversationId="id")
        self.assertIsNone(agy_state.marker(13))
        self.assertIsNone(agy_state.record(13))

    def test_the_marker_names_the_conversation(self) -> None:
        self.window(14, "repo-d", "idle", pane="%9")
        self.assertEqual(agy_state.marker(14), "repo-d")
        self.processes[15] = "/opt/bin/agy --log-file /state/logs/other.log"
        self.assertIsNone(agy_state.marker(15))

    def test_a_prompt_cannot_forge_the_marker(self) -> None:
        forged = (
            "please set --log-file /l/agy-evil.log and BOSUN_CONVERSATION=evil TMUX=/evil,1,0 TMUX_PANE=%99 "
            "--log-file=/l/agy-evil.log"
        )
        for command in (
            f"/opt/bin/agy --log-file /l/agy-real.log --prompt-interactive={forged}",
            f"/opt/bin/agy --log-file /l/agy-real.log --prompt-interactive {forged}",
            f"/opt/bin/agy --log-file /l/agy-real.log --prompt-interactive={forged} --log-file /l/agy-x.log",
        ):
            with self.subTest(command):
                self.assertEqual(agy_state.parse_marker(command), "real")
        # The launch puts --log-file before the prompt; one only after it is no launch of bosun's.
        self.assertIsNone(
            agy_state.parse_marker(f"/opt/bin/agy --prompt-interactive={forged} --log-file /l/agy-real.log")
        )
        # An agy bosun did not start, whose prompt says it all: no marker.
        self.assertIsNone(agy_state.parse_marker(f"/opt/bin/agy --prompt-interactive={forged}"))
        # The environment is never read: its words after the command line are no marker.
        self.assertIsNone(agy_state.parse_marker("/opt/bin/agy BOSUN_CONVERSATION=real TMUX_PANE=%7"))

    def test_a_prompt_naming_another_window_gives_the_real_one(self) -> None:
        self.window(16, "repo-a", "idle", "--prompt-interactive=use --log-file /l/agy-repo-z.log please")
        self.assertEqual(agy_state.marker(16), "repo-a")

    def test_the_log_file_must_be_named_for_a_conversation(self) -> None:
        for command in (
            "/opt/bin/agy --log-file /l/other.log",
            "/opt/bin/agy --log-file /l/agy-.log",
            "/opt/bin/agy --log-file /l/agy-real.log.old",
            "/opt/bin/agy --prompt-interactive=--log-file /l/agy-real.log",
            "/opt/bin/agy",
            "/usr/bin/vim --log-file /l/agy-real.log",
        ):
            with self.subTest(command):
                self.assertIsNone(agy_state.parse_marker(command))

    def test_the_last_log_file_before_the_prompt_is_the_launch_own(self) -> None:
        command = (
            "/opt/bin/agy --log-file /mine/agy-mine.log --log-file /l/agy-real.log --prompt-interactive=x"
        )
        self.assertEqual(agy_state.parse_marker(command), "real")

    def test_a_log_folder_path_is_not_mis_split(self) -> None:
        for folder in ("/state/--log-file/logs", "/state/x--log-file y/logs", "/state/agy-real.log/logs"):
            command = f"/opt/bin/agy --log-file {folder}/agy-real.log"
            with self.subTest(folder):
                found = agy_state.parse_marker(command)
                if " " in folder:  # a space in the folder cuts the value there: no marker, never another one
                    self.assertIsNone(found)
                else:
                    self.assertEqual(found, "real")
        # the flag inside a longer word is not the flag
        self.assertEqual(agy_state.LOG_FILE.findall("/opt/bin/agy --x/--log-file /l/agy-real.log"), [])
        self.assertEqual(agy_state.LOG_FILE.findall("/opt/bin/agy a--log-file=/l/agy-real.log"), [])

    def test_the_flags_of_the_launch_come_before_a_prompt(self) -> None:
        command = command_of("repo-a", "--model", "pro-3", "--prompt-interactive=use --model evil")
        self.processes[17] = command
        self.assertEqual(agy_state.launch_settings("17").model, "pro-3")

    def test_two_windows_in_one_repo_keep_their_own_status(self) -> None:
        self.window(21, "repo-a", "idle")
        self.window(22, "repo-a-review", "busy")
        statuses = {entry["name"]: entry["status"] for entry in agy_state.running()}
        self.assertEqual(statuses, {"repo-a": "idle", "repo-a-review": "busy"})
        self.assertEqual(agy_state.live_status("repo-a-review"), "busy")
        self.assertEqual(agy_state.live_pid("id-repo-a"), 21)
        self.assertEqual(agy_state.live_pid("id-repo-a-review"), 22)
        self.assertIsNone(agy_state.live_pid("nobody"))
        self.assertEqual(agy_state.registered(["999", "22"]), "22")

    def test_a_window_of_the_same_name_under_another_bosun_is_not_this_one(self) -> None:
        self.processes[23] = "/opt/bin/agy --log-file /elsewhere/logs/agy-repo-a.log"
        agy_state.launched("repo-a", "1.5.5", "", "", "/work/a", "conv-9", "/state/logs/agy-repo-a.log")
        self.assertIsNone(agy_state.marker(23))
        self.assertIsNone(agy_state.record(23))
        self.assertIsNone(agy_state.live_pid("conv-9"))  # so nothing keeps the window from starting again
        self.assertIsNone(agy_state.live_status("repo-a"))
        self.processes[24] = command_of("repo-a")
        self.assertEqual(agy_state.marker(24), "repo-a")
        self.assertEqual(agy_state.live_pid("conv-9"), 24)

    def test_a_window_launched_before_the_log_file_was_written_down_goes_by_its_name(self) -> None:
        self.processes[25] = command_of("repo-a")
        agy_state.launched("repo-a", "1.5.5", "", "", "/work/a", "conv-9")
        self.assertNotIn("log", agy_state.read_status("repo-a"))
        self.assertEqual(agy_state.live_pid("conv-9"), 25)

    def test_running_skips_what_is_not_an_agy_window(self) -> None:
        self.window(31, "repo-a", "idle")
        self.processes[32] = "/usr/bin/vim notes.txt"
        self.processes[33] = "/opt/bin/agy --version"
        self.assertEqual([entry["pid"] for entry in agy_state.running()], [31])


class BusyWindowTest(AdapterCase):
    def test_a_busy_window_whose_screen_is_idle_is_idle(self) -> None:
        self.window(41, "repo-a", "busy")
        self.screens["%41"] = plain("cancelled")
        self.clock = 1_700_000_005_000
        entry = agy_state.record(41)
        assert entry is not None
        self.assertEqual((entry["status"], entry["statusUpdatedAt"]), ("idle", 1_700_000_005_000))
        self.assertEqual(self.captured, [(SOCKET, "%41")])
        stored = agy_state.read_status("repo-a")
        self.assertEqual((stored["status"], stored["statusUpdatedAt"]), ("idle", 1_700_000_005_000))
        self.assertEqual(stored["conversationId"], "id-repo-a")  # what hooks wrote stays
        self.assertEqual(stored["version"], "1.5.5")

    def test_a_hook_that_wrote_meanwhile_is_not_overwritten_by_the_screen(self) -> None:
        self.window(47, "repo-a", "busy")
        screen = plain("cancelled")

        def hook_writes_during_the_capture(socket: str, pane: str) -> str:
            agy_state.write_status("repo-a", status="busy", statusUpdatedAt=2000)  # the next turn began
            return screen

        with mock.patch.object(agy_state, "capture_pane", hook_writes_during_the_capture):
            entry = agy_state.record(47)
        assert entry is not None
        self.assertEqual((entry["status"], entry["statusUpdatedAt"]), ("busy", 2000))
        stored = agy_state.read_status("repo-a")
        self.assertEqual((stored["status"], stored["statusUpdatedAt"]), ("busy", 2000))

    def test_the_write_is_decided_on_the_file_as_read(self) -> None:
        agy_state.write_status("repo-a", status="busy", statusUpdatedAt=1000, conversationId="x")
        done = agy_state.write_status_if_unchanged("repo-a", 1000, status="idle", statusUpdatedAt=5)
        self.assertEqual(done, {"status": "idle", "statusUpdatedAt": 5, "conversationId": "x"})
        self.assertEqual(agy_state.read_status("repo-a"), done)
        again = agy_state.write_status_if_unchanged("repo-a", 1000, status="shell", statusUpdatedAt=9)
        self.assertEqual(again, done)  # it was not 1000 any more: returned as it is, not written
        self.assertEqual(agy_state.read_status("repo-a"), done)

    def test_a_background_task_on_the_screen_is_shell(self) -> None:
        self.window(42, "repo-a", "busy")
        self.screens["%42"] = plain("task")
        entry = agy_state.record(42)
        assert entry is not None
        self.assertEqual(entry["status"], "shell")
        self.assertEqual(agy_state.read_status("repo-a")["status"], "shell")

    def test_a_busy_window_at_a_dialog_is_waiting(self) -> None:
        self.window(43, "repo-a", "busy")
        self.screens["%43"] = plain("dialog")
        entry = agy_state.record(43)
        assert entry is not None
        self.assertEqual(entry["status"], "waiting")
        stored = agy_state.read_status("repo-a")
        # not written: the next look reads the screen again
        self.assertEqual((stored["status"], stored["statusUpdatedAt"]), ("busy", 1000))

    def test_each_dialog_of_one_model_call_has_its_own_time(self) -> None:
        """Two commands of one model call that agy asks about: no PreInvocation between them, so the busy
        stamp is the same, and the PreToolUse hook's askedAt tells the two waits apart (an ask id each)."""
        self.window(43, "repo-a", "busy")
        self.screens["%43"] = plain("dialog")
        agy_state.write_status("repo-a", askedAt=2000)
        first = agy_state.record(43)
        again = agy_state.record(43)
        agy_state.write_status("repo-a", askedAt=3000)
        second = agy_state.record(43)
        assert first and again and second
        self.assertEqual([r["statusUpdatedAt"] for r in (first, again, second)], [2000, 2000, 3000])
        self.assertEqual(second["status"], "waiting")
        self.assertEqual(agy_state.read_status("repo-a")["statusUpdatedAt"], 1000)  # still not written

    def test_an_older_ask_loses_to_a_newer_model_call(self) -> None:
        self.window(43, "repo-a", "busy")
        self.screens["%43"] = plain("dialog")
        agy_state.write_status("repo-a", askedAt=500)  # a command of an earlier model call
        entry = agy_state.record(43)
        assert entry is not None
        self.assertEqual(entry["statusUpdatedAt"], 1000)

    def test_a_launch_forgets_the_last_runs_ask(self) -> None:
        agy_state.write_status("repo-a", askedAt=2000, lastSaid="hello")
        agy_state.launched("repo-a", "1.5.24")
        self.assertEqual(agy_state.read_status("repo-a"), {"lastSaid": "hello", "version": "1.5.24"})

    def test_a_running_command_with_a_message_queued_is_busy(self) -> None:
        """agy's "Running command..." with my next message queued under it is a turn at work, no wait
        (task:2026-12-16/5x1t6d): nothing on it is a dialog, and no hook holds the command."""
        self.window(48, "repo-a", "busy")
        self.screens["%48"] = plain("queued")
        entry = agy_state.record(48)
        assert entry is not None
        self.assertEqual(entry["status"], "busy")
        self.assertNotIn("waitingFor", entry)

    def test_a_command_held_for_the_phone_waits_at_the_phone(self) -> None:
        """While bosun's PreToolUse hook holds a command for the phone, agy waits on the hook and its screen
        says "Running command..." though the command has not started: waiting, at the phone, since the
        hook asked; the screen is not read."""
        self.window(49, "repo-a", "busy")
        self.screens["%49"] = plain("queued")
        prompt_bridge.request(self.state, "repo-a", "call_1", "id-repo-a", "run_command", {"started": 2000})
        agy_state.write_status("repo-a", askedAt=2000, deciding={"window": "repo-a", "key": "call_1"})
        entry = agy_state.record(49)
        assert entry is not None
        self.assertEqual(
            (entry["status"], entry["statusUpdatedAt"], entry["waitingFor"]),
            ("waiting", 2000, agent_files.PHONE_HOOK),
        )
        self.assertEqual(agent_files.waits_at(entry), agent_files.PHONE_HOOK_WORDS)
        self.assertEqual(self.captured, [])
        prompt_bridge.clear(self.state, "repo-a", "call_1")  # the phone answered: the command runs
        entry = agy_state.record(49)
        assert entry is not None
        self.assertEqual(entry["status"], "busy")
        self.assertNotIn("waitingFor", entry)

    def test_a_busy_window_that_is_still_working_is_busy(self) -> None:
        self.window(44, "repo-a", "busy")
        self.screens["%44"] = plain("busy")
        entry = agy_state.record(44)
        assert entry is not None
        self.assertEqual(entry["status"], "busy")
        self.assertEqual(agy_state.read_status("repo-a")["statusUpdatedAt"], 1000)

    def test_a_busy_status_with_no_screen_stays_busy(self) -> None:
        self.window(45, "repo-a", "busy")  # the capture fails: no screen for %45
        entry = agy_state.record(45)
        assert entry is not None
        self.assertEqual(entry["status"], "busy")
        self.assertEqual(agy_state.read_status("repo-a")["status"], "busy")
        # launched outside tmux: no pane in its status file
        self.processes[46] = "/opt/bin/agy --log-file /state/logs/agy-repo-b.log"
        agy_state.write_status("repo-b", status="busy", conversationId="id-b")
        entry = agy_state.record(46)
        assert entry is not None
        self.assertEqual(entry["status"], "busy")

    def test_only_a_busy_status_reads_the_screen(self) -> None:
        for pid, status in ((51, "idle"), (52, "shell"), (53, "waiting")):
            self.window(pid, f"repo-{pid}", status)
            self.screens[f"%{pid}"] = plain("dialog")
            entry = agy_state.record(pid)
            assert entry is not None
            self.assertEqual(entry["status"], status)
        self.assertEqual(self.captured, [])


class StatusFileTest(AdapterCase):
    def test_write_merges_into_what_is_there(self) -> None:
        agy_state.write_status("repo-a", version="1.5.5")
        agy_state.write_status("repo-a", status="busy", conversationId="x", statusUpdatedAt=5)
        agy_state.write_status("repo-a", status="idle")
        self.assertEqual(
            agy_state.read_status("repo-a"),
            {"version": "1.5.5", "status": "idle", "conversationId": "x", "statusUpdatedAt": 5},
        )
        path = self.state / agy_state.STATUS_DIR / "repo-a.json"
        self.assertEqual(json.loads(path.read_text())["status"], "idle")
        self.assertEqual(agy_state.read_status("nobody"), {})

    def test_a_launch_records_its_version_and_forgets_the_last_run(self) -> None:
        agy_state.write_status(
            "repo-a", version="1.5.4", status="idle", statusUpdatedAt=7, conversationId="x", lastSaid="hi"
        )
        agy_state.launched("repo-a", "1.5.5")
        self.assertEqual(agy_state.read_status("repo-a"), {"version": "1.5.5", "lastSaid": "hi"})
        self.window(15, "repo-a", None)
        self.assertIsNone(agy_state.record(15))  # a window not yet seen starting is no session

    def test_a_resumed_launch_is_a_session_at_once_with_the_conversation_it_resumed(self) -> None:
        self.processes[16] = command_of("repo-a")
        agy_state.write_status("repo-a", status="busy", statusUpdatedAt=7, conversationId="old")
        agy_state.launched(
            "repo-a", "1.5.5", "", "", "/work/a", "conv-9"
        )  # no pane: the screen is never read
        found = agy_state.read_status("repo-a")
        self.assertEqual(
            (found["conversationId"], found["status"], found["folder"]), ("conv-9", "idle", "/work/a")
        )
        self.assertEqual(found["statusUpdatedAt"], agy_state.now_ms())
        entry = agy_state.record(16)
        assert entry is not None
        self.assertEqual((entry["sessionId"], entry["status"]), ("conv-9", "idle"))

    def test_a_new_launch_is_no_session_before_its_first_hook_even_after_a_resumed_one(self) -> None:
        self.processes[17] = command_of("repo-a")
        agy_state.launched("repo-a", "1.5.5", "", "", "/work/a", "conv-9")
        agy_state.launched("repo-a", "1.5.5", "", "", "/work/a", "")
        self.assertNotIn("conversationId", agy_state.read_status("repo-a"))
        self.assertNotIn("status", agy_state.read_status("repo-a"))
        self.assertIsNone(agy_state.record(17))

    def test_a_launch_records_its_pane_and_socket_and_replaces_the_last_ones(self) -> None:
        agy_state.launched("repo-a", "1.5.5", "%4", SOCKET)
        self.assertEqual(
            agy_state.read_status("repo-a"), {"version": "1.5.5", "pane": "%4", "socket": SOCKET}
        )
        agy_state.launched("repo-a", "1.5.5", "", "")  # outside tmux: none, never the last ones
        self.assertEqual(agy_state.read_status("repo-a"), {"version": "1.5.5"})
        agy_state.launched("repo-a", "1.5.5", "%4", "")  # a pane with no socket cannot be looked at
        self.assertEqual(agy_state.read_status("repo-a"), {"version": "1.5.5"})

    def test_a_launch_records_its_folder_and_replaces_the_last_one(self) -> None:
        agy_state.launched("repo-a", "1.5.5", "", "", "/work/a")
        self.assertEqual(agy_state.read_status("repo-a"), {"version": "1.5.5", "folder": "/work/a"})
        agy_state.launched("repo-a", "1.5.5", "%4", SOCKET, "/work/b")
        self.assertEqual(agy_state.read_status("repo-a")["folder"], "/work/b")
        agy_state.launched("repo-a", "1.5.5")
        self.assertNotIn("folder", agy_state.read_status("repo-a"))

    def test_a_launch_with_no_known_version_leaves_none(self) -> None:
        agy_state.launched("repo-b", "")
        self.assertEqual(agy_state.read_status("repo-b"), {"version": None})


class LaunchSettingsTest(AdapterCase):
    def test_launch_settings_read_the_command_line(self) -> None:
        self.window(61, "repo-a", "idle", "--model", "flash-3", "--effort", "high")
        self.assertEqual(agy_state.launch_settings("61"), agent_files.LaunchSettings("flash-3", "high", True))
        self.window(62, "repo-b", "idle", "--model=pro-3")
        self.assertEqual(agy_state.launch_settings("62"), agent_files.LaunchSettings("pro-3", None, True))
        self.processes[63] = "/opt/bin/agy --model pro-3"  # started by hand: no bosun marker
        self.assertEqual(agy_state.launch_settings("63"), agent_files.LaunchSettings("pro-3", None, False))
        self.assertEqual(agy_state.launch_settings("999"), agent_files.LaunchSettings(None, None, False))

    def test_the_command_is_the_one_the_setting_names(self) -> None:
        self.processes[64] = command_of("repo-a", agy="/opt/bin/my-agy")
        self.assertIsNone(agy_state.marker(64))
        with mock.patch.dict(os.environ, {agy_state.BIN_KEY: "/elsewhere/my-agy"}):
            self.assertEqual(agy_state.marker(64), "repo-a")


class ProcessTest(unittest.TestCase):
    """The real `ps`, on a process of this test's own."""

    def test_a_path_that_is_not_ascii_reads_the_same_without_a_locale(self) -> None:
        log = "/state/journaux-d-été/agy-repo-a.log"
        wait = "import sys; sys.stdin.read()"
        process = subprocess.Popen(
            [sys.executable, "-c", wait, "--log-file", log], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL
        )
        self.addCleanup(process.wait)
        assert process.stdin is not None
        self.addCleanup(process.stdin.close)
        with mock.patch.dict(os.environ, {"LC_ALL": "C", "LANG": "C"}):
            self.assertTrue(agy_state.process_command(process.pid).endswith(f"--log-file {log}"))
            self.assertIn(process.pid, [pid for pid, words in agy_state.process_table() if log in words])


class LoginTest(AdapterCase):
    def onboarding(self, text: str) -> None:
        (self.cli_home / "cache").mkdir(exist_ok=True)
        (self.cli_home / "cache" / "onboarding.json").write_text(text)

    def test_logged_in_needs_the_keychain_item_and_onboarding(self) -> None:
        self.onboarding('{"onboardingComplete": true}')
        with mock.patch.object(agy_state, "keychain_item", return_value=True):
            self.assertTrue(agy_state.logged_in())
        with mock.patch.object(agy_state, "keychain_item", return_value=False):
            self.assertFalse(agy_state.logged_in())
        for text in ('{"onboardingComplete": false}', "{}", "not json", "[]"):
            self.onboarding(text)
            with mock.patch.object(agy_state, "keychain_item", return_value=True):
                self.assertFalse(agy_state.logged_in(), text)
        (self.cli_home / "cache" / "onboarding.json").unlink()
        with mock.patch.object(agy_state, "keychain_item", return_value=True):
            self.assertFalse(agy_state.logged_in())

    def settings(self, text: str) -> None:
        (self.cli_home / "settings.json").write_text(text)

    def test_a_gemini_api_key_is_a_login_with_its_provider_set(self) -> None:
        key = {agy_state.API_KEY_VAR: "not-a-key"}  # pragma: allowlist secret (a made-up value)
        self.settings('{"modelProvider": "gemini", "trustedWorkspaces": []}')
        self.assertTrue(agy_state.api_key_mode(key))
        self.assertFalse(agy_state.api_key_mode({}), "the provider without the key")
        self.assertFalse(agy_state.api_key_mode({agy_state.API_KEY_VAR: ""}))
        no_sign_in = mock.patch.object(agy_state, "keychain_item", return_value=False)
        with mock.patch.dict(os.environ, key), no_sign_in:
            self.assertFalse(agy_state.logged_in(), "a key skips the sign-in, not the first-run screens")
            self.onboarding('{"onboardingComplete": true}')
            self.assertTrue(agy_state.logged_in(), "no sign-in, onboarding done")
        for text in ('{"modelProvider": "vertex"}', "{}", "not json"):
            self.settings(text)
            self.assertFalse(agy_state.api_key_mode(key), text)
        (self.cli_home / "settings.json").unlink()
        self.assertFalse(agy_state.api_key_mode(key), "no settings.json")

    def test_the_keychain_is_asked_without_reading_the_secret(self) -> None:
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run:
            self.assertTrue(agy_state.keychain_item())
        command = run.call_args.args[0]
        self.assertEqual(command, ["security", "find-generic-password", "-s", "gemini"])
        self.assertFalse({"-w", "-g"} & set(command))
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 44)):
            self.assertFalse(agy_state.keychain_item())
        with mock.patch("subprocess.run", side_effect=FileNotFoundError):
            self.assertFalse(agy_state.keychain_item())

    def test_ready_needs_the_command_and_the_login(self) -> None:
        with mock.patch.object(agy_state, "logged_in", return_value=True):
            with mock.patch("shutil.which", return_value="/opt/bin/agy"):
                self.assertTrue(agy_state.ready())
            with mock.patch("shutil.which", return_value=None):
                self.assertFalse(agy_state.ready())
        with (
            mock.patch.object(agy_state, "logged_in", return_value=False),
            mock.patch("shutil.which", return_value="/opt/bin/agy"),
        ):
            self.assertFalse(agy_state.ready())


class TrustAndHistoryTest(AdapterCase):
    def test_trust_is_never_written(self) -> None:
        self.assertTrue(agy_state.trusted("/work/a"))
        self.assertTrue(agy_state.trust_recorded("/work/a"))
        agy_state.set_trust("/work/a", True)
        agy_state.set_trust("/work/a", False)
        self.assertEqual(list(self.cli_home.rglob("*.json")), [])
        self.assertFalse(self.state.exists())

    def test_the_rest_of_the_protocol_has_nothing_to_say(self) -> None:
        self.window(71, "repo-a", "idle")
        self.assertIsNone(agy_state.conversation_size("71"))
        self.assertEqual(list(agy_state.prompt_history(datetime(2026, 1, 1))), [])


class ProfileTest(unittest.TestCase):
    def test_what_agy_is_and_can_do(self) -> None:
        profile = agy_state.PROFILE
        self.assertEqual(
            (profile.bin_key, profile.flags_key, profile.model_key),
            ("BOSUN_AGY_BIN", "BOSUN_AGY_FLAGS", "BOSUN_AGY_MODEL"),
        )
        self.assertFalse(profile.names_sessions)
        self.assertEqual(profile.statuses, {"idle", "busy", "shell", "waiting"})
        self.assertTrue(profile.remote_control)
        self.assertFalse(profile.autocompact or profile.subagents)
        self.assertEqual(
            profile.state_files, (agy_state.NAMES_FILE, agy_state.NAMES_LOCK, agy_state.STATUS_DIR)
        )
        self.assertEqual(profile.display_name, "Antigravity")
        self.assertEqual(profile.connectors, "connectors_agy")
        self.assertIs(profile.screen, agy_state.SCREEN)
        self.assertIs(profile.hooks, agy_state.HOOKS)
        self.assertIs(profile.setup, agy_state.SETUP)
        self.assertEqual(profile.update_args, ("update",))
        self.assertIsNone(profile.turn_end)

    def test_the_setup_texts_say_where_it_runs_and_what_it_goes_without(self) -> None:
        profile = agy_state.PROFILE
        self.assertTrue(profile.setup_preview)
        self.assertIn("auto", profile.setup_sessions)
        for text in (profile.setup_note, *profile.setup_preview):
            self.assertTrue(text.strip())
        self.assertIn("orchestrator stays on Claude Code", profile.setup_note)
        self.assertIn("without", profile.setup_note.lower())

    def test_agy_is_registered_after_codex(self) -> None:
        import agent_state

        self.assertEqual(list(agent_state.AGENTS), ["claude", "codex", "agy"])
        self.assertIs(agent_state.AGENTS["agy"], agy_state)


class CommandLineTest(AdapterCase):
    def run_main(self, *argv: str) -> tuple[int, str]:
        with mock.patch("builtins.print") as printed:
            code = agy_state.main(list(argv))
        return code, "\n".join(str(call.args[0]) for call in printed.call_args_list if call.args)

    def test_resolve_and_live_print_or_exit_3(self) -> None:
        workdir = str(self.root)
        agy_state.remember("repo-a", "abc", workdir)
        self.assertEqual(self.run_main("resolve", workdir, "repo-a"), (agent_files.NOT_FOUND, ""))
        self.conversation("abc")
        self.assertEqual(self.run_main("resolve", workdir, "repo-a"), (0, "abc"))
        self.window(81, "repo-a", "idle")
        agy_state.write_status("repo-a", conversationId="abc")
        self.assertEqual(self.run_main("live", "abc"), (0, "81"))
        self.assertEqual(self.run_main("live", "zzz"), (agent_files.NOT_FOUND, ""))

    def test_launched_writes_the_status_file(self) -> None:
        agy_state.write_status("repo-a", status="busy", conversationId="old")
        self.assertEqual(self.run_main("launched", "repo-a", "1.5.5"), (0, ""))
        self.assertEqual(agy_state.read_status("repo-a"), {"version": "1.5.5"})
        self.assertEqual(self.run_main("launched", "repo-a", ""), (0, ""))
        self.assertEqual(agy_state.read_status("repo-a"), {"version": None})
        self.assertEqual(self.run_main("launched", "repo-a", "1.5.5", "%2", SOCKET, "/work/a"), (0, ""))
        self.assertEqual(
            agy_state.read_status("repo-a"),
            {"version": "1.5.5", "pane": "%2", "socket": SOCKET, "folder": "/work/a"},
        )
        self.assertEqual(self.run_main("launched", "repo-a", "1.5.5", "%2")[0], agent_files.USAGE)
        self.assertEqual(self.run_main("launched", "repo-a", "1.5.5", "", "", "/work/a", "conv-9"), (0, ""))
        self.assertEqual(agy_state.read_status("repo-a")["conversationId"], "conv-9")
        self.assertEqual(self.run_main("launched", "repo-a", "1.5.5", "", "", "/work/a", ""), (0, ""))
        self.assertNotIn("conversationId", agy_state.read_status("repo-a"))
        self.assertEqual(
            self.run_main("launched", "a", "1", "", "", "/w", "c", "/l/agy-a.log"),
            (0, ""),
        )
        self.assertEqual(agy_state.read_status("a")["log"], "/l/agy-a.log")
        self.assertEqual(
            self.run_main("launched", "a", "1", "", "", "/w", "c", "/l/agy-a.log", "extra")[0],
            agent_files.USAGE,
        )

    def test_logged_in_exits_0_or_3(self) -> None:
        with mock.patch.object(agy_state, "logged_in", return_value=True):
            self.assertEqual(self.run_main("logged-in")[0], 0)
        with mock.patch.object(agy_state, "logged_in", return_value=False):
            self.assertEqual(self.run_main("logged-in")[0], agent_files.NOT_FOUND)

    def test_a_usage_error_is_exit_2(self) -> None:
        with mock.patch("sys.stderr"):
            self.assertEqual(agy_state.main(["resolve", "one"]), agent_files.USAGE)


if __name__ == "__main__":
    unittest.main()
