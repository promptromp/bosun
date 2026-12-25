"""Why bosun cannot read sessions.yml, as its shell says it (read_sessions, window_specs and sessions_problem
in lib/common.sh), under macOS's own bash where there is one."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
GOOD = "sessions:\n  - name: exporter\n    dir: /work/exporter\n    connectors: [tracker, wiki]\n"
SHELL = 'source "$1/lib/common.sh"; load_config; PATH="$2${2:+:}$PATH"; shift 2; "$@"'
# What the ruby of a Homebrew upgrade did on 2026-12-24, from 17:00 to the restart of the Mac: macOS killed
# each one as it started (its new library's code signature was refused), so it never said a word.
KILLED = "#!/bin/sh\nkill -KILL $$\n"
UNLOADED = '#!/bin/sh\necho "dyld[$$]: Library not loaded: /opt/lib/libruby.dylib" >&2\nexit 5\n'


class SessionsReadTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.file = self.work / "sessions.yml"
        self.file.write_text(GOOD)
        self.ruby = ""  # a folder to find ruby in first

    def stand_in(self, script: str) -> str:
        """A ruby that is <script>; its path."""
        folder = self.work / "bin"
        folder.mkdir()
        (folder / "ruby").write_text(script)
        (folder / "ruby").chmod(0o755)
        self.ruby = str(folder)
        return str(folder / "ruby")

    def shell(self, *command: str) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "BOSUN_SESSIONS_FILE": str(self.file), "BOSUN_COMMAND": "sessions"}
        argv = ["/bin/bash", "-c", SHELL, "_", str(ROOT), self.ruby, *command]
        return subprocess.run(
            argv, capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, check=False
        )

    def problem(self) -> str:
        """Its cause, the same from sessions_problem and in window_specs' ERROR line."""
        found = self.shell("sessions_problem")
        self.assertEqual((found.returncode, found.stderr), (0, ""))
        cause = found.stdout.removesuffix("\n")
        self.assertNotIn("\n", cause)
        died = self.shell("window_specs")
        self.assertEqual(died.returncode, 1)
        self.assertEqual(len(died.stderr.splitlines()), 1, died.stderr)
        self.assertTrue(died.stderr.endswith(f"ERROR: could not read {self.file}: {cause}\n"), died.stderr)
        return cause

    def test_a_file_that_reads_has_no_problem(self) -> None:
        self.assertEqual(self.shell("sessions_problem").stdout, "")
        self.assertIn("exporter\t/work/exporter\tsession\t", self.shell("window_specs").stdout)
        listed = self.shell("window_list", "exporter", "connectors", "", "BOSUN_CONNECTORS")
        self.assertEqual(listed.stdout, "tracker, wiki\n")

    def test_a_ruby_that_is_killed_as_it_starts(self) -> None:
        ruby = self.stand_in(KILLED)
        self.assertEqual(self.problem(), f"{ruby}, which reads it, was killed by signal 9 (KILL, exit 137)")

    def test_a_ruby_that_fails_says_its_last_line_without_its_pid(self) -> None:
        ruby = self.stand_in(UNLOADED)
        why = "failed (exit 5): dyld: Library not loaded: /opt/lib/libruby.dylib"
        self.assertEqual(self.problem(), f"{ruby}, which reads it, {why}")

    def test_no_ruby_at_all(self) -> None:
        tools = self.work / "tools"  # a PATH with what the shell needs and no ruby (Linux has one in /bin)
        tools.mkdir()
        for name in ("grep", "tail", "sed"):
            (tools / name).symlink_to(str(shutil.which(name)))
        found = self.shell("eval", f"PATH='{tools}'; hash -r; sessions_problem")
        self.assertEqual(found.stdout, "ruby, which reads it, is not on the PATH (exit 127)\n")

    def test_a_yaml_error_with_its_line(self) -> None:
        self.file.write_text("sessions:\n  - name: 'exporter\n    dir: /work\n")
        self.assertRegex(self.problem(), r"^YAML error at line \d+, column \d+: .*quoted scalar")

    def test_the_cause_is_said_with_rubys_warnings_off(self) -> None:
        self.file.write_text("sessions: [\n")
        with mock.patch.dict(os.environ, {"RUBYOPT": "-W0"}):
            self.assertIn("YAML error at line", self.problem())

    def test_an_entry_without_its_folder(self) -> None:
        self.file.write_text("sessions:\n  - name: exporter\n")
        self.assertIn("it does not read as a list of windows: key not found", self.problem())

    @unittest.skipIf(os.geteuid() == 0, "root reads every file")
    def test_permission_denied(self) -> None:
        self.file.chmod(0)
        self.assertEqual(self.problem(), "permission denied")

    def test_no_file(self) -> None:
        self.file.unlink()
        self.assertEqual(self.shell("sessions_problem").stdout, "there is no such file\n")
        self.assertIn("sessions manifest not found", self.shell("window_specs").stderr)

    def test_a_windows_list_says_why_too(self) -> None:
        self.stand_in(KILLED)
        listed = self.shell("window_list", "exporter", "connectors", "", "BOSUN_CONNECTORS")
        self.assertEqual(listed.returncode, 1)
        self.assertIn(f"{self.file}: {self.ruby}/ruby, which reads it, was killed by signal 9", listed.stderr)

    def test_a_warning_of_rubys_own_is_no_failure(self) -> None:
        self.stand_in('#!/bin/sh\necho "a gem is not built" >&2\necho "exporter"\n')
        found = self.shell("session_specs")
        self.assertEqual((found.returncode, found.stdout), (0, "exporter\n"))
        self.assertIn("a gem is not built", found.stderr)


if __name__ == "__main__":
    unittest.main()
