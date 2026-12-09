"""macOS's download mark on an agent's own programs, taken off only where codesign confirms Apple notarized
them
for the team that signed the agent's command (lib/download_marks.py)."""

from __future__ import annotations

import subprocess
import unittest
from collections.abc import Sequence
from pathlib import Path

import download_marks


TEAM = "TEAM000000"
SIGNER = Path("/opt/homebrew/Caskroom/codex/0.174.0/bin/codex")
HOST = SIGNER.parent / "codex-code-mode-host"
SERVER = SIGNER.parent / "codex-exec-server"


class FakeTools:
    """xattr and codesign as the module calls them: marks by path, the signer's team, and which paths codesign
    confirms. Records every call, with its timeout."""

    def __init__(
        self,
        marked: set[Path],
        team: str | None = TEAM,
        notarized: set[Path] | None = None,
        stuck: Exception | None = None,
        undeletable: set[Path] | None = None,
    ) -> None:
        self.marked = set(marked)
        self.team = team
        self.notarized = set(notarized or ())
        self.stuck = stuck  # what codesign --verify raises (a timeout, a missing tool)
        self.undeletable = set(undeletable or ())
        self.calls: list[tuple[list[str], float | None]] = []

    def __call__(self, argv: Sequence[str], timeout: float | None = None) -> subprocess.CompletedProcess[str]:
        argv = list(argv)
        self.calls.append((argv, timeout))
        tools = {
            ("xattr", "-p"): self.read_mark,
            ("xattr", "-d"): self.delete_mark,
            ("codesign", "-dv"): self.display,
            ("codesign", "--verify"): self.verify,
        }
        tool = tools.get((argv[0], argv[1]))
        if tool is None:
            raise AssertionError(f"unexpected command {argv}")
        return tool(argv, Path(argv[-1]))

    def read_mark(self, argv: list[str], path: Path) -> subprocess.CompletedProcess[str]:
        return self.done(argv, 0 if path in self.marked else 1)

    def delete_mark(self, argv: list[str], path: Path) -> subprocess.CompletedProcess[str]:
        if path not in self.marked:
            return self.done(argv, 1, f"xattr: {path}: No such xattr: {download_marks.QUARANTINE}")
        if path in self.undeletable:
            return self.done(argv, 1, f"xattr: [Errno 13] Permission denied: '{path}'")
        self.marked.discard(path)
        return self.done(argv, 0)

    def display(self, argv: list[str], path: Path) -> subprocess.CompletedProcess[str]:
        line = f"TeamIdentifier={self.team}" if self.team else "TeamIdentifier=not set"
        return self.done(argv, 0, f"Executable={path}\n{line}\n")

    def verify(self, argv: list[str], path: Path) -> subprocess.CompletedProcess[str]:
        if self.stuck:
            raise self.stuck
        ok = path in self.notarized and argv[4] == f"-R={download_marks.requirement(TEAM)}"
        return self.done(argv, 0 if ok else 3)

    @staticmethod
    def done(argv: list[str], code: int, stderr: str = "") -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, code, "", stderr)

    def ran(self, *prefix: str) -> list[list[str]]:
        return [argv for argv, _ in self.calls if argv[: len(prefix)] == list(prefix)]


