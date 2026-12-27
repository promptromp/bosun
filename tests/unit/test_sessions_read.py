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
SHELL = 'source "$1/lib/common.sh"; load_config; PATH="$2${2:+:}$PATH"; SYSTEM_RUBY="$3"; shift 3; "$@"'
# What the ruby of a Homebrew upgrade did on 2026-12-24, from 17:00 to the restart of the Mac: macOS killed
# each one as it started (its new library's code signature was refused), so it never said a word.
KILLED = "#!/bin/sh\nkill -KILL $$\n"
RUBY = str(shutil.which("ruby"))  # one that works, in SYSTEM_RUBY's place
UNLOADED = '#!/bin/sh\necho "dyld[$$]: Library not loaded: /opt/lib/libruby.dylib" >&2\nexit 5\n'


class SessionsReadTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.file = self.work / "sessions.yml"
        self.file.write_text(GOOD)
        self.ruby = ""  # a folder to find ruby in first
        self.second = ""  # SYSTEM_RUBY: none, unless a test sets it
        self.logs = self.work / "logs"
        self.logs.mkdir()

    def stand_in(self, script: str) -> str:
        """A ruby that is <script>; its path."""
        folder = self.work / "bin"
        folder.mkdir(exist_ok=True)
        (folder / "ruby").write_text(script)
        (folder / "ruby").chmod(0o755)
        self.ruby = str(folder)
        return str(folder / "ruby")

    def shell(self, *command: str, stdout: int = subprocess.PIPE) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "BOSUN_SESSIONS_FILE": str(self.file), "BOSUN_COMMAND": "start"}
        env["BOSUN_LOG_DIR"] = str(self.logs)
        argv = ["/bin/bash", "-c", SHELL, "_", str(ROOT), self.ruby, self.second, *command]
        return subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=stdout,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            check=False,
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

    def tools(self, *more: str) -> Path:
        """A PATH with what the shell needs, and <more>, and no ruby (Linux has one in /bin)."""
        tools = self.work / "tools"
        tools.mkdir()
        for name in ("grep", "tail", "sed", *more):
            (tools / name).symlink_to(str(shutil.which(name)))
        return tools

    def test_a_file_that_reads_has_no_problem(self) -> None:
        self.assertEqual(self.shell("sessions_problem").stdout, "")
        self.assertIn("exporter\t/work/exporter\tsession\t", self.shell("window_specs").stdout)
        listed = self.shell("window_list", "exporter", "connectors", "", "BOSUN_CONNECTORS")
        self.assertEqual(listed.stdout, "tracker, wiki\n")

    def test_a_ruby_that_is_killed_as_it_starts(self) -> None:
        ruby = self.stand_in(KILLED)
        self.assertEqual(self.problem(), f"{ruby}, which reads it, was killed by signal 9 (KILL, exit 137)")

    def test_a_ruby_that_a_closed_pipe_of_its_own_killed_is_still_said(self) -> None:
        ruby = self.stand_in("#!/bin/sh\nkill -PIPE $$\n")
        self.assertEqual(self.problem(), f"{ruby}, which reads it, was killed by signal 13 (PIPE, exit 141)")

    def test_a_ruby_that_fails_says_its_last_line_without_its_pid(self) -> None:
        ruby = self.stand_in(UNLOADED)
        why = "failed (exit 5): dyld: Library not loaded: /opt/lib/libruby.dylib"
        self.assertEqual(self.problem(), f"{ruby}, which reads it, {why}")

    def test_no_ruby_at_all(self) -> None:
        tools = self.tools()
        found = self.shell("eval", f"PATH='{tools}'; hash -r; sessions_problem")
        self.assertEqual(found.stdout, "ruby, which reads it, is not on the PATH (exit 127)\n")

    def logged(self) -> list[str]:
        """What the day's `sessions` log says, without the time."""
        return [line.split("] ", 1)[1] for path in self.logs.glob("sessions-*.log") for line in path.open()]

    def test_the_systems_ruby_reads_it_when_the_first_does_not_run(self) -> None:
        self.second = RUBY
        unloaded = "#!/bin/sh\necho 'cannot load its YAML library: no such file' >&2\nexit 4\n"
        cut_short = "#!/bin/sh\necho 'half a window'\nkill -KILL $$\n"
        for script in (KILLED, UNLOADED, unloaded, cut_short):
            with self.subTest(script):
                ruby = self.stand_in(script)
                found = self.shell("window_specs")
                self.assertEqual((found.returncode, found.stderr), (0, ""))
                self.assertEqual(len([x for x in found.stdout.splitlines() if "\tsession\t" in x]), 1)
                self.assertNotIn("half a window", found.stdout)
                self.assertEqual(self.shell("sessions_problem").stdout, "")
                last = self.logged()[-1]
                self.assertTrue(
                    last.startswith(f"read {self.file} with {RUBY}: {ruby}, which reads it, "), last
                )
        self.assertEqual(len(self.logged()), len(set(self.logged())))  # one line a day for each reason

    def test_the_systems_ruby_reads_it_when_there_is_no_other(self) -> None:
        tools = self.tools("env", "date", "wc", "tr")
        found = self.shell("eval", f"PATH='{tools}'; hash -r; SYSTEM_RUBY='{RUBY}'; session_specs")
        self.assertIn("exporter\t/work/exporter\tsession\t", found.stdout, found.stderr)
        self.assertIn("ruby, which reads it, is not on the PATH", self.logged()[0])

    def test_the_systems_ruby_gets_nothing_set_for_the_other(self) -> None:
        self.second = RUBY
        self.stand_in(KILLED)
        with mock.patch.dict(os.environ, {"RUBYOPT": "-rno_such_library"}):
            self.assertEqual(self.shell("sessions_problem").stdout, "")

    def test_a_windows_own_settings_are_read_by_the_systems_ruby_too(self) -> None:
        self.file.write_text(GOOD + "    autocompact: 300000\n")
        self.second = RUBY
        self.stand_in(KILLED)
        self.assertEqual(self.shell("window_autocompact", "exporter").stdout, "300000\n")
        listed = self.shell("window_list", "exporter", "connectors", "", "BOSUN_CONNECTORS")
        self.assertEqual(listed.stdout, "tracker, wiki\n")

    def second_that_marks(self) -> None:
        """A SYSTEM_RUBY that leaves `ran` behind when it is tried."""
        self.second = str(self.work / "second")
        Path(self.second).write_text(f"#!/bin/sh\ntouch '{self.work}/ran'\n")
        Path(self.second).chmod(0o755)

    def test_a_reader_that_stops_early_is_no_failure(self) -> None:
        # As `bosun launch --fingerprint <orchestrator>` looks up its folder: that line comes before the file
        # is read, so the pipe is closed by the time there is more to print (here: always, `closed`).
        self.second_that_marks()
        closed = self.work / "closed"
        self.stand_in(f"#!/bin/sh\nuntil [ -e '{closed}' ]; do sleep 0.05; done\nexec '{RUBY}' \"$@\"\n")
        first = f"{{ IFS= read -r line; exec <&-; touch '{closed}'; echo \"$line\"; }}"
        for signal in ("", "trap '' PIPE; "):  # its default, and ignored, as a parent may leave it
            with self.subTest(signal or "default"):
                closed.unlink(missing_ok=True)
                asked = f"{signal}BOSUN_ORCHESTRATOR=orch; window_specs 2>'{self.work}/err' | {first}"
                found = self.shell("eval", asked)
                self.assertTrue(found.stdout.startswith("orch\t"), found.stdout)
                self.assertNotIn("ERROR", (self.work / "err").read_text())
                self.assertFalse((self.work / "ran").exists())
                self.assertEqual(list(self.logs.iterdir()), [])

    def test_nothing_is_said_of_a_closed_pipe(self) -> None:
        for signal in ("", "trap '' PIPE; "):
            with self.subTest(signal or "default"):
                read_end, write_end = os.pipe()
                os.close(read_end)
                asked = f'{signal}session_specs; echo "$? [$sessions_cause] [$sessions_fallback]" >&2'
                found = self.shell("eval", asked, stdout=write_end)
                os.close(write_end)
                self.assertEqual(found.stderr, "0 [] []\n")

    def test_a_mistake_in_the_file_is_not_tried_again(self) -> None:
        self.second_that_marks()
        self.file.write_text("sessions: [\n")
        self.assertIn("YAML error at line", self.problem())
        self.assertFalse((self.work / "ran").exists())
        self.assertEqual(self.logged(), [])

    def test_a_mistake_in_the_file_is_said_by_the_systems_ruby_too(self) -> None:
        self.second = RUBY
        self.stand_in(KILLED)
        self.file.write_text("sessions: [\n")
        self.assertRegex(self.problem(), r"^YAML error at line \d+")

    def test_neither_ruby_runs(self) -> None:
        ruby = self.stand_in(KILLED)
        self.second = str(self.work / "second")
        Path(self.second).write_text(UNLOADED)
        Path(self.second).chmod(0o755)
        self.assertEqual(
            self.problem(),
            f"{ruby}, which reads it, was killed by signal 9 (KILL, exit 137); nor did the next one: "
            f"{self.second}, which reads it, failed (exit 5): "
            "dyld: Library not loaded: /opt/lib/libruby.dylib",
        )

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
