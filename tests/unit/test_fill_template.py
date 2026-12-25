"""lib/fill_template.py, and the launchd jobs lib/common.sh makes with it, which need no ruby."""

from __future__ import annotations

import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib"))
import fill_template  # noqa: E402


# Each job, as `bosun` renders it, into <folder>/<job>.plist, with a ruby that macOS kills as it starts.
RENDER = """
source "$1/lib/common.sh"; load_config
PATH="$2:$PATH"; hash -r
[ "$(command -v ruby)" = "$2/ruby" ] || exit 9
render_launchd_plist com.acme.morning 08:05 MTWRF "" BOSUN_TRIGGER=launchd >"$2/morning.plist" || exit 1
for job in watchdog console now tmux login app relay learn; do
  "render_${job}_plist" >"$2/$job.plist" || exit 1
done
"""
JOBS = {"morning", "watchdog", "console", "now", "tmux", "login", "app", "relay", "learn"}


class FilledTest(unittest.TestCase):
    def test_each_placeholder_takes_its_value_as_it_is(self) -> None:
        values = {b"LABEL": b"a\\1&b", b"LOG_DIR": b"/logs \xc3\xa9/__LABEL__"}
        self.assertEqual(
            fill_template.filled(b"<__LABEL__> __LOG_DIR__/x __LABEL__ __init__", values),
            b"<a\\1&b> /logs \xc3\xa9/__LABEL__/x a\\1&b __init__",
        )

    def test_a_placeholder_without_a_value_is_an_error(self) -> None:
        with self.assertRaisesRegex(fill_template.Unfilled, "^ENV, LOG_DIR$"):
            fill_template.filled(b"__LOG_DIR__ __ENV__ __LABEL__", {b"LABEL": b"x"})


class JobsTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)

    def shell(self, script: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["/bin/bash", "-c", script, "_", str(ROOT), str(self.work)],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            env={**os.environ, **env},
            check=False,
        )

    def test_every_job_is_written_without_ruby(self) -> None:
        (self.work / "ruby").write_text("#!/bin/sh\nkill -KILL $$\n")
        (self.work / "ruby").chmod(0o755)
        logs = str(self.work / "logs of é")
        done = self.shell(RENDER, BOSUN_TMUX_SOCKET="acme", BOSUN_LOG_DIR=logs, LC_ALL="C")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        jobs = {path.stem: path.read_bytes() for path in self.work.glob("*.plist")}
        self.assertEqual(set(jobs), JOBS)
        for name, text in jobs.items():
            with self.subTest(name):
                self.assertNotRegex(text, rb"__[A-Z_]+__")
                job = plistlib.loads(text)
                self.assertTrue(job["StandardErrorPath"].startswith(logs + "/"))
                self.assertIn("BOSUN_CONFIG_DIR", job["EnvironmentVariables"])
        self.assertEqual(plistlib.loads(jobs["morning"])["Label"], "com.acme.morning")

    def test_a_template_with_a_value_missing_prints_nothing_and_fails(self) -> None:
        source = 'source "$1/lib/common.sh"; load_config; '
        done = self.shell(source + "fill_template launchd-watchdog.plist label environment")
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("launchd-watchdog.plist: no value for INTERVAL", done.stderr)


if __name__ == "__main__":
    unittest.main()