class TestLetThrough(unittest.TestCase):
    def test_nothing_marked_asks_codesign_nothing(self) -> None:
        tools = FakeTools(marked=set())
        self.assertEqual(download_marks.let_through(SIGNER, [SIGNER, HOST], tools), [])
        self.assertEqual(tools.ran("codesign"), [])

    def test_a_notarized_program_of_the_signers_team_loses_its_mark(self) -> None:
        tools = FakeTools(marked={HOST}, notarized={HOST})
        lines = download_marks.let_through(SIGNER, [SIGNER, HOST], tools)
        self.assertEqual(tools.marked, set())
        self.assertEqual(len(lines), 1)
        self.assertIn(f"took macOS's download mark off {HOST}", lines[0])
        self.assertIn(TEAM, lines[0])
        # the check is codesign's own, against the requirement, never its printed words
        verify = tools.ran("codesign", "--verify")
        self.assertEqual(
            verify,
            [
                [
                    "codesign",
                    "--verify",
                    "--strict",
                    "--check-notarization",
                    f"-R={download_marks.requirement(TEAM)}",
                    str(HOST),
                ]
            ],
        )

    def test_the_requirement_is_notarized_and_apples_certificate_for_the_team(self) -> None:
        self.assertEqual(
            download_marks.requirement(TEAM),
            f'notarized and anchor apple generic and certificate leaf[subject.OU] = "{TEAM}"',
        )

    def test_each_marked_program_is_judged_on_its_own(self) -> None:
        tools = FakeTools(marked={SIGNER, HOST, SERVER}, notarized={SIGNER, HOST})
        lines = download_marks.let_through(SIGNER, [SIGNER, HOST, SERVER], tools)
        self.assertEqual(tools.marked, {SERVER})
        self.assertEqual(len(lines), 3)
        self.assertIn(f"left macOS's download mark on {SERVER}", lines[2])
        self.assertIn("did not confirm", lines[2])

    def test_a_signer_without_a_developer_id_leaves_every_mark(self) -> None:
        tools = FakeTools(marked={HOST}, team=None, notarized={HOST})
        lines = download_marks.let_through(SIGNER, [SIGNER, HOST], tools)
        self.assertEqual(tools.marked, {HOST})
        self.assertEqual(tools.ran("xattr", "-d"), [])
        self.assertIn("is not signed with a Developer ID", lines[0])

    def test_a_codesign_that_times_out_or_is_missing_counts_as_no(self) -> None:
        for stuck in (
            subprocess.TimeoutExpired(["codesign"], download_marks.CODESIGN_SECONDS),
            FileNotFoundError("codesign"),
        ):
            with self.subTest(stuck=type(stuck).__name__):
                tools = FakeTools(marked={HOST}, notarized={HOST}, stuck=stuck)
                lines = download_marks.let_through(SIGNER, [HOST], tools)
                self.assertEqual(tools.marked, {HOST})
                self.assertIn("left macOS's download mark", lines[0])

    def test_codesign_is_given_a_time_limit(self) -> None:
        tools = FakeTools(marked={HOST}, notarized={HOST})
        download_marks.let_through(SIGNER, [HOST], tools)
        limits = {timeout for argv, timeout in tools.calls if argv[0] == "codesign"}
        self.assertEqual(limits, {download_marks.CODESIGN_SECONDS})

    def test_a_mark_that_cannot_be_taken_off_says_why(self) -> None:
        tools = FakeTools(marked={HOST}, notarized={HOST}, undeletable={HOST})
        lines = download_marks.let_through(SIGNER, [HOST], tools)
        self.assertIn(f"could not take macOS's download mark off {HOST}: xattr: [Errno 13]", lines[0])

    def test_a_mark_another_launch_took_off_meanwhile_says_nothing(self) -> None:
        # Seen in the VM (probe 17): windows launch side by side, and one takes the mark off while another
        # waits on codesign; that one's xattr -d then finds no mark, which is no failure.
        tools = FakeTools(marked={HOST}, notarized={HOST})
        verify = tools.verify

        def raced(argv: list[str], path: Path) -> subprocess.CompletedProcess[str]:
            tools.marked.discard(path)
            return verify(argv, path)

        tools.verify = raced  # type: ignore[method-assign]
        self.assertEqual(download_marks.let_through(SIGNER, [HOST], tools), [])

    def test_no_xattr_tool_means_nothing_is_marked(self) -> None:
        def missing(argv: Sequence[str], timeout: float | None = None) -> subprocess.CompletedProcess[str]:
            raise FileNotFoundError(argv[0])

        self.assertEqual(download_marks.let_through(SIGNER, [HOST], missing), [])

    def test_would_let_through_changes_nothing(self) -> None:
        tools = FakeTools(marked={HOST}, notarized={HOST})
        self.assertTrue(download_marks.would_let_through(SIGNER, HOST, tools))
        self.assertEqual(tools.marked, {HOST})
        self.assertFalse(download_marks.would_let_through(SIGNER, HOST, FakeTools(marked={HOST})))

    def test_the_real_tools_get_no_terminal_and_the_time_limit(self) -> None:
        seen: dict[str, object] = {}

        def fake_run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            seen.update(kwargs)
            return subprocess.CompletedProcess(argv, 0, "", "")

        original = subprocess.run
        subprocess.run = fake_run  # type: ignore[assignment]
        try:
            download_marks.run(["codesign", "-dv", "x"], 7)
        finally:
            subprocess.run = original
        self.assertIs(seen["stdin"], subprocess.DEVNULL)
        self.assertEqual(seen["timeout"], 7)


if __name__ == "__main__":
    unittest.main()
