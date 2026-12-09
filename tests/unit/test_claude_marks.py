"""macOS's download mark on a Homebrew cask's Claude Code: what bosun launch takes off (let_through) and what
bosun doctor says of it (install_finding), through lib/download_marks.py, with every tool faked."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import claude_state


MARK = "0181;6b19216c;Homebrew Cask;9F8729F4"


class TestClaudeMarks(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        folder = Path(os.path.realpath(self.tmp.name)) / "Caskroom" / "claude-code" / "2.1.332"
        folder.mkdir(parents=True)
        self.claude = folder / "claude"
        self.claude.write_text("")
        self.claude.chmod(0o755)
        self.link = Path(self.tmp.name) / "claude"  # as Homebrew's bin links to the cask's
        self.link.symlink_to(self.claude)
        self.marked = True
        self.notarized = True
        self.commands = ""
        self.ran: list[list[str]] = []

    def run_tool(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.assertIs(kwargs.get("stdin"), subprocess.DEVNULL)
        self.ran.append(argv)
        if argv[:2] == ["xattr", "-p"]:
            self.assertEqual(argv[-1], str(self.claude))  # the cask's file, not Homebrew's link
            return subprocess.CompletedProcess(argv, 0 if self.marked else 1, MARK if self.marked else "", "")
        if argv[:2] == ["xattr", "-d"]:
            self.marked = False
            return subprocess.CompletedProcess(argv, 0, "", "")
        if argv[:2] == ["codesign", "-dv"]:
            return subprocess.CompletedProcess(argv, 0, "", "TeamIdentifier=TEAM000000\n")
        if argv[:2] == ["codesign", "--verify"]:
            return subprocess.CompletedProcess(argv, 0 if self.notarized else 3, "", "")
        self.assertEqual(argv[0], "ps")
        return subprocess.CompletedProcess(argv, 0, self.commands, "")

    def call(self, what: Any, *args: Any, clears: str = "1") -> Any:
        with (
            mock.patch("subprocess.run", side_effect=self.run_tool),
            mock.patch.dict(os.environ, {"BOSUN_CLEAR_DOWNLOAD_MARKS": clears}),
        ):
            return what(*args)

    def test_a_notarized_marked_claude_loses_its_mark_at_launch(self) -> None:
        lines = self.call(claude_state.let_through, str(self.link))
        self.assertEqual(len(lines), 1)
        self.assertIn(f"took macOS's download mark off {self.claude}", lines[0])
        self.assertIn("signed by team TEAM000000, as claude is", lines[0])
        self.assertFalse(self.marked)

    def test_a_dry_run_takes_nothing_off(self) -> None:
        lines = self.call(claude_state.let_through, str(self.link), True)
        self.assertIn("would take macOS's download mark off", lines[0])
        self.assertTrue(self.marked)

    def test_one_codesign_does_not_confirm_keeps_its_mark(self) -> None:
        self.notarized = False
        lines = self.call(claude_state.let_through, str(self.link))
        self.assertIn("codesign did not confirm", lines[0])
        self.assertTrue(self.marked)
        self.assertNotIn(["xattr", "-d"], [argv[:2] for argv in self.ran])

    def test_an_unmarked_claude_says_nothing_and_asks_codesign_nothing(self) -> None:
        # the native installer downloads with no mark
        self.marked = False
        self.assertEqual(self.call(claude_state.let_through, str(self.link)), [])
        self.assertNotIn("codesign", [argv[0] for argv in self.ran])

    def test_no_claude_installed_says_nothing(self) -> None:
        missing = str(Path(self.tmp.name) / "missing")
        self.assertEqual(claude_state.let_through(missing), [])
        self.assertIsNone(claude_state.install_finding(missing))

    def test_doctor_is_fine_with_no_mark(self) -> None:
        self.marked = False
        level, line = self.call(claude_state.install_finding, str(self.link))
        self.assertEqual(level, "ok")
        self.assertIn("Claude Code has no download mark", line)

    def test_doctor_is_fine_with_a_marked_claude_that_runs(self) -> None:
        self.commands = f"   0:03.10 {self.claude} --model sonnet\n"
        level, line = self.call(claude_state.install_finding, str(self.link))
        self.assertEqual(level, "ok")
        self.assertIn("Claude Code runs, so macOS let it start", line)

    def test_doctor_is_fine_with_a_mark_the_next_launch_takes_off(self) -> None:
        level, line = self.call(claude_state.install_finding, str(self.link))
        self.assertEqual(level, "ok")
        self.assertIn("bosun takes off when it starts the next Claude window", line)
        self.assertTrue(self.marked)  # doctor changes nothing

    def test_doctor_warns_with_the_switch_off_and_says_what_to_do(self) -> None:
        level, line = self.call(claude_state.install_finding, str(self.link), clears="0")
        self.assertEqual(level, "warn")
        self.assertIn("BOSUN_CLEAR_DOWNLOAD_MARKS is 0", line)
        self.assertIn("Run claude once in your terminal", line)
        self.assertIn(f"xattr -d com.apple.quarantine {self.claude}", line)
        self.assertNotIn("codesign", [argv[0] for argv in self.ran])


if __name__ == "__main__":
    unittest.main()
