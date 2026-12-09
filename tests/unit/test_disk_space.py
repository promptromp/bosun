"""lib/disk_space.py and the watchdog's disk checks, over a made-up free space and folder sizes."""

from __future__ import annotations

import io
import os
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import disk_space
import watchdog
from disk_space import GB
from test_watchdog import MONDAY, InputsTest, WatchdogCase, at


class DiskSpaceTest(unittest.TestCase):
    def test_below_a_threshold_and_held_until_a_quarter_above_it(self) -> None:
        self.assertTrue(disk_space.below(19 * GB, 20, alerted=False))
        self.assertFalse(disk_space.below(21 * GB, 20, alerted=False))
        self.assertTrue(disk_space.below(24 * GB, 20, alerted=True))
        self.assertFalse(disk_space.below(26 * GB, 20, alerted=True))
        self.assertFalse(disk_space.below(0, 0, alerted=False))  # 0 is off

    def test_sizes_read_as_finder_says_them(self) -> None:
        self.assertEqual(disk_space.size_text(14_230_000_000), "14.2 GB")
        self.assertEqual(disk_space.size_text(850_400_000), "850 MB")

    def test_the_biggest_folders_first_at_most_five_with_home_as_a_tilde(self) -> None:
        home = Path("/Users/me")
        folders = [home / f"Development/repo{n}.worktrees" for n in range(7)]
        sizes: dict[Path, int | None] = {folder: n * GB for n, folder in enumerate(folders)}
        sizes[folders[3]] = None  # du could not measure it
        text = disk_space.biggest(folders, sizes.get, home)
        self.assertEqual(
            text,
            "~/Development/repo6.worktrees (6.0 GB), ~/Development/repo5.worktrees (5.0 GB), "
            "~/Development/repo4.worktrees (4.0 GB), ~/Development/repo2.worktrees (2.0 GB), "
            "~/Development/repo1.worktrees (1.0 GB) and 2 more",
        )
        self.assertEqual(disk_space.biggest(folders[:1], None, home), "~/Development/repo0.worktrees")
        self.assertEqual(disk_space.biggest([], None, home), "")

    def test_only_existing_folders_each_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(disk_space.existing([tmp, "", tmp, f"{tmp}/gone"]), [Path(tmp)])

    def test_du_measures_a_real_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "f").write_bytes(b"x" * 100_000)
            size = disk_space.folder_bytes(Path(tmp))
            self.assertIsNotNone(size)
            self.assertGreaterEqual(size or 0, 100_000)
            self.assertIsNone(disk_space.folder_bytes(Path(tmp, "gone")))


class DiskCheckTest(WatchdogCase):
    def setUp(self) -> None:
        super().setUp()
        self.home = Path(self.tmp.name) / "home"
        self.worktrees = self.home / "Development/acme.worktrees"
        self.worktrees.mkdir(parents=True)
        patch = unittest.mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        self.config = replace(self.config, disk_warn_gb=20, disk_critical_gb=5)
        self.facts = replace(self.facts, bosun_folders=(str(self.worktrees), str(self.home / "gone")))
        self.free = 30 * GB
        self.measured: list[Path] = []
        self.morning_run(MONDAY)

    def measure(self, folder: Path) -> int:
        self.measured.append(folder)
        return 12 * GB

    def disk(self, now: datetime) -> list[str]:
        inputs = replace(self.inputs(now), disk_free=lambda _home: self.free, measure=self.measure)
        before = len(self.sent)
        checks = tuple(c for c in watchdog.CHECKS if c.name.startswith("disk-"))
        with redirect_stdout(io.StringIO()):
            watchdog.run_once(inputs, checks, False, sinks=(self.sink,))
        return self.sent[before:]

    def test_low_space_alerts_once_naming_the_folders_and_again_after_it_recovered(self) -> None:
        self.assertEqual(self.disk(at(MONDAY, "09:00")), [])
        self.free = 18 * GB
        [sent] = self.disk(at(MONDAY, "09:05"))
        self.assertIn(
            "Only 18.0 GB free on the disk of your home folder (below BOSUN_DISK_WARN_GB, 20 GB)", sent
        )
        self.assertIn("bosun's biggest folders: ~/Development/acme.worktrees (12.0 GB).", sent)
        self.assertIn("`bosun worktrees`", sent)
        self.assertEqual(self.disk(at(MONDAY, "09:10")), [])
        self.assertEqual(len(self.measured), 1)  # measured only for the alert that went out
        self.free = 22 * GB  # up, but not a quarter above: still the same episode
        self.assertEqual(self.disk(at(MONDAY, "09:15")), [])
        self.free = 26 * GB
        self.assertEqual(self.disk(at(MONDAY, "09:20")), [])
        self.free = 19 * GB
        self.assertEqual(len(self.disk(at(MONDAY, "09:25"))), 1)

    def test_critical_space_alerts_too_as_an_error(self) -> None:
        self.free = 4 * GB
        [sent] = self.disk(at(MONDAY, "09:00"))  # both findings, in the one alert a run sends
        self.assertIn("below BOSUN_DISK_WARN_GB, 20 GB)", sent)
        self.assertIn("below BOSUN_DISK_CRITICAL_GB, 5 GB): windows and builds start failing", sent)
        [check] = [c for c in watchdog.CHECKS if c.name == watchdog.DISK_CRITICAL]
        self.assertEqual(check.severity, "error")

    def test_off_without_the_settings_and_nothing_measured_in_a_status_read(self) -> None:
        self.config = replace(self.config, disk_warn_gb=0, disk_critical_gb=0)
        self.free = 1 * GB
        self.assertEqual(self.disk(at(MONDAY, "09:00")), [])
        self.config = replace(self.config, disk_warn_gb=20)
        ctx = replace(self.inputs(at(MONDAY, "09:00")), disk_free=lambda _home: self.free).context(
            watchdog.State.load(self.state_dir)
        )
        [finding] = watchdog.check_disk_low(ctx).findings
        self.assertIn("bosun's biggest folders: ~/Development/acme.worktrees.", finding.message)

    def test_the_settings_are_read_from_the_environment(self) -> None:
        env = {**InputsTest().env(), "BOSUN_DISK_WARN_GB": "30", "BOSUN_DISK_CRITICAL_GB": "0"}
        config = watchdog.Config.from_env(env)
        self.assertEqual(watchdog.Config.from_env(InputsTest().env()).disk_warn_gb, 0)
        self.assertEqual((config.disk_warn_gb, config.disk_critical_gb), (30, 0))


if __name__ == "__main__":
    unittest.main()
